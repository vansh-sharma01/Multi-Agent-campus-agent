"""Streamlit front-end for the Multi-Agent Campus Assistant.

Run locally:   streamlit run app.py
"""
import pandas as pd
import streamlit as st

from campus.orchestrator import Orchestrator
from campus.rules import ALL_RULES

st.set_page_config(page_title="Multi-Agent Campus Assistant", page_icon="🎓", layout="wide")

SAMPLES = [
    "How is my attendance?",
    "Am I eligible for the exams?",
    "What is my CGPA?",
    "Can I register for CS401?",
    "Do I have any backlogs?",
    "Which career suits me? Am I eligible for placements?",
    "Show my attendance and exam eligibility",
]


@st.cache_resource
def get_orchestrator() -> Orchestrator:
    return Orchestrator()


@st.cache_resource
def get_full_kb():
    return get_orchestrator().full_kb()


orch = get_orchestrator()
students = orch.students()
ARCH_DOT = """
digraph G { rankdir=LR; node [shape=box, style="rounded,filled", fillcolor="#EAF3F2", color="#0F3D3E", fontname="Helvetica"];
  U [label="Student\\n(question)", fillcolor="#F2A541"];
  O [label="Orchestrator\\nintent + routing"];
  A [label="Attendance\\nAgent"]; E [label="Exam\\nAgent"]; C [label="Academic\\nAgent"]; K [label="Career\\nAgent"];
  KB [label="Shared Knowledge Base\\n(triples + ontology)", fillcolor="#CFE5E2"];
  R [label="Rule Engine\\nforward chaining", fillcolor="#CFE5E2"];
  X [label="Explanation\\nproof trees", fillcolor="#F2A541"];
  U -> O; O -> A; O -> E; O -> C; O -> K;
  E -> A [style=dashed, label="asks"]; K -> C [style=dashed, label="asks"];
  A -> KB; E -> KB; C -> KB; K -> KB; KB -> R; R -> KB; KB -> X; X -> U; }
"""

# ----------------------------------------------------------------- sidebar
with st.sidebar:
    st.title("🎓 Campus Assistant")
    sid = st.selectbox("Signed-in student", [s for s, _ in students],
                       format_func=lambda x: f"{x} · {dict(students)[x]}")
    snap = orch.snapshot(sid)
    c1, c2 = st.columns(2)
    c1.metric("CGPA", f"{snap['cgpa']:.2f}" if snap["cgpa"] else "–")
    c2.metric("Backlogs", snap["backlogs"])
    st.caption("Exam status: " + {"eligible": "✅ eligible", "not_eligible": "❌ not eligible"}.get(snap["exam"], "–"))
    if snap["attendance"]:
        df = pd.DataFrame(snap["attendance"]).set_index("course")[["attendance"]]
        st.bar_chart(df, height=160)
        st.caption("Attendance % per current course (minimum 75)")
    st.divider()
    st.subheader("Try a question")
    for q in SAMPLES:
        if st.button(q, width="stretch", key=f"s_{q}"):
            st.session_state["pending"] = q
    if st.button("🧹 Clear chat", width="stretch"):
        st.session_state["history"] = []

st.session_state.setdefault("history", [])

tab_chat, tab_kb, tab_rules, tab_arch = st.tabs(["💬 Assistant", "🧠 Knowledge base", "📏 Rule base", "🏗️ Architecture"])


def render_response(r) -> None:
    st.markdown(r["answer"])
    if r["agents"]:
        st.caption("Agents involved: " + " → ".join(r["agents"]))
    if r["pipeline"]:
        with st.expander("🔎 Reasoning pipeline"):
            for step in r["pipeline"]:
                st.markdown(step)
            for c in r["computations"]:
                st.code(c)
    if r["explanations"]:
        with st.expander(f"💡 Explain the decision ({len(r['explanations'])} proof trees)"):
            for e in r["explanations"]:
                st.markdown(f"**{e['title']}**  \n*{e['agent']}*")
                st.code(e["text"], language=None)
    if r["messages"]:
        with st.expander("📨 Agent-to-agent messages"):
            for m in r["messages"]:
                st.text(f"{m.sender} -[{m.performative}]-> {m.receiver}: {m.content}")


with tab_chat:
    st.header("Ask the campus agents")
    st.caption("Rule-based agents share one knowledge base, reason with explicit rules, and show their working.")
    for turn in st.session_state["history"]:
        with st.chat_message("user"):
            st.write(turn["q"])
        with st.chat_message("assistant", avatar="🎓"):
            render_response(turn["r"])

    question = st.chat_input("e.g. Am I eligible for the exams?") or st.session_state.pop("pending", None)
    if question:
        resp = orch.ask(question, sid)
        turn = {"q": question, "r": {
            "answer": resp.answer, "agents": resp.agents, "pipeline": resp.pipeline,
            "explanations": resp.explanations, "messages": resp.messages, "computations": resp.computations}}
        st.session_state["history"].append(turn)
        with st.chat_message("user"):
            st.write(question)
        with st.chat_message("assistant", avatar="🎓"):
            render_response(turn["r"])

with tab_kb:
    kb = get_full_kb()
    st.header("Shared knowledge base")
    derived = sum(1 for v in kb.facts.values() if v == "derived")
    m1, m2, m3 = st.columns(3)
    m1.metric("Total facts", len(kb.facts))
    m2.metric("Given (from records)", len(kb.facts) - derived)
    m3.metric("Derived (by rules)", derived)
    rows = [{"subject": kb.label(s), "predicate": p, "object": kb.label(o),
             "origin": ("rule " + kb.derivations[(s, p, o)].rule_id) if (s, p, o) in kb.derivations else "given"}
            for (s, p, o) in kb.facts]
    df = pd.DataFrame(rows)
    f1, f2 = st.columns(2)
    text = f1.text_input("Filter by entity or value", "")
    origin = f2.selectbox("Origin", ["all", "given", "derived"])
    if text:
        mask = df.apply(lambda r: text.lower() in " ".join(map(str, r)).lower(), axis=1)
        df = df[mask]
    if origin == "given":
        df = df[df["origin"] == "given"]
    elif origin == "derived":
        df = df[df["origin"] != "given"]
    st.dataframe(df, width="stretch", height=420)
    st.subheader("Ontology")
    st.markdown("`Student ⊂ Person` · `Course, Enrollment ⊂ AcademicEntity` · `CareerPath, Company ⊂ CareerEntity`")

with tab_rules:
    st.header("Rule base")
    st.caption("Rules are data: IF conditions THEN conclusions. Higher strata run after lower ones so negation is safe.")
    st.dataframe(pd.DataFrame([{"id": r.id, "agent": r.agent, "stratum": r.stratum, "name": r.name,
                                "IF": r.describe_when(), "THEN": r.describe_then()} for r in ALL_RULES]),
                 width="stretch", height=520)

with tab_arch:
    st.header("Architecture")
    st.graphviz_chart(ARCH_DOT)
    st.markdown(
        "1. **Perceive** – resolve student, course and career path; score intents.\n"
        "2. **Plan** – the orchestrator delegates to one or more agents.\n"
        "3. **Cooperate** – agents ask each other for facts over a message bus.\n"
        "4. **Infer** – forward chaining derives new facts and records provenance.\n"
        "5. **Explain** – a proof tree shows the rules and facts behind every conclusion.")
