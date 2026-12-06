"""The rule base.  Each agent owns a rule set; rules are data, not code.

Strata order the rules so that negation ("NOT ...") is only evaluated after the
facts it refers to are fully derived (stratified negation as failure).
"""
from .engine import Not, Pattern as P, Rule, Test as T

N = Not

# ---------------------------------------------------------------- core / ontology
CORE_RULES = [
    Rule("C1", "Type inheritance (ontology)",
         [P("?x", "type", "?c"), P("?c", "subclass_of", "?d")],
         [("?x", "type", "?d")],
         "{?x} is a {?c}, and every {?c} is a {?d}", agent="Orchestrator"),
]

# ---------------------------------------------------------------- attendance agent
_CUR = P("?e", "status", "current")
ATTENDANCE_RULES = [
    Rule("A1", "Attendance satisfactory",
         [_CUR, P("policy", "min_attendance", "?min"), P("?e", "attendance", "?a"), T("?a", ">=", "?min")],
         [("?e", "attendance_status", "satisfactory")],
         "attendance {?a}% is at least the required {?min}%", agent="AttendanceAgent"),
    Rule("A2", "Attendance condonable (medical)",
         [_CUR, P("policy", "min_attendance", "?min"), P("policy", "condonation_floor", "?floor"),
          P("?e", "attendance", "?a"), T("?a", "<", "?min"), T("?a", ">=", "?floor"),
          P("?e", "medical_certificate", True)],
         [("?e", "attendance_status", "condonable")],
         "attendance {?a}% is below {?min}% but not below the {?floor}% floor, and a medical certificate is on file",
         agent="AttendanceAgent"),
    Rule("A3", "Attendance shortage (no medical cover)",
         [_CUR, P("policy", "min_attendance", "?min"), P("policy", "condonation_floor", "?floor"),
          P("?e", "attendance", "?a"), T("?a", "<", "?min"), T("?a", ">=", "?floor"),
          P("?e", "medical_certificate", False)],
         [("?e", "attendance_status", "shortage")],
         "attendance {?a}% is below {?min}% and there is no medical certificate to condone it",
         agent="AttendanceAgent"),
    Rule("A4", "Attendance shortage (below condonation floor)",
         [_CUR, P("policy", "condonation_floor", "?floor"), P("?e", "attendance", "?a"), T("?a", "<", "?floor")],
         [("?e", "attendance_status", "shortage")],
         "attendance {?a}% is below the {?floor}% floor, so it cannot be condoned", agent="AttendanceAgent"),
]

# ---------------------------------------------------------------- academic agent
GRADE_BANDS = [(90, 101, "O", 10), (80, 90, "A+", 9), (70, 80, "A", 8), (60, 70, "B+", 7),
               (50, 60, "B", 6), (40, 50, "C", 5), (0, 40, "F", 0)]

ACADEMIC_RULES = [
    Rule(f"G{i}", f"Grade {g} from marks",
         [P("?e", "status", "completed"), P("?e", "total_marks", "?m"), T("?m", ">=", lo), T("?m", "<", hi)],
         [("?e", "grade", g), ("?e", "grade_points", pts)],
         f"marks {{?m}} fall in the {lo}–{min(hi - 1, 100)} band, which is grade {g} ({pts} points)",
         stratum=0, agent="AcademicAgent")
    for i, (lo, hi, g, pts) in enumerate(GRADE_BANDS, start=1)
] + [
    Rule("G8", "Course passed",
         [P("?e", "student", "?s"), P("?e", "course", "?c"), P("?e", "grade_points", "?g"),
          P("policy", "min_pass_points", "?pp"), T("?g", ">=", "?pp")],
         [("?s", "completed", "?c"), ("?e", "result", "pass")],
         "{?g} grade points meet the passing minimum of {?pp}", stratum=1, agent="AcademicAgent"),
    Rule("G9", "Backlog (course failed)",
         [P("?e", "student", "?s"), P("?e", "course", "?c"), P("?e", "grade_points", "?g"),
          P("policy", "min_pass_points", "?pp"), T("?g", "<", "?pp")],
         [("?s", "has_backlog", "?c"), ("?e", "result", "fail")],
         "{?g} grade points are below the passing minimum of {?pp}, so {?c} is a backlog",
         stratum=1, agent="AcademicAgent"),
    Rule("R1", "Missing prerequisite",
         [P("?s", "type", "Student"), P("?c", "type", "Course"), P("?c", "requires", "?p"),
          N("?s", "completed", "?p")],
         [("?s", "lacks_prereq_for:{?c}", "?p")],
         "{?c} requires {?p}, and the student has not passed {?p}", stratum=2, agent="AcademicAgent"),
    Rule("R2", "Eligible to register",
         [P("?s", "type", "Student"), P("?c", "type", "Course"),
          N("?s", "lacks_prereq_for:{?c}", "?x"), N("?s", "completed", "?c")],
         [("?s", "eligible_to_register", "?c")],
         "all prerequisites of {?c} are passed and {?c} itself is not yet passed", stratum=3, agent="AcademicAgent"),
]

# ---------------------------------------------------------------- exam eligibility agent
EXAM_RULES = [
    Rule("E1", "Internal marks adequate",
         [_CUR, P("policy", "min_internal_marks", "?m"), P("?e", "internal_marks", "?i"), T("?i", ">=", "?m")],
         [("?e", "internal_status", "ok")],
         "internal marks {?i} meet the minimum of {?m}", stratum=0, agent="ExamAgent"),
    Rule("E2", "Internal marks too low",
         [_CUR, P("policy", "min_internal_marks", "?m"), P("?e", "internal_marks", "?i"), T("?i", "<", "?m")],
         [("?e", "internal_status", "low")],
         "internal marks {?i} are below the minimum of {?m}", stratum=0, agent="ExamAgent"),
    Rule("E3", "Fees cleared",
         [_CUR, P("?e", "student", "?s"), P("?s", "fee_status", "paid")],
         [("?e", "fees_status", "clear")],
         "{?s} has paid all fees", stratum=0, agent="ExamAgent"),
    Rule("E4", "Fees pending",
         [_CUR, P("?e", "student", "?s"), P("?s", "fee_status", "pending")],
         [("?e", "fees_status", "pending")],
         "{?s} has pending fee dues", stratum=0, agent="ExamAgent"),
    Rule("E5", "Eligible for exam",
         [P("?e", "attendance_status", "satisfactory"), P("?e", "internal_status", "ok"),
          P("?e", "fees_status", "clear")],
         [("?e", "exam_eligibility", "eligible")],
         "attendance is satisfactory, internal marks are adequate and fees are clear",
         stratum=1, agent="ExamAgent"),
    Rule("E6", "Eligible for exam with condonation",
         [P("?e", "attendance_status", "condonable"), P("?e", "internal_status", "ok"),
          P("?e", "fees_status", "clear")],
         [("?e", "exam_eligibility", "eligible_with_condonation")],
         "attendance can be condoned on medical grounds; internal marks are adequate and fees are clear",
         stratum=1, agent="ExamAgent"),
    Rule("E7", "Reason: attendance shortage",
         [P("?e", "attendance_status", "shortage")],
         [("?e", "block_reason", "attendance shortage")],
         "the attendance requirement is not met", stratum=1, agent="ExamAgent"),
    Rule("E8", "Reason: low internal marks",
         [P("?e", "internal_status", "low")],
         [("?e", "block_reason", "internal marks below minimum")],
         "the internal-marks requirement is not met", stratum=1, agent="ExamAgent"),
    Rule("E9", "Reason: fee dues",
         [P("?e", "fees_status", "pending")],
         [("?e", "block_reason", "fee dues pending")],
         "fee dues must be cleared first", stratum=1, agent="ExamAgent"),
    Rule("E10", "Not eligible for exam",
         [_CUR, N("?e", "exam_eligibility", "eligible"), N("?e", "exam_eligibility", "eligible_with_condonation")],
         [("?e", "exam_eligibility", "ineligible")],
         "no eligibility rule fired for this course (NOT eligible AND NOT eligible-with-condonation)",
         stratum=2, agent="ExamAgent"),
    Rule("E11", "Student blocked from exams",
         [_CUR, P("?e", "student", "?s"), P("?e", "exam_eligibility", "ineligible")],
         [("?s", "overall_exam_status", "not_eligible"), ("?s", "blocked_enrollment", "?e")],
         "at least one registered course is ineligible", stratum=3, agent="ExamAgent"),
    Rule("E12", "Student fully eligible",
         [_CUR, P("?e", "student", "?s"), N("?s", "overall_exam_status", "not_eligible")],
         [("?s", "overall_exam_status", "eligible")],
         "none of the registered courses is blocked", stratum=4, agent="ExamAgent"),
]

# ---------------------------------------------------------------- career guidance agent
CAREER_RULES = [
    Rule("K1", "Skill gap for a career path",
         [P("?s", "type", "Student"), P("?p", "type", "CareerPath"), P("?p", "requires_skill", "?k"),
          N("?s", "has_skill", "?k")],
         [("?s", "missing_skill_for:{?p}", "?k")],
         "{?p} needs the skill '{?k}', which the student does not have yet", stratum=0, agent="CareerAgent"),
    Rule("K2", "Skill covered for a career path",
         [P("?s", "has_skill", "?k"), P("?p", "requires_skill", "?k")],
         [("?s", "covers_skill_for:{?p}", "?k")],
         "the student has '{?k}', required for {?p}", stratum=0, agent="CareerAgent"),
    Rule("K3", "Interest matches career domain",
         [P("?s", "interested_in", "?d"), P("?p", "domain", "?d")],
         [("?s", "interest_match", "?p")],
         "the student is interested in '{?d}', the domain of {?p}", stratum=0, agent="CareerAgent"),
    Rule("K4", "Ready for career path",
         [P("?s", "type", "Student"), P("?s", "cgpa", "?c"), P("?p", "type", "CareerPath"),
          P("?p", "min_cgpa", "?m"), T("?c", ">=", "?m"), N("?s", "missing_skill_for:{?p}", "?x")],
         [("?s", "ready_for", "?p")],
         "CGPA {?c} meets the {?m} cut-off and no required skill is missing", stratum=1, agent="CareerAgent"),
    Rule("K5", "Needs upskilling for career path",
         [P("?s", "cgpa", "?c"), P("?p", "type", "CareerPath"), P("?p", "min_cgpa", "?m"),
          T("?c", ">=", "?m"), P("?s", "missing_skill_for:{?p}", "?x")],
         [("?s", "needs_upskilling_for", "?p")],
         "CGPA {?c} meets the {?m} cut-off, but some required skills are missing", stratum=1, agent="CareerAgent"),
    Rule("K6", "CGPA below career cut-off",
         [P("?s", "cgpa", "?c"), P("?p", "type", "CareerPath"), P("?p", "min_cgpa", "?m"), T("?c", "<", "?m")],
         [("?s", "below_cgpa_for", "?p")],
         "CGPA {?c} is below the {?m} typically expected for {?p}", stratum=1, agent="CareerAgent"),
    Rule("K7", "Placement eligible",
         [P("?s", "cgpa", "?c"), P("?co", "type", "Company"), P("?co", "min_cgpa", "?m"),
          T("?c", ">=", "?m"), N("?s", "has_backlog", "?b")],
         [("?s", "placement_eligible", "?co")],
         "CGPA {?c} meets {?co}'s cut-off of {?m} and there is no active backlog", stratum=2, agent="CareerAgent"),
    Rule("K8", "Placement blocked by CGPA",
         [P("?s", "cgpa", "?c"), P("?co", "type", "Company"), P("?co", "min_cgpa", "?m"), T("?c", "<", "?m")],
         [("?s", "placement_blocked_cgpa", "?co")],
         "CGPA {?c} is below {?co}'s cut-off of {?m}", stratum=2, agent="CareerAgent"),
    Rule("K9", "Placement blocked by backlog",
         [P("?s", "has_backlog", "?b"), P("?co", "type", "Company")],
         [("?s", "placement_blocked_backlog", "?co")],
         "{?co} does not shortlist students with an active backlog ({?b})", stratum=2, agent="CareerAgent"),
]

ALL_RULES = CORE_RULES + ATTENDANCE_RULES + ACADEMIC_RULES + EXAM_RULES + CAREER_RULES
