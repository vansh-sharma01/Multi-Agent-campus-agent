"""Orchestrator: perceives the question, routes it to agents, assembles the answer
and attaches the explanation (proof trees, message log, reasoning pipeline)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .agents import AGENT_CLASSES, AgentResult, MessageBus, Request
from .engine import RuleEngine
from .kb import KnowledgeBase, load_kb, render_tree
from .rules import ALL_RULES, CORE_RULES

# keyword -> weight, per intent.  Simple, transparent intent classification.
INTENT_KEYWORDS = {
    "attendance": {r"attendance": 3, r"present": 1, r"absent": 2, r"shortage": 2, r"condon": 3,
                   r"bunk": 2, r"miss(?:ed)? class": 2, r"75\s*%": 2, r"classes?": 1, r"medical": 1},
    "exam": {r"exam": 3, r"hall ?ticket": 3, r"detain": 3, r"appear": 2, r"eligib": 1,
             r"allowed to (?:sit|write)": 3, r"internal": 1, r"admit card": 3},
    "academic": {r"cgpa": 3, r"gpa": 3, r"grade": 2, r"marks": 2, r"result": 2, r"prereq": 3,
                 r"register": 3, r"enrol": 2, r"credits?": 2, r"backlog": 3, r"arrear": 3,
                 r"course": 1, r"subject": 1, r"semester": 1, r"can i take": 3, r"fail": 2},
    "career": {r"career": 3, r"job": 2, r"placement": 3, r"internship": 3, r"skill": 2, r"role": 1,
               r"compan": 2, r"interview": 2, r"upskill": 3, r"recruit": 2, r"become": 2, r"path": 1,
               r"hiring": 2, r"future": 1},
}
AGENT_FOR = {"attendance": "AttendanceAgent", "exam": "ExamAgent",
             "academic": "AcademicAgent", "career": "CareerAgent"}
ORDER = ["attendance", "exam", "academic", "career"]


@dataclass
class Response:
    answer: str
    intents: dict = field(default_factory=dict)
    agents: list = field(default_factory=list)
    student: str | None = None
    pipeline: list = field(default_factory=list)
    messages: list = field(default_factory=list)
    explanations: list = field(default_factory=list)   # [{"title","tree","text"}]
    computations: list = field(default_factory=list)


class Session:
    """One fully isolated reasoning session: fresh KB, engine, bus and agents."""

    def __init__(self) -> None:
        self.kb: KnowledgeBase = load_kb()
        self.engine = RuleEngine(self.kb)
        self.engine.run(CORE_RULES)
        self.bus = MessageBus()
        self.agents = {cls.name: cls(self.kb, self.engine, self.bus) for cls in AGENT_CLASSES}


class Orchestrator:
    def __init__(self) -> None:
        self._meta = Session().kb

    # -- directory ---------------------------------------------------------
    def students(self) -> list[tuple[str, str]]:
        return [(f[0], self._meta.label(f[0])) for f in self._meta.query(None, "type", "Student")]

    def full_kb(self) -> KnowledgeBase:
        """A KB with every agent's inference run for everyone (for the explorer UI)."""
        sess = Session()
        for sid, _ in self.students():
            sess.agents["AcademicAgent"].task_compute_cgpa(sid)
        for name in ("AttendanceAgent", "ExamAgent", "CareerAgent"):
            sess.agents[name].infer()
        return sess.kb

    def snapshot(self, student: str) -> dict:
        sess = Session()
        cgpa = sess.agents["AcademicAgent"].task_compute_cgpa(student)
        sess.agents["AttendanceAgent"].infer()
        sess.agents["ExamAgent"].infer()
        kb = sess.kb
        att = []
        for f in kb.query(None, "student", student):
            if kb.holds(f[0], "status", "current"):
                att.append({"course": kb.value(f[0], "course"), "attendance": kb.value(f[0], "attendance"),
                            "status": kb.value(f[0], "attendance_status")})
        return {"cgpa": cgpa, "attendance": att, "exam": kb.value(student, "overall_exam_status"),
                "backlogs": len(kb.values(student, "has_backlog"))}

    # -- perception --------------------------------------------------------
    def classify(self, text: str) -> dict[str, int]:
        t = text.lower()
        return {intent: sum(w for pat, w in kws.items() if re.search(pat, t))
                for intent, kws in INTENT_KEYWORDS.items()}

    def _resolve_student(self, kb: KnowledgeBase, text: str, default: str | None) -> str | None:
        m = re.search(r"\bs\d{3}\b", text, re.I)
        if m and kb.holds(m.group(0).upper(), "type", "Student"):
            return m.group(0).upper()
        for f in kb.query(None, "type", "Student"):
            first = kb.label(f[0]).split()[0].lower()
            if re.search(rf"\b{first}\b", text.lower()):
                return f[0]
        return default

    def _resolve_course(self, kb: KnowledgeBase, text: str) -> str | None:
        for m in re.finditer(r"\b([A-Za-z]{2}\d{3})\b", text):
            if kb.holds(m.group(1).upper(), "type", "Course"):
                return m.group(1).upper()
        t = text.lower()
        for f in kb.query(None, "type", "Course"):
            names = [kb.value(f[0], "title").lower()] + kb.values(f[0], "alias")
            if any(re.search(rf"\b{re.escape(n)}\b", t) for n in names):
                return f[0]
        return None

    def _resolve_path(self, kb: KnowledgeBase, text: str) -> str | None:
        t = text.lower()
        best = None
        for f in kb.query(None, "type", "CareerPath"):
            names = [kb.value(f[0], "title").lower()] + kb.values(f[0], "alias")
            for n in names:
                if re.search(rf"\b{re.escape(n)}\b", t) and (best is None or len(n) > best[1]):
                    best = (f[0], len(n))
        return best[0] if best else None

    # -- main entry --------------------------------------------------------
    def ask(self, text: str, default_student: str | None = None) -> Response:
        sess = Session()
        kb = sess.kb
        pipeline = []
        student = self._resolve_student(kb, text, default_student)
        scores = self.classify(text)
        course = self._resolve_course(kb, text)
        path = self._resolve_path(kb, text)
        pipeline.append(f"**1 · Perception** — student: `{student or 'unknown'}`, course: `{course or '-'}`, "
                        f"career path: `{kb.label(path) if path else '-'}`")
        pipeline.append("**2 · Intent scoring** — " + ", ".join(f"{k}={v}" for k, v in scores.items()))

        top = max(scores.values())
        if student is None:
            return Response("Please pick a student in the sidebar (or mention an ID like **S101**) so I can look up the records.",
                            scores, pipeline=pipeline, student=None)
        if top == 0:
            return Response(self._help(kb, student), scores, pipeline=pipeline, student=student)
        chosen = [i for i in ORDER if scores[i] >= max(2, top * 0.6)] or [max(scores, key=scores.get)]
        # "can I take / register for <course>" is a registration (academic) question, not an exam one
        if "academic" in chosen and "exam" in chosen and re.search(r"register|enrol|prereq|can i take", text.lower()):
            chosen.remove("exam")
        pipeline.append("**3 · Planning** — delegate to " + ", ".join(AGENT_FOR[i] for i in chosen))

        req = Request(text, student, course, path)
        results: list[AgentResult] = [sess.agents[AGENT_FOR[i]].handle(req) for i in chosen]
        pipeline.append("**4 · Inference** — agents inferred new facts with forward chaining over the shared knowledge base "
                        f"({sum(1 for v in kb.facts.values() if v == 'derived')} derived facts this session)")
        pipeline.append("**5 · Explanation** — proof trees were generated from the recorded rule firings")

        explanations, comps = [], []
        for r in results:
            comps += [f"{r.agent}: {c}" for c in r.computations]
            for title, fact in r.explain:
                if fact in kb.facts:
                    tree = kb.explain(fact)
                    explanations.append({"title": title, "tree": tree, "text": render_tree(tree), "agent": r.agent})
        answer = "\n\n---\n\n".join(r.answer for r in results)
        return Response(answer, scores, [r.agent for r in results], student, pipeline,
                        list(sess.bus.log), explanations, comps)

    @staticmethod
    def _help(kb, student) -> str:
        return (f"Hi **{kb.label(student)}**! I can help with:\n\n"
                "- 📅 **Attendance** — *Is my attendance short anywhere?*\n"
                "- 📝 **Exam eligibility** — *Am I eligible for the exams?*\n"
                "- 🎓 **Academics** — *What is my CGPA? Can I register for CS401?*\n"
                "- 💼 **Career guidance** — *Which career suits me? Am I eligible for placements?*")
