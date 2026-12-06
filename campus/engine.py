"""Forward-chaining rule engine with stratified negation and full provenance.

Knowledge is stored as (subject, predicate, object) triples.  A rule is
IF <patterns / negations / tests> THEN <new triples>.  Every derived triple
records *which rule fired*, *with which variable bindings* and *which premises
supported it* -- this is what powers the explanation facility.
"""
from __future__ import annotations

import operator
import re
from dataclasses import dataclass, field
from typing import Any, Iterator

Fact = tuple  # (subject, predicate, object)

OPS = {
    ">=": operator.ge, "<=": operator.le, ">": operator.gt,
    "<": operator.lt, "==": operator.eq, "!=": operator.ne,
}
_TEMPLATE = re.compile(r"\{(\?\w+)\}")


def is_var(term: Any) -> bool:
    return isinstance(term, str) and term.startswith("?")


def subst(term: Any, bindings: dict) -> Any:
    """Replace ``?x`` by its binding and ``{?x}`` inside strings (templates)."""
    if isinstance(term, str):
        if term.startswith("?"):
            return bindings.get(term, term)
        if "{?" in term:
            return _TEMPLATE.sub(lambda m: str(bindings.get(m.group(1), m.group(1))), term)
    return term


@dataclass(frozen=True)
class Pattern:
    """Positive condition: a matching fact must exist."""
    s: Any
    p: Any
    o: Any


@dataclass(frozen=True)
class Not:
    """Negation as failure: no matching fact may exist (stratified)."""
    s: Any
    p: Any
    o: Any


@dataclass(frozen=True)
class Test:
    """Arithmetic / comparison test on bound variables or constants."""
    __test__ = False  # not a pytest class
    left: Any
    op: str
    right: Any


@dataclass
class Rule:
    id: str
    name: str
    when: list
    then: list
    text: str                 # human-readable justification with {?var} placeholders
    stratum: int = 0
    agent: str = ""

    def describe_when(self) -> str:
        parts = []
        for c in self.when:
            if isinstance(c, Pattern):
                parts.append(f"({c.s} {c.p} {c.o})")
            elif isinstance(c, Not):
                parts.append(f"NOT ({c.s} {c.p} {c.o})")
            else:
                parts.append(f"{c.left} {c.op} {c.right}")
        return "  AND  ".join(parts)

    def describe_then(self) -> str:
        return "  AND  ".join("(" + " ".join(str(x) for x in t) + ")" for t in self.then)


@dataclass
class Derivation:
    fact: Fact
    rule_id: str
    rule_name: str
    agent: str
    text: str
    premises: list = field(default_factory=list)   # [("fact", Fact) | ("test", str) | ("not", str)]
    bindings: dict = field(default_factory=dict)


class RuleEngine:
    """Naive-but-clear forward chaining, run to a fixpoint per stratum."""

    def __init__(self, kb):
        self.kb = kb

    # -- public ------------------------------------------------------------
    def run(self, rules: list[Rule]) -> list[Fact]:
        new_facts: list[Fact] = []
        for stratum in sorted({r.stratum for r in rules}):
            layer = [r for r in rules if r.stratum == stratum]
            changed = True
            while changed:
                changed = False
                for rule in layer:
                    for bindings, premises in list(self._solve(rule.when, {}, [])):
                        for template in rule.then:
                            fact = tuple(subst(t, bindings) for t in template)
                            if any(is_var(x) for x in fact):
                                raise ValueError(f"Rule {rule.id} left a variable unbound: {fact}")
                            if fact in self.kb.facts:
                                continue
                            deriv = Derivation(
                                fact=fact, rule_id=rule.id, rule_name=rule.name,
                                agent=rule.agent, text=self.kb.fill(rule.text, bindings),
                                premises=premises, bindings=dict(bindings),
                            )
                            self.kb.add(fact, deriv)
                            new_facts.append(fact)
                            changed = True
        return new_facts

    # -- matching ----------------------------------------------------------
    def _solve(self, conds: list, b: dict, premises: list) -> Iterator[tuple[dict, list]]:
        if not conds:
            yield b, premises
            return
        c, rest = conds[0], conds[1:]
        if isinstance(c, Pattern):
            pat = tuple(subst(x, b) for x in (c.s, c.p, c.o))
            args = [None if is_var(x) else x for x in pat]
            for fact in self.kb.query(*args):
                nb = self._unify(pat, fact, b)
                if nb is not None:
                    yield from self._solve(rest, nb, premises + [("fact", fact)])
        elif isinstance(c, Not):
            pat = tuple(subst(x, b) for x in (c.s, c.p, c.o))
            args = [None if is_var(x) else x for x in pat]
            if not self.kb.query(*args):
                shown = " · ".join("anything" if is_var(x) else self.kb.label(x) for x in pat)
                yield from self._solve(rest, b, premises + [("not", shown)])
        elif isinstance(c, Test):
            left, right = subst(c.left, b), subst(c.right, b)
            if is_var(left) or is_var(right):
                raise ValueError(f"Unbound variable in test {c}")
            try:
                ok = OPS[c.op](left, right)
            except TypeError:
                ok = False
            if ok:
                yield from self._solve(rest, b, premises + [("test", f"{self.kb.label(left)} {c.op} {self.kb.label(right)}")])
        else:  # pragma: no cover
            raise TypeError(c)

    @staticmethod
    def _unify(pat: tuple, fact: Fact, b: dict) -> dict | None:
        nb = dict(b)
        for pt, fv in zip(pat, fact):
            if is_var(pt):
                if pt in nb:
                    if nb[pt] != fv:
                        return None
                else:
                    nb[pt] = fv
            elif pt != fv:
                return None
        return nb
