"""The cooperating agents.

Every agent owns a rule set, reads/writes the shared knowledge base (the
blackboard) and can *ask other agents* for help through a message bus, e.g. the
Exam agent asks the Attendance agent to infer attendance status first.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .engine import Derivation, RuleEngine
from .kb import KnowledgeBase
from .rules import ACADEMIC_RULES, ATTENDANCE_RULES, CAREER_RULES, EXAM_RULES

ICON = {"satisfactory": "✅", "condonable": "⚠️", "shortage": "❌", "eligible": "✅",
        "eligible_with_condonation": "⚠️", "ineligible": "❌", "ok": "✅", "low": "❌",
        "clear": "✅", "pending": "❌"}


# ---------------------------------------------------------------- messaging
@dataclass
class Message:
    sender: str
    receiver: str
    performative: str      # request | inform | infer
    content: str


class MessageBus:
    def __init__(self) -> None:
        self.agents: dict[str, "Agent"] = {}
        self.log: list[Message] = []

    def register(self, agent: "Agent") -> None:
        self.agents[agent.name] = agent

    def request(self, sender: str, receiver: str, task: str, **payload):
        args = ", ".join(f"{k}={v}" for k, v in payload.items())
        self.log.append(Message(sender, receiver, "request", f"{task}({args})"))
        result = self.agents[receiver].serve(task, **payload)
        self.log.append(Message(receiver, sender, "inform", f"{task} → {_short(result)}"))
        return result


def _short(x) -> str:
    s = str(x)
    return s if len(s) < 90 else s[:87] + "…"


@dataclass
class Request:
    text: str
    student: str | None
    course: str | None = None
    path: str | None = None


@dataclass
class AgentResult:
    agent: str
    answer: str
    explain: list = field(default_factory=list)       # [(title, fact)]
    computations: list = field(default_factory=list)  # arithmetic done outside the rules


class Agent:
    name = "Agent"
    role = ""
    rules: list = []

    def __init__(self, kb: KnowledgeBase, engine: RuleEngine, bus: MessageBus) -> None:
        self.kb, self.engine, self.bus = kb, engine, bus
        bus.register(self)

    def infer(self) -> int:
        new = self.engine.run(self.rules)
        self.bus.log.append(Message(self.name, "KB", "infer", f"{len(new)} new facts derived"))
        return len(new)

    def ask(self, other: str, task: str, **payload):
        return self.bus.request(self.name, other, task, **payload)

    def serve(self, task: str, **payload):
        return getattr(self, f"task_{task}")(**payload)

    # helpers
    def name_of(self, sid: str) -> str:
        return self.kb.label(sid)

    def current(self, sid: str, course: str | None = None) -> list[str]:
        out = []
        for f in self.kb.query(None, "student", sid):
            e = f[0]
            if self.kb.holds(e, "status", "current") and (course is None or self.kb.holds(e, "course", course)):
                out.append(e)
        return out

    def title(self, code: str) -> str:
        return self.kb.label(code)


# ---------------------------------------------------------------- attendance
class AttendanceAgent(Agent):
    name = "AttendanceAgent"
    role = "Tracks attendance and applies the 75% / condonation policy"
    rules = ATTENDANCE_RULES

    def task_infer_attendance(self, student: str):
        self.infer()
        return {self.kb.value(e, "course"): self.kb.value(e, "attendance_status") for e in self.current(student)}

    def handle(self, req: Request) -> AgentResult:
        self.infer()
        enrs = self.current(req.student, req.course)
        if not enrs:
            return AgentResult(self.name, "I could not find current attendance records for that selection.")
        rows, notes, explain, calcs = [], [], [], []
        for e in enrs:
            kb = self.kb
            code = kb.value(e, "course")
            h, a = kb.value(e, "classes_held"), kb.value(e, "classes_attended")
            pct, status = kb.value(e, "attendance"), kb.value(e, "attendance_status")
            rows.append(f"| {self.title(code)} | {a}/{h} | {pct:g}% | {ICON[status]} {status} |")
            if status == "satisfactory":
                can_miss = max(0, (4 * a - 3 * h) // 3)
                notes.append(f"- **{code}**: you can still miss up to **{can_miss}** more class(es) and stay at or above 75%."
                             if can_miss else f"- **{code}**: you are right at the limit — avoid missing further classes.")
                calcs.append(f"{code}: max further absences m = floor((4·{a} − 3·{h})/3) = {can_miss}")
            else:
                need = max(0, 3 * h - 4 * a)
                extra = (" A medical certificate is on file, so you can apply for condonation."
                         if status == "condonable" else
                         " Below 65% attendance cannot be condoned." if pct < 65 else
                         " No medical certificate is on file, so condonation is not available.")
                notes.append(f"- **{code}**: attend the next **{need}** classes in a row to reach 75%.{extra}")
                calcs.append(f"{code}: classes needed n = 3·{h} − 4·{a} = {need}")
            explain.append((f"Why is attendance in {code} '{status}'?", (e, "attendance_status", status)))
        answer = (f"**Attendance report for {self.name_of(req.student)}**\n\n"
                  "| Course | Attended | Attendance | Status |\n|---|---|---|---|\n" + "\n".join(rows) +
                  "\n\n" + "\n".join(notes))
        return AgentResult(self.name, answer, explain, calcs)


# ---------------------------------------------------------------- academic
class AcademicAgent(Agent):
    name = "AcademicAgent"
    role = "Grades, CGPA, backlogs, prerequisites and course registration"
    rules = ACADEMIC_RULES

    def task_compute_cgpa(self, student: str):
        self.infer()
        kb = self.kb
        existing = kb.value(student, "cgpa")
        if existing is not None:
            return existing
        total_pts = total_cr = 0
        premises = []
        for f in kb.query(None, "student", student):
            e = f[0]
            if not kb.holds(e, "status", "completed"):
                continue
            c = kb.value(e, "course")
            gp, cr = kb.value(e, "grade_points"), kb.value(c, "credits")
            total_pts += gp * cr
            total_cr += cr
            premises.append(("fact", (e, "grade_points", gp)))
            premises.append(("fact", (c, "credits", cr)))
        if not total_cr:
            return None
        cgpa = round(total_pts / total_cr, 2)
        d = Derivation((student, "cgpa", cgpa), "CALC", "CGPA computation", self.name,
                       f"CGPA = Σ(credits × grade points) / Σ credits = {total_pts} / {total_cr} = {cgpa}",
                       premises)
        kb.add((student, "cgpa", cgpa), d)
        return cgpa

    def task_registerable(self, student: str, course: str):
        self.infer()
        kb = self.kb
        if kb.holds(student, "eligible_to_register", course):
            return True, (student, "eligible_to_register", course)
        lacks = kb.query(student, f"lacks_prereq_for:{course}")
        if lacks:
            return False, lacks[0]
        return False, (student, "completed", course)

    def handle(self, req: Request) -> AgentResult:
        cgpa = self.task_compute_cgpa(req.student)
        kb, s, text = self.kb, req.student, req.text.lower()
        sname = self.name_of(s)
        completed = [kb.value(f[0], "course") and f[0] for f in kb.query(None, "student", s)
                     if kb.holds(f[0], "status", "completed")]
        backlogs = kb.values(s, "has_backlog")

        if req.course and re.search(r"prereq|register|enrol|enroll|take|eligible|allowed|can i", text):
            ok, fact = self.task_registerable(s, req.course)
            if ok:
                ans = f"✅ **Yes** — {sname} can register for **{self.title(req.course)}**: all prerequisites are passed."
            elif fact[1].startswith("lacks_prereq_for"):
                missing = [self.title(f[2]) for f in kb.query(s, fact[1])]
                ans = (f"❌ **Not yet** — {self.title(req.course)} needs {', '.join(missing)}, "
                       f"which has not been passed. Clear it first, then register.")
            else:
                ans = f"ℹ️ {sname} has already passed {self.title(req.course)}."
            reqs = ", ".join(self.title(x) for x in kb.values(req.course, "requires")) or "none"
            ans += f"\n\nPrerequisites of {self.title(req.course)}: {reqs}."
            return AgentResult(self.name, ans, [(f"Why this registration decision for {req.course}?", fact)])

        if req.course and re.search(r"grade|marks|result|score", text):
            e = f"enr:{s}:{req.course}:h"
            if kb.holds(e, "status", "completed"):
                g, m = kb.value(e, "grade"), kb.value(e, "total_marks")
                return AgentResult(self.name, f"**{self.title(req.course)}**: {m} marks → grade **{g}** "
                                   f"({kb.value(e, 'grade_points')} points).",
                                   [(f"How was the grade for {req.course} decided?", (e, "grade", g))])
            return AgentResult(self.name, f"No completed result exists yet for {self.title(req.course)}.")

        if re.search(r"backlog|arrear|failed|fail\b", text):
            if backlogs:
                items = ", ".join(self.title(b) for b in backlogs)
                return AgentResult(self.name, f"⚠️ {sname} has **{len(backlogs)} backlog(s)**: {items}.",
                                   [(f"Why is {b} a backlog?", (s, "has_backlog", b)) for b in backlogs])
            return AgentResult(self.name, f"✅ {sname} has **no backlogs**.")

        # default: CGPA + grade sheet + what can be registered next
        rows, explain = [], []
        for f in kb.query(None, "student", s):
            e = f[0]
            if kb.holds(e, "status", "completed"):
                c = kb.value(e, "course")
                rows.append(f"| {self.title(c)} | {kb.value(e, 'total_marks')} | {kb.value(e, 'grade')} | {kb.value(e, 'grade_points')} |")
        credits = sum(kb.value(kb.value(e, "course"), "credits") for e in completed if e and kb.holds(e, "result", "pass"))
        avail = [self.title(f[2]) for f in kb.query(s, "eligible_to_register")
                 if not self.current(s, f[2])]
        ans = (f"**Academic summary — {sname}**\n\n**CGPA: {cgpa:.2f}**  ·  credits earned: {credits}  ·  "
               f"backlogs: {len(backlogs)}\n\n| Course | Marks | Grade | Points |\n|---|---|---|---|\n" + "\n".join(rows))
        if avail:
            ans += "\n\n**You can register for:** " + ", ".join(avail)
        explain.append(("How was the CGPA computed?", (s, "cgpa", cgpa)))
        return AgentResult(self.name, ans, explain,
                           [f"CGPA = Σ(credits × points) / Σ credits = {cgpa}"])


# ---------------------------------------------------------------- exam eligibility
class ExamAgent(Agent):
    name = "ExamAgent"
    role = "Combines attendance, internal marks and fees to decide exam eligibility"
    rules = EXAM_RULES

    def handle(self, req: Request) -> AgentResult:
        # cooperation: attendance status comes from the Attendance agent
        self.ask("AttendanceAgent", "infer_attendance", student=req.student)
        self.infer()
        kb, s = self.kb, req.student
        rows, reasons, explain = [], [], []
        for e in self.current(s, req.course):
            code = kb.value(e, "course")
            att, inte, fee = (kb.value(e, "attendance_status"), kb.value(e, "internal_status"),
                              kb.value(e, "fees_status"))
            elig = kb.value(e, "exam_eligibility")
            rows.append(f"| {self.title(code)} | {ICON[att]} {att} | {ICON[inte]} {inte} | {ICON[fee]} {fee} | "
                        f"{ICON[elig]} **{elig.replace('_', ' ')}** |")
            for r in kb.values(e, "block_reason"):
                reasons.append(f"- **{code}**: {r}")
                explain.append((f"Why is {code} blocked: {r}?", (e, "block_reason", r)))
            explain.append((f"Why is the exam status of {code} '{elig}'?", (e, "exam_eligibility", elig)))
        overall = kb.value(s, "overall_exam_status")
        if overall is None:
            return AgentResult(self.name, "There are no current course registrations to check.")
        head = {"eligible": "✅ **Eligible** to appear in all registered exams.",
                "not_eligible": "❌ **Not eligible** for all registered exams."}[overall]
        explain.insert(0, ("Why is the overall exam status what it is?", (s, "overall_exam_status", overall)))
        cond = [self.title(kb.value(e, "course")) for e in self.current(s)
                if kb.value(e, "exam_eligibility") == "eligible_with_condonation"]
        ans = (f"**Exam eligibility — {self.name_of(s)}**\n\n{head}\n\n"
               "| Course | Attendance | Internals | Fees | Exam status |\n|---|---|---|---|---|\n" + "\n".join(rows))
        if cond:
            ans += f"\n\n⚠️ Eligibility in {', '.join(cond)} depends on the condonation being approved."
        if reasons:
            ans += "\n\n**Blocking reasons**\n" + "\n".join(reasons)
        return AgentResult(self.name, ans, explain)


# ---------------------------------------------------------------- career guidance
class CareerAgent(Agent):
    name = "CareerAgent"
    role = "Matches skills, CGPA and interests to career paths and placements"
    rules = CAREER_RULES

    def handle(self, req: Request) -> AgentResult:
        # cooperation: CGPA and backlogs are produced by the Academic agent
        cgpa = self.ask("AcademicAgent", "compute_cgpa", student=req.student)
        self.infer()
        kb, s, text = self.kb, req.student, req.text.lower()
        sname = self.name_of(s)
        if cgpa is None:
            return AgentResult(self.name, "I need at least one completed semester to give career advice.")
        paths = [f[0] for f in kb.query(None, "type", "CareerPath")]
        ranked = []
        for p in paths:
            status = next((k for k in ("ready_for", "needs_upskilling_for", "below_cgpa_for") if kb.holds(s, k, p)), None)
            missing = kb.values(s, f"missing_skill_for:{p}")
            have = kb.values(s, f"covers_skill_for:{p}")
            total = len(missing) + len(have)
            score = {"ready_for": 3, "needs_upskilling_for": 2, "below_cgpa_for": 1}[status] \
                + (1 if kb.holds(s, "interest_match", p) else 0) + (len(have) / total if total else 0)
            ranked.append((score, p, status, missing))
        ranked.sort(key=lambda x: -x[0])
        if req.path:
            ranked = [r for r in ranked if r[1] == req.path] + [r for r in ranked if r[1] != req.path]
            shown = ranked[:1]
        else:
            shown = ranked[:3]

        label = {"ready_for": "✅ ready to apply", "needs_upskilling_for": "⚠️ close — upskill first",
                 "below_cgpa_for": "❌ CGPA below usual cut-off"}
        lines, explain = [], []
        for score, p, status, missing in shown:
            line = f"**{kb.label(p)}** — {label[status]}"
            if kb.holds(s, "interest_match", p):
                line += " · matches your interest"
            lines.append(line)
            for k in missing:
                lines.append("   - " + self._learn_hint(s, k))
            if status == "below_cgpa_for":
                lines.append(f"   - target CGPA {kb.value(p, 'min_cgpa'):g}; yours is {cgpa:.2f}")
            explain.append((f"Why is {kb.label(p)} rated '{status.replace('_', ' ')}'?", (s, status, p)))
        explain.append(("Where does the CGPA come from?", (s, "cgpa", cgpa)))

        ans = f"**Career guidance — {sname}** (CGPA {cgpa:.2f})\n\n" + "\n".join(lines)

        if re.search(r"placement|company|companies|recruit|campus drive|hiring|shortlist", text):
            pl = ["", "**Placement eligibility**"]
            for f in kb.query(None, "type", "Company"):
                co = f[0]
                if kb.holds(s, "placement_eligible", co):
                    pl.append(f"- ✅ {kb.label(co)} (cut-off {kb.value(co, 'min_cgpa'):g})")
                    explain.append((f"Why eligible for {kb.label(co)}?", (s, "placement_eligible", co)))
                else:
                    why = ("CGPA below cut-off" if kb.holds(s, "placement_blocked_cgpa", co) else "active backlog")
                    fact = ((s, "placement_blocked_cgpa", co) if kb.holds(s, "placement_blocked_cgpa", co)
                            else (s, "placement_blocked_backlog", co))
                    pl.append(f"- ❌ {kb.label(co)} — {why}")
                    explain.append((f"Why blocked for {kb.label(co)}?", fact))
            ans += "\n" + "\n".join(pl)
        return AgentResult(self.name, ans, explain)

    def _learn_hint(self, student: str, skill: str) -> str:
        teachers = [f[0] for f in self.kb.query(None, "teaches", skill)]
        for c in teachers:
            if self.kb.holds(student, "completed", c):
                return f"**{skill}** → you passed {self.title(c)}; prove it with a project or certificate"
            if self.current(student, c):
                return f"learn **{skill}** → you are already studying {self.title(c)}"
            ok, _ = self.ask("AcademicAgent", "registerable", student=student, course=c)
            if ok:
                return f"learn **{skill}** → register for {self.title(c)}"
        if teachers:
            return f"learn **{skill}** → {self.title(teachers[0])} (finish its prerequisites first)"
        return f"learn **{skill}** → self-study and build a small project"


AGENT_CLASSES = [AttendanceAgent, ExamAgent, AcademicAgent, CareerAgent]
