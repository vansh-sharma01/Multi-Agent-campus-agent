"""CLI demo:  python -m campus "Am I eligible for the exams?" --student S103"""
import argparse

from .orchestrator import Orchestrator


def main() -> None:
    ap = argparse.ArgumentParser(description="Multi-Agent Campus Assistant")
    ap.add_argument("question")
    ap.add_argument("--student", default="S101")
    ap.add_argument("--explain", action="store_true", help="print the full proof trees")
    a = ap.parse_args()
    r = Orchestrator().ask(a.question, a.student)
    print(r.answer)
    print("\nAgents:", ", ".join(r.agents))
    print("\nMessages:")
    for m in r.messages:
        print(f"  {m.sender} -[{m.performative}]-> {m.receiver}: {m.content}")
    if a.explain:
        for e in r.explanations:
            print(f"\n=== {e['title']} ===\n{e['text']}")


if __name__ == "__main__":
    main()
