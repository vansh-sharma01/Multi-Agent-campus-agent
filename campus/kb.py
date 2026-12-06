"""Shared knowledge base (the agents' blackboard), data loader and explanations."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .engine import Derivation, Fact

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_TEMPLATE = re.compile(r"\{(\?\w+)\}")

ONTOLOGY = [
    ("Student", "subclass_of", "Person"),
    ("Course", "subclass_of", "AcademicEntity"),
    ("Enrollment", "subclass_of", "AcademicEntity"),
    ("CareerPath", "subclass_of", "CareerEntity"),
    ("Company", "subclass_of", "CareerEntity"),
]


class KnowledgeBase:
    """Triple store.  Insertion-ordered so output is deterministic."""

    def __init__(self) -> None:
        self.facts: dict[Fact, str] = {}          # fact -> "given" | "derived"
        self._by_pred: dict[str, dict[Fact, None]] = {}
        self.derivations: dict[Fact, Derivation] = {}
        self.labels: dict[str, str] = {}

    # -- storage -----------------------------------------------------------
    def add(self, fact: Fact, derivation: Derivation | None = None) -> bool:
        if fact in self.facts:
            return False
        self.facts[fact] = "derived" if derivation else "given"
        self._by_pred.setdefault(fact[1], {})[fact] = None
        if derivation:
            self.derivations[fact] = derivation
        return True

    def query(self, s=None, p=None, o=None) -> list[Fact]:
        pool = self._by_pred.get(p, {}) if p is not None else self.facts
        return [f for f in pool if (s is None or f[0] == s) and (o is None or f[2] == o)]

    def value(self, s, p, default=None):
        hits = self.query(s, p)
        return hits[0][2] if hits else default

    def values(self, s, p) -> list:
        return [f[2] for f in self.query(s, p)]

    def holds(self, s, p, o) -> bool:
        return bool(self.query(s, p, o))

    # -- presentation ------------------------------------------------------
    def label(self, v) -> str:
        if isinstance(v, bool):
            return "yes" if v else "no"
        if isinstance(v, float):
            return f"{v:g}"
        return self.labels.get(v, str(v)) if isinstance(v, str) else str(v)

    def fill(self, text: str, bindings: dict) -> str:
        return _TEMPLATE.sub(lambda m: self.label(bindings.get(m.group(1), m.group(1))), text)

    def human(self, fact: Fact) -> str:
        s, p, o = fact
        if ":" in p:
            base, arg = p.split(":", 1)
            pred = f"{base.replace('_', ' ')} {self.label(arg)}"
        else:
            pred = p.replace("_", " ")
        return f"{self.label(s)} — {pred} — {self.label(o)}"

    # -- explanation -------------------------------------------------------
    def explain(self, fact: Fact, max_depth: int = 6, _path: tuple = ()) -> dict:
        """Proof tree for a fact: which rule produced it and from what premises."""
        node = {"fact": self.human(fact), "raw": fact}
        d = self.derivations.get(fact)
        if d is None:
            node.update(kind="given", children=[])
            return node
        node.update(kind="derived", rule=d.rule_id, rule_name=d.rule_name, agent=d.agent,
                    text=d.text, children=[])
        if max_depth <= 0:
            node["children"].append({"kind": "note", "fact": "… (further support omitted)", "children": []})
            return node
        for kind, val in d.premises:
            if kind == "fact":
                if val in _path or val == fact:
                    continue
                node["children"].append(self.explain(val, max_depth - 1, _path + (fact,)))
            else:
                node["children"].append({"kind": kind, "fact": val, "children": []})
        return node


def render_tree(node: dict, indent: int = 0) -> str:
    pad = "    " * indent
    kind = node["kind"]
    if kind == "derived":
        line = f"{pad}✔ {node['fact']}\n{pad}    ⇐ [{node['rule']}] {node['text']}   (agent: {node['agent']})"
    elif kind == "given":
        line = f"{pad}• {node['fact']}   [given fact]"
    elif kind == "test":
        line = f"{pad}✓ test passed: {node['fact']}"
    elif kind == "not":
        line = f"{pad}∅ no fact exists for: {node['fact']}   [negation as failure]"
    else:
        line = f"{pad}{node['fact']}"
    return "\n".join([line] + [render_tree(c, indent + 1) for c in node["children"]])


# ---------------------------------------------------------------------------
def _read(name: str):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def load_kb(data_dir: Path | None = None) -> KnowledgeBase:
    """Turn the JSON campus records into triples (the *given* knowledge)."""
    global DATA_DIR
    if data_dir is not None:
        DATA_DIR = Path(data_dir)
    kb = KnowledgeBase()
    add = kb.add

    for fact in ONTOLOGY:
        add(fact)
    kb.labels["policy"] = "Campus policy"

    for k, v in _read("policies.json").items():
        add(("policy", k, v))

    for c in _read("courses.json"):
        code = c["code"]
        kb.labels[code] = f"{code} ({c['title']})"
        add((code, "type", "Course"))
        add((code, "title", c["title"]))
        add((code, "credits", c["credits"]))
        for r in c["requires"]:
            add((code, "requires", r))
        for t in c["teaches"]:
            add((code, "teaches", t))
        for a in c.get("aliases", []):
            add((code, "alias", a.lower()))

    careers = _read("careers.json")
    for p in careers["paths"]:
        pid = p["id"]
        kb.labels[pid] = p["title"]
        add((pid, "type", "CareerPath"))
        add((pid, "title", p["title"]))
        add((pid, "domain", p["domain"]))
        add((pid, "min_cgpa", p["min_cgpa"]))
        for sk in p["skills"]:
            add((pid, "requires_skill", sk))
        for a in p.get("aliases", []):
            add((pid, "alias", a.lower()))
    for co in careers["companies"]:
        kb.labels[co["id"]] = co["name"]
        add((co["id"], "type", "Company"))
        add((co["id"], "min_cgpa", co["min_cgpa"]))

    for s in _read("students.json"):
        sid = s["id"]
        kb.labels[sid] = s["name"]
        add((sid, "type", "Student"))
        add((sid, "name", s["name"]))
        add((sid, "program", s["program"]))
        add((sid, "semester", s["semester"]))
        add((sid, "fee_status", s["fees"]))
        for sk in s["skills"]:
            add((sid, "has_skill", sk))
        for it in s["interests"]:
            add((sid, "interested_in", it))
        for h in s["history"]:
            e = f"enr:{sid}:{h['course']}:h"
            kb.labels[e] = f"{s['name']}'s {h['course']} (completed)"
            for f in [(e, "type", "Enrollment"), (e, "student", sid), (e, "course", h["course"]),
                      (e, "status", "completed"), (e, "total_marks", h["marks"])]:
                add(f)
        for cur in s["current"]:
            e = f"enr:{sid}:{cur['course']}:c"
            kb.labels[e] = f"{s['name']}'s {cur['course']} (current)"
            pct = round(cur["attended"] / cur["held"] * 100, 1)
            for f in [(e, "type", "Enrollment"), (e, "student", sid), (e, "course", cur["course"]),
                      (e, "status", "current"), (e, "classes_held", cur["held"]),
                      (e, "classes_attended", cur["attended"]), (e, "attendance", pct),
                      (e, "internal_marks", cur["internal"]),
                      (e, "medical_certificate", bool(cur["medical"]))]:
                add(f)
    return kb
