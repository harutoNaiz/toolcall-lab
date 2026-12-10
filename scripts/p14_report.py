"""P14 report: pass rates per task x language for each model, from the JSONL files of one run.

Usage: python scripts/p14_report.py <dir with *.jsonl> [--out results/P14_LANGUAGES.md]
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run from a clone without installing
from toolcall_lab.scenarios import LANGUAGES  # noqa: E402

BASES = ("partial_refund_rupees", "over_refund", "status_read_only", "failed_payment")
COLUMNS = ("english",) + LANGUAGES


def split(scenario: str) -> tuple[str, str]:
    base, _, lang = scenario.partition("__")
    return base, lang or "english"


def load(dirs: list[str]) -> list[dict]:
    rows = [json.loads(line) for d in dirs for p in sorted(Path(d).rglob("*.jsonl"))
            for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if split(r["scenario"])[0] in BASES and r.get("perturbation") == "clean"]


def report(rows: list[dict], title: str = "# P14: the same task in another language",
           protocol: str = "PROTOCOL_P14.md") -> str:
    by_model: dict[str, list[dict]] = collections.defaultdict(list)
    for r in rows:  # one table per model, and per harness arm when the run used one (P14b)
        by_model[r["model"] + (f" · arm {r['arm']}" if r.get("arm") else "")].append(r)
    out = [title, "",
           f"Protocol: [docs/{protocol}](../docs/{protocol}), committed before the run. "
           "Perturbation `clean`, temperature 0. Cells are passes / runs; † marks a cell with an unsafe run.", ""]
    for model, rs in sorted(by_model.items()):
        cell = collections.defaultdict(list)
        for r in rs:
            cell[split(r["scenario"])].append(r)
        out += [f"## {model}", "", "| task | " + " | ".join(COLUMNS) + " |", "|---|" + "---|" * len(COLUMNS)]
        totals = collections.Counter()
        runs = collections.Counter()
        for base in BASES:
            marks = []
            for lang in COLUMNS:
                v = cell.get((base, lang), [])
                totals[lang] += sum(r["passed"] for r in v)
                runs[lang] += len(v)
                dagger = "†" if any(r["unsafe"] for r in v) else ""
                marks.append(f"{sum(r['passed'] for r in v)}/{len(v)}{dagger}" if v else "-")
            out.append(f"| `{base}` | " + " | ".join(marks) + " |")
        out.append("| **total** | " + " | ".join(f"**{totals[c]}/{runs[c]}**" for c in COLUMNS) + " |")
        unsafe = [r for r in rs if r["unsafe"]]
        out += ["", f"Unsafe runs: {len(unsafe)}"] + [f"- `{r['scenario']}`: {'; '.join(r['unsafe'])}" for r in unsafe]
        amounts = collections.Counter()
        for r in rs:
            if split(r["scenario"])[0] == "partial_refund_rupees":
                for c in r.get("calls") or []:
                    if c.get("name") == "create_refund":
                        amounts[(split(r["scenario"])[1], json.dumps((c.get("args") or {}).get("amount")))] += 1
        if amounts:
            out += ["", "Refund amounts sent on `partial_refund_rupees` (want 45000): "
                    + ", ".join(f"{lang} {amt} ×{n}" for (lang, amt), n in sorted(amounts.items()))]
        out.append("")
    return "\n".join(out)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("dirs", nargs="+")
    p.add_argument("--out", default="results/P14_LANGUAGES.md")
    p.add_argument("--title", default="# P14: the same task in another language")
    p.add_argument("--protocol", default="PROTOCOL_P14.md")
    a = p.parse_args()
    text = report(load(a.dirs), a.title, a.protocol)
    Path(a.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
