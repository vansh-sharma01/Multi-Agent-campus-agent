# 🎓 Multi-Agent Campus Assistant

A system of **cooperating AI agents** for campus tasks — academic queries, attendance, examination
eligibility and career guidance. The agents **share one knowledge base**, **reason with explicit
rules** before answering, and can **explain every decision** with a proof tree.

The project demonstrates the four things the brief asks for:

| Focus | How it is done here |
|---|---|
| **Knowledge representation** | `(subject, predicate, object)` triples + a small ontology (`Student ⊂ Person`, …) + campus policies as facts |
| **Rules / logic** | 37 IF–THEN rules owned by the agents, in `campus/rules.py` (data, not hard-coded `if`s) |
| **Inference** | Forward chaining to a fixpoint with stratified negation-as-failure (`campus/engine.py`) |
| **Explanation** | Every derived fact stores its rule, bindings and premises → a proof tree shown in the UI |

## Agents

| Agent | Responsibility | Asks |
|---|---|---|
| **Orchestrator** | Resolves student / course / career path, scores intent, delegates, assembles the answer + explanation | — |
| **AttendanceAgent** | 75 % rule, medical condonation (65 % floor), classes-to-attend / classes-you-can-miss | — |
| **ExamAgent** | Attendance + internal marks + fee clearance → eligible / eligible with condonation / ineligible, with reasons | AttendanceAgent |
| **AcademicAgent** | Grades, CGPA, backlogs, prerequisite checks, course registration | — |
| **CareerAgent** | Skill-gap analysis, career-path fit, placement eligibility, what to study next | AcademicAgent |

Agents talk over a message bus (`request` / `inform`), and the messages are visible in the UI.

## Run it

```bash
pip install -r requirements.txt
streamlit run app.py            # web UI
python -m campus "Am I eligible for the exams?" --student S103 --explain   # CLI
pip install -r requirements-dev.txt && pytest                               # tests
```

Sample students (in `data/students.json`): `S101` Aarav (all good), `S102` Riya (condonation case),
`S103` Karan (fees pending, backlog, attendance shortage), `S104` Meera (top performer),
`S105` Rohan (borderline attendance, missing prerequisite).

Try: *"How is my attendance?"*, *"Am I eligible for the exams?"*, *"Can I register for CS401?"*,
*"What is my CGPA?"*, *"Which career suits me? Am I eligible for placements?"*

## Deploy on Streamlit Community Cloud (free)

1. Open <https://share.streamlit.io> and sign in with GitHub.
2. **Create app → Deploy a public app from GitHub**.
3. Repository: `vansh-sharma01/Multi-Agent-campus-agent` · Branch: `main` · Main file path: `app.py`.
4. Click **Deploy**. Dependencies come from `requirements.txt`; no secrets or API keys are needed.

## Project layout

```
app.py                 Streamlit UI (chat, knowledge-base explorer, rule base, architecture)
campus/engine.py       Rule engine: patterns, negation, tests, provenance
campus/kb.py           Triple store, JSON loader, proof-tree explanation
campus/rules.py        The rule base, grouped by owning agent
campus/agents.py       Attendance, Exam, Academic, Career agents + message bus
campus/orchestrator.py Intent scoring, routing, answer assembly
data/*.json            Students, courses, careers, policies
tests/                 Pytest suite
docs/                  Presentation (PPTX)
```

## Design notes

- **Symbolic and deterministic**: the same question always gives the same answer, and every answer can be
  traced to rules and facts. No external API or LLM is required.
- Arithmetic that is not logic (CGPA averaging, "classes needed") is done in Python by the agent and is
  recorded in the proof tree / reasoning pipeline.
- Replace `data/*.json` with a real ERP/LMS export to use real records; add rules by appending to `campus/rules.py`.
- Extension idea: put an LLM in front of the Orchestrator for natural-language understanding while keeping the
  rule engine as the source of truth.
