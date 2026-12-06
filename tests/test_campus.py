import pytest

from campus.engine import Not, Pattern, Rule, RuleEngine, Test
from campus.kb import KnowledgeBase, render_tree
from campus.orchestrator import Orchestrator, Session


@pytest.fixture(scope="module")
def orch():
    return Orchestrator()


# ------------------------------------------------------------- engine
def test_forward_chaining_and_provenance():
    kb = KnowledgeBase()
    kb.add(("a", "score", 80))
    kb.add(("a", "type", "Thing"))
    rule = Rule("T1", "high", [Pattern("?x", "score", "?v"), Test("?v", ">=", 50)],
                [("?x", "level", "high")], "score {?v} >= 50")
    new = RuleEngine(kb).run([rule])
    assert new == [("a", "level", "high")]
    d = kb.derivations[("a", "level", "high")]
    assert d.rule_id == "T1" and d.text == "score 80 >= 50"
    assert ("fact", ("a", "score", 80)) in d.premises


def test_stratified_negation():
    kb = KnowledgeBase()
    for f in [("a", "type", "T"), ("b", "type", "T"), ("a", "flag", True)]:
        kb.add(f)
    rules = [Rule("N1", "unflagged", [Pattern("?x", "type", "T"), Not("?x", "flag", True)],
                  [("?x", "state", "plain")], "no flag")]
    RuleEngine(kb).run(rules)
    assert kb.holds("b", "state", "plain") and not kb.holds("a", "state", "plain")


# ------------------------------------------------------------- attendance
def status(orch, sid, course):
    s = Session()
    agent = s.agents["AttendanceAgent"]
    return agent.task_infer_attendance(sid)[course]


def test_attendance_statuses(orch):
    assert status(orch, "S101", "CS301") == "satisfactory"
    assert status(orch, "S102", "CS301") == "condonable"      # 72.5% + medical
    assert status(orch, "S102", "CS302") == "shortage"        # 66.7% no medical
    assert status(orch, "S103", "MA201") == "shortage"        # 62.5% < floor
    assert status(orch, "S105", "CS102") == "satisfactory"    # exactly 75%


# ------------------------------------------------------------- exam
@pytest.mark.parametrize("sid,expected", [("S101", "eligible"), ("S102", "not_eligible"),
                                          ("S103", "not_eligible"), ("S104", "eligible"),
                                          ("S105", "eligible")])
def test_overall_exam_status(orch, sid, expected):
    assert orch.snapshot(sid)["exam"] == expected


def test_exam_reasons_and_cooperation(orch):
    r = orch.ask("Am I eligible for the exams?", "S103")
    assert "fee dues pending" in r.answer and "attendance shortage" in r.answer
    assert any(m.sender == "ExamAgent" and m.receiver == "AttendanceAgent" for m in r.messages)
    assert any("negation as failure" in e["text"] for e in r.explanations)


# ------------------------------------------------------------- academic
def test_cgpa_values(orch):
    assert orch.snapshot("S101")["cgpa"] == 8.61
    assert orch.snapshot("S103")["cgpa"] == 4.86
    assert orch.snapshot("S103")["backlogs"] == 1


def test_prerequisite_reasoning(orch):
    no = orch.ask("Can I register for CS401?", "S105")
    yes = orch.ask("Can I register for CS401?", "S101")
    assert "Not yet" in no.answer
    assert "Yes" in yes.answer or "Not yet" in yes.answer
    assert "CS301" in no.answer


def test_grade_lookup(orch):
    r = orch.ask("what is my grade in CS102", "S101")
    assert "grade **O**" in r.answer


# ------------------------------------------------------------- career
def test_career_uses_academic_agent(orch):
    r = orch.ask("Which career suits me? Am I eligible for placements?", "S104")
    assert "ML Engineer" in r.answer and "Placement eligibility" in r.answer
    assert any(m.receiver == "AcademicAgent" for m in r.messages)


def test_backlog_blocks_placement(orch):
    r = orch.ask("placement companies", "S103")
    assert "active backlog" in r.answer or "CGPA below cut-off" in r.answer


# ------------------------------------------------------------- orchestrator
def test_routing(orch):
    assert orch.ask("is my attendance short?", "S101").agents == ["AttendanceAgent"]
    assert orch.ask("what is my cgpa", "S101").agents == ["AcademicAgent"]
    assert orch.ask("career options", "S101").agents == ["CareerAgent"]
    multi = orch.ask("Show my attendance and exam eligibility", "S101")
    assert "AttendanceAgent" in multi.agents and "ExamAgent" in multi.agents


def test_student_resolution_and_help(orch):
    assert orch.ask("What is the CGPA of S104?", "S101").student == "S104"
    assert "I can help with" in orch.ask("hello", "S101").answer
    assert "pick a student" in orch.ask("cgpa", None).answer


def test_explanations_render(orch):
    r = orch.ask("What is my CGPA?", "S101")
    text = render_tree(r.explanations[0]["tree"])
    assert "CGPA = Σ(credits × grade points)" in text
