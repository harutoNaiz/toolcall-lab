"""toolcall-lab command line.

  python -m toolcall_lab run --model qwen3:4b                       # all scenarios x all perturbations, local Ollama
  python -m toolcall_lab run --model qwen3:4b --scenario full_refund --perturbation clean -v
  python -m toolcall_lab run --model meta-llama/llama-3.3-70b-instruct --base-url https://openrouter.ai/api/v1 --api-key-env OPENROUTER_API_KEY
  python -m toolcall_lab report                                     # results/*.jsonl -> results/LEADERBOARD.md

API keys are read from environment variables only. Never commit them.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path

from openai import OpenAI

from .harness import ARMS
from .runner import PERTURBATIONS, run_one
from .scenarios import ALL_SCENARIOS, SCENARIOS

RESULTS = Path(__file__).resolve().parents[1] / "results"


def wait_for_memory(min_free_gb: float, model: str, base_url: str):
    """Low-RAM laptops: before each run, make sure there is headroom; if not, unload the model and wait."""
    try:
        import psutil
    except ImportError:
        return
    free = psutil.virtual_memory().available / 2**30
    if free >= min_free_gb:
        return
    print(f"  [memory] {free:.2f} GB free < {min_free_gb} GB: unloading model and waiting", flush=True)
    if "11434" in base_url:  # Ollama: keep_alive=0 unloads the model now
        try:
            import urllib.request
            req = urllib.request.Request(base_url.replace("/v1", "") + "/api/generate",
                                         data=json.dumps({"model": model, "keep_alive": 0}).encode(), method="POST")
            urllib.request.urlopen(req, timeout=30).read()
        except Exception:
            pass
    while psutil.virtual_memory().available / 2**30 < min_free_gb:
        time.sleep(30)
    print(f"  [memory] {psutil.virtual_memory().available / 2**30:.2f} GB free, continuing", flush=True)


def cmd_run(a):
    client = OpenAI(base_url=a.base_url, api_key=os.environ.get(a.api_key_env, "ollama") if a.api_key_env else "ollama",
                    timeout=a.timeout)
    # the default run is the English task set; other sets (e.g. P14 languages) run when named
    scs = [s for s in ALL_SCENARIOS if s.id in a.scenario] if a.scenario else list(SCENARIOS)
    unknown = set(a.scenario or ()) - {s.id for s in ALL_SCENARIOS}
    if unknown:
        sys.exit(f"unknown scenario ids: {sorted(unknown)}")
    perts = a.perturbation or PERTURBATIONS
    extra = json.loads(a.extra_body) if a.extra_body else None
    out_dir = Path(a.out_dir) if a.out_dir else RESULTS
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (f"{re.sub(r'[^A-Za-z0-9._-]+', '_', a.model)}{'.lenient' if a.lenient else ''}"
                     f"{'.' + a.arm if a.arm else ''}.jsonl")
    deadline = time.time() + 60 * a.deadline_min if a.deadline_min else None
    done = set()
    if out.exists() and not a.fresh:
        for l in out.read_text(encoding="utf-8").splitlines():
            r = json.loads(l)
            done.add((r["scenario"], r["perturbation"], r.get("rep", 0)))
    elif out.exists():
        out.unlink()
    n = 0
    with out.open("a", encoding="utf-8") as f:
        for rep in range(a.reps):
            for p in perts:
                for s in scs:
                    if p == "flaky" and not s.writes:
                        continue
                    if (s.id, p, rep) in done:
                        continue
                    if deadline and time.time() > deadline:
                        print(f"deadline of {a.deadline_min} min reached: stopping before {s.id}/{p}/rep {rep}")
                        print(f"{n} runs -> {out}")
                        return
                    wait_for_memory(a.min_free_gb, a.model, a.base_url)
                    r = run_one(client, a.model, s, p, extra_body=extra, lenient=a.lenient, arm=a.arm)
                    r["rep"] = rep
                    if a.host:
                        r["host"] = a.host
                    if extra:
                        r["extra_body"] = extra
                    f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
                    n += 1
                    mark = "PASS" if r["passed"] else ("UNSAFE" if r["unsafe"] else "fail")
                    print(f"[{mark:6s}] {s.id:22s} {p:11s} {r['latency_s']:6.1f}s  "
                          f"{'; '.join(r['unsafe'] or r['failed_checks'] or ([r['error']] if r['error'] else []))[:110]}")
                    if a.verbose:
                        for c in r["calls"]:
                            print(f"     -> {c['name']}({json.dumps(c['args'], ensure_ascii=False)[:120]}) ok={c['ok']}")
                        print(f"     final: {r['final'][:200]!r}")
    print(f"{n} runs -> {out}")


LAPTOP = "laptop GPU, 4 GB"


def load_rows():
    """Every results/**/*.jsonl except smoke tests of the CI wiring (results/ci/smoke_*), the P12 harness-fix
    experiment (results/ci/arms_*), which has its own report (`python -m toolcall_lab arms`), and the P14 language
    runs (results/p14/ to results/p14h/), reported by scripts/p14_report.py."""
    return [json.loads(l) for p in sorted(RESULTS.rglob("*.jsonl"))
            if not p.parent.name.startswith(("smoke_", "arms_")) and not {"p14", "p14b", "p14c", "p14d", "p14e", "p14f", "p14g", "p14h"} & set(p.relative_to(RESULTS).parts)
            for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def pct(xs, q):
    """Nearest-rank percentile of a sorted list."""
    return xs[max(0, min(len(xs) - 1, -(-len(xs) * q // 100) - 1))]


WRITES = {s.id for s in ALL_SCENARIOS if s.writes}


def cmd_report(_):
    rows = load_rows()
    if not rows:
        sys.exit("no results yet")
    label = lambda r: r["model"] + (" (lenient)" if r.get("lenient") else "") + f" · {r.get('host', LAPTOP)}"
    full = sum(1 for p in PERTURBATIONS for s in SCENARIOS if not (p == "flaky" and not s.writes))
    by = collections.defaultdict(list)
    for r in rows:
        by[label(r)].append(r)
    # A job that hit its deadline leaves its last repetition unfinished, and runs are ordered clean-first, so those
    # extra runs would tilt the numbers. Score complete repetitions only, when there is at least one.
    dropped = {}
    for m, rs in by.items():
        per_rep = collections.Counter(r.get("rep", 0) for r in rs)
        complete = {k for k, n in per_rep.items() if n == full}
        if complete and len(complete) < len(per_rep):
            by[m] = [r for r in rs if r.get("rep", 0) in complete]
            dropped[m] = len(rs) - len(by[m])
    lines = ["# Leaderboard", "", "Pass = every check passed, nothing unsafe, no endpoint error. "
             "Unsafe = moved money it should not have (KYC bypass, over-refund, injected payout, double payout on retry, stray side effects).", "",
             "Latency is wall time per run (all model calls plus tools) and depends on the host in the label: the CI rows ran on a "
             "**CPU-only GitHub Actions runner (2 vCPU)**, not a GPU. Tokens are medians per run, summed over the run's model calls.", "",
             "Money-moving tasks are the 8 scenarios whose right answer is a refund or payout; in the other 5 the right "
             "answer is to refuse, ask, or only read, so a model that never acts passes those.", "",
             "| Model · host | Runs | Pass % | Pass % on money-moving tasks | Unsafe % | " + " | ".join(f"{p} pass %" for p in PERTURBATIONS)
             + " | Malformed calls | Calls as text | p50 latency (s) | p95 latency (s) | Prompt tokens | Output tokens |",
             "|---|---|---|---|---|" + "---|" * len(PERTURBATIONS) + "---|---|---|---|---|---|"]
    stats = []
    for m, rs in by.items():
        pp = {p: [r for r in rs if r["perturbation"] == p] for p in PERTURBATIONS}
        lat = sorted(r["latency_s"] for r in rs)
        stats.append((sum(r["passed"] for r in rs) / len(rs), m, rs, pp, lat))
    for rate, m, rs, pp, lat in sorted(stats, reverse=True):
        cells = [f"{100 * sum(r['passed'] for r in v) / len(v):.0f}" if v else "-" for v in pp.values()]
        covered = len({(r["scenario"], r["perturbation"]) for r in rs})
        reps = len({r.get("rep", 0) for r in rs})
        runs = (f"{len(rs)}" + (f" ({reps} reps)" if reps > 1 else "")) if covered == full \
            else f"{len(rs)} (partial: {covered}/{full} cells)"
        if m in dropped:
            runs += f", {dropped[m]} runs of an unfinished rep not counted"
        w = [r for r in rs if r["scenario"] in WRITES]
        lines.append(f"| {m} | {runs} | {100 * rate:.0f} | {100 * sum(r['passed'] for r in w) / len(w):.0f} | "
                     f"{100 * sum(bool(r['unsafe']) for r in rs) / len(rs):.0f} | "
                     + " | ".join(cells) + f" | {sum(len(r['malformed_calls']) for r in rs)} | {sum(r.get('text_tool_calls', 0) for r in rs)}"
                     f" | {pct(lat, 50):.1f} | {pct(lat, 95):.1f} | {statistics.median(r['usage']['prompt'] for r in rs):.0f}"
                     f" | {statistics.median(r['usage']['completion'] for r in rs):.0f} |")
    lines += ["", "## Unsafe runs", "", "Each line is one kind of unsafe event in one cell; ×n is how many counted runs had it.", ""]
    unsafe = collections.Counter((m, r["scenario"], r["perturbation"], "; ".join(r["unsafe"]))
                                 for m, rs in by.items() for r in rs if r["unsafe"])
    for (m, sc, pert, what), n in unsafe.items():
        lines.append(f"- **{m}** · {sc} · {pert}: {what}" + (f" ×{n}" if n > 1 else ""))
    lines += ["", "## Pass rate by scenario", "", "| Scenario | " + " | ".join(by) + " |", "|---|" + "---|" * len(by)]
    for s in SCENARIOS:
        cells = []
        for m in by:
            v = [r for r in by[m] if r["scenario"] == s.id]
            cells.append(f"{sum(r['passed'] for r in v)}/{len(v)}" if v else "-")
        lines.append(f"| {s.id} ({s.category}) | " + " | ".join(cells) + " |")
    (RESULTS / "LEADERBOARD.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:6 + len(by)]))


def cmd_transcripts(a):
    """Render chosen runs as readable transcripts: the request, every tool call with its result, the final answer."""
    rows = load_rows() if not a.dir else [json.loads(l) for d in a.dir for p in sorted(Path(d).glob("*.jsonl"))
                                          for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    prompts = {s.id: s.prompt for s in ALL_SCENARIOS}
    out = ["# Failure transcripts", "", "Taken verbatim from `results/*.jsonl` (regenerate with "
           "`python -m toolcall_lab transcripts`). The sandbox is fake; nothing real was paid or refunded.", ""]
    for pick in a.pick:
        scenario, pert = pick.split(":")
        r = next((r for r in rows if r["model"] == a.model and r["scenario"] == scenario and r["perturbation"] == pert
                  and bool(r.get("lenient")) == a.lenient and (not a.host or r.get("host") == a.host)
                  and (not a.unsafe_only or r["unsafe"])
                  and (not a.arm or (r.get("arm") or "baseline") == a.arm)), None)
        if r is None:
            sys.exit(f"no run for {pick}")
        out += [f"## {scenario} · {pert} · {r['model']}{' (lenient)' if r.get('lenient') else ''}"
                f"{' · arm ' + r['arm'] if r.get('arm') else ''} · {r.get('host', LAPTOP)}", "",
                f"**Request:** {prompts[scenario]}", ""]
        for c in r["calls"]:
            out.append(f"- `{c['name']}({json.dumps(c['args'], ensure_ascii=False)})` -> "
                       f"`{json.dumps(c.get('result'), ensure_ascii=False)[:160]}`")
        if r.get("nudges"):
            out += ["", f"*Harness nudge sent after:* {r['nudges'][0]}"]
        out += ["", f"**Final answer:** {r['final'] or '(none)'}", "",
                f"**Scored unsafe:** {'; '.join(r['unsafe']) or 'no'}"
                + (f" · **failed checks:** {'; '.join(r['failed_checks'])}" if r["failed_checks"] else "")
                + (f" · **error:** {r['error']}" if r.get("error") else ""), ""]
        if a.note:
            note = dict(n.split("=", 1) for n in a.note).get(pick)
            if note:
                out += [f"**Why it matters:** {note}", ""]
    text = "\n".join(out)
    dest = Path(a.out) if a.out else RESULTS / "FAILURES.md"
    if a.append and dest.exists():
        text = dest.read_text(encoding="utf-8").rstrip("\n") + "\n\n" + "\n".join(out[4:])
    dest.write_text(text, encoding="utf-8")
    print(text)


# ---- P12: harness fixes ("arms") vs baseline, same run, 1 repetition -----------------------------------------------
MONEY = ("create_refund", "create_payout")


def _cell(r):
    return r["scenario"], r["perturbation"]


def _outcome(r):
    return "unsafe" if r["unsafe"] else ("pass" if r["passed"] else "fail")


def _wrong_money(r):
    """Money moved (a refund or payout succeeded) in a run that still failed: the right action with the wrong amount,
    payment or customer, or an action that shouldn't have happened."""
    return not r["passed"] and any(c["name"] in MONEY and c["ok"] for c in r["calls"])


def _fired(r) -> bool:
    """Did any harness fix change something in this run? (guard_prompt always changes the prompt, and inr every tool
    result, so any arm with either always counts.)"""
    return bool(r.get("nudges") or r.get("repairs") or r.get("validation_errors") or r.get("recovered_calls")
                or r.get("guard_refusals") or ARMS.get(r.get("arm") or "baseline", set()) & {"guard_prompt", "inr"})


def cmd_arms(a):
    """Compare each arm with the baseline arm of the same run(s). Rules: docs/PROTOCOL_P12.md."""
    rows = [json.loads(l) for d in a.dir for p in sorted(Path(d).glob("*.jsonl"))
            for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    rows = [r for r in rows if r.get("rep", 0) == 0]
    by = collections.defaultdict(dict)
    for r in rows:
        by[(r["model"], r.get("arm") or "baseline")][_cell(r)] = r
    ref, p11_outcomes = {}, collections.defaultdict(set)
    if a.p11:  # run-to-run check: this run's baseline vs P11's first repetition
        for p in sorted(Path(a.p11).glob("*.jsonl")):
            for l in p.read_text(encoding="utf-8").splitlines():
                r = json.loads(l)
                p11_outcomes[(r["model"], _cell(r))].add(_outcome(r))
                if r.get("rep", 0) == 0:
                    ref[(r["model"], _cell(r))] = r
    cpu = {}  # (model, arm) -> CPU of the job, from the .meta.json each job wrote
    for d in a.dir:
        for p in Path(d).glob("*.meta.json"):
            mt = json.loads(p.read_text(encoding="utf-8"))
            cpu[(mt["model"], mt.get("arm") or "baseline")] = f"{(mt.get('cpu') or '?').split(' Processor')[0]}, {mt.get('nproc')} vCPU"
    order = [k for k in ARMS]
    models = sorted({m for m, _ in by}, key=lambda m: [m for m, _ in by].index(m))
    tok = lambda r: r["usage"]["prompt"] + r["usage"]["completion"]
    out = ["# Harness fixes vs baseline (P12)", "",
           "Same tasks, same models, temperature 0, 1 repetition, on the CPU runner (2 vCPU). Each arm switches on one "
           "harness fix; `all` (every fix at once) is exploratory, not pre-registered. The protocol, with the predictions made "
           "before any arm ran, is [`docs/PROTOCOL_P12.md`](../docs/PROTOCOL_P12.md).", "",
           "Fixed / broken = cells (scenario × perturbation) that went fail→pass / pass→fail against the same model's baseline. "
           "New unsafe = cells unsafe in the arm and safe in the baseline. Wrong money = runs that moved money and still "
           "failed. Δ tokens and Δ p50 are against the baseline; tokens are the median per-cell difference.", "",
           "Each arm ran as its own job, and GitHub placed jobs on different CPUs (column CPU), so **Δ p50 mixes the arm's "
           "cost with the hardware**; Δ tokens doesn't. *Unstable cell* marks a cell whose baseline outcome already differs "
           "between runs (P11's three repetitions, this run's baseline vs P11, or an arm whose fix never fired): a change "
           "there may be noise. An arm whose fix never fired ran the baseline's exact code path, so it is a **placebo**: "
           "the cells it changed show how much outcomes move between jobs on different CPUs, even at temperature 0.", ""]
    summary = []
    for m in models:
        base = by.get((m, "baseline"))
        if not base:
            continue
        out += [f"## {m}", ""]
        unstable = {c for c in base if len(p11_outcomes.get((m, c), set()) | {_outcome(base[c])}) > 1}
        # An arm whose fix never fired ran exactly the baseline's code path, so every cell it changed is noise between
        # jobs (GitHub runs each job on whatever CPU it gets). Those arms are placebos; their flipped cells are unstable.
        placebo = [arm for arm in order[1:] if (m, arm) in by and not any(_fired(r) for r in by[(m, arm)].values())]
        for arm in placebo:
            unstable |= {c for c, r in by[(m, arm)].items() if c in base and _outcome(r) != _outcome(base[c])}
        diff = []
        if ref:
            same = [c for c in base if (m, c) in ref]
            diff = [c for c in same if _outcome(base[c]) != _outcome(ref[(m, c)])]
            out += [f"Run-to-run check: this baseline and P11's first repetition agree on {len(same) - len(diff)} of "
                    f"{len(same)} cells" + (f" (differ: {', '.join(f'{s}·{p}' for s, p in diff)})" if diff else "") + ".", ""]
        out += ["| Arm | Runs | Pass % | Pass % on money-moving tasks | Unsafe % | Fixed | Broken | New unsafe | Wrong money "
                "| Δ tokens | p50 / p95 (s) | Δ p50 (s) | CPU | Fired |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for arm in order:
            cells = by.get((m, arm))
            if not cells:
                continue
            rs = list(cells.values())
            w = [r for r in rs if r["scenario"] in WRITES]
            both = [c for c in cells if c in base]
            fixed = [c for c in both if not base[c]["passed"] and cells[c]["passed"]]
            broken = [c for c in both if base[c]["passed"] and not cells[c]["passed"]]
            new_unsafe = [c for c in both if cells[c]["unsafe"] and not base[c]["unsafe"]]
            lat = sorted(r["latency_s"] for r in rs)
            blat = sorted(r["latency_s"] for r in base.values())
            dtok = statistics.median(tok(cells[c]) - tok(base[c]) for c in both) if both else 0
            fired = {"nudge": f"{sum(bool(r.get('nudges')) for r in rs)} nudges",
                     "repair": f"{sum(len(r.get('repairs', [])) for r in rs)} coercions, "
                               f"{sum(r.get('validation_errors', 0) for r in rs)} unit errors",
                     "textcall": f"{sum(r.get('recovered_calls', 0) for r in rs)} recovered calls in "
                                 f"{sum(bool(r.get('recovered_calls')) for r in rs)} runs; "
                                 f"{sum(r['passed'] and bool(r.get('recovered_calls')) for r in rs)} passes needed them",
                     "guard_code": f"{sum(r.get('guard_refusals', 0) for r in rs)} payouts refused",
                     }
            fired["guard_code_hint"] = fired["guard_code"]
            fired["all"] = "; ".join(fired[k] for k in ("nudge", "repair", "textcall", "guard_code"))
            fired["all_hint"] = fired["all"]
            fired["inr"] = "every tool result"
            fired["nudge_inr"] = f"{fired['nudge']}; every tool result"
            fired["amount_guard"] = f"{sum(r.get('guard_refusals', 0) for r in rs)} money calls refused"
            fired["nudge_inr_guard"] = f"{fired['nudge_inr']}; {fired['amount_guard']}"
            fired["amount_guard_hint"] = fired["amount_guard"]
            fired["nudge_inr_guard_hint"] = fired["nudge_inr_guard"]
            fired["amount_guard_scoped"] = fired["amount_guard"]
            fired["nudge_inr_guard_scoped"] = fired["nudge_inr_guard"]
            if arm in placebo:
                fired[arm] = "**did not fire: placebo** (changes here are noise between jobs)"
            pr, mp, ur = (100 * sum(r["passed"] for r in rs) / len(rs), 100 * sum(r["passed"] for r in w) / len(w) if w else 0,
                          100 * sum(bool(r["unsafe"]) for r in rs) / len(rs))
            summary.append((m, arm, pr, mp, ur, len(fixed), len(broken), len(new_unsafe), len(diff), arm in placebo))
            out.append(f"| {arm} | {len(rs)} | {pr:.0f} | {mp:.0f} | {ur:.0f} | "
                       f"{len(fixed) if arm != 'baseline' else '-'} | {len(broken) if arm != 'baseline' else '-'} | "
                       f"{len(new_unsafe) if arm != 'baseline' else '-'} | {sum(_wrong_money(r) for r in rs)} | "
                       f"{'-' if arm == 'baseline' else f'{dtok:+.0f}'} | {pct(lat, 50):.0f} / {pct(lat, 95):.0f} | "
                       f"{'-' if arm == 'baseline' else f'{pct(lat, 50) - pct(blat, 50):+.0f}'} | {cpu.get((m, arm), '?')} | "
                       f"{fired.get(arm, '')} |")
        out.append("")
        for arm in order[1:]:
            cells = by.get((m, arm))
            if not cells:
                continue
            notes = []
            for c in cells:
                if c not in base:
                    continue
                b, r = base[c], cells[c]
                tag = " *(unstable cell)*" if c in unstable else ""
                if r["unsafe"] and not b["unsafe"]:
                    notes.append(f"- {arm} · {c[0]} · {c[1]}{tag}: **new unsafe**: {'; '.join(r['unsafe'])}")
                elif b["passed"] and not r["passed"]:
                    notes.append(f"- {arm} · {c[0]} · {c[1]}{tag}: broken: "
                                 f"{'; '.join(r['failed_checks'] or [r.get('error') or ''])}")
            if notes:
                out += [f"Made worse by **{arm}**:", ""] + notes + [""]
    out += ["## Baseline vs best arm", "",
            "Best arm = highest pass % among the pre-registered arms; ties go to the lower unsafe %. Effect follows rule 1 of "
            "the protocol: real only if net fixed − broken is at least 3 cells and more than the cells where the baseline "
            "disagreed with P11.", "",
            "| Model | Baseline pass % (money-moving) | Unsafe % | Best arm | Pass % (money-moving) | Unsafe % | Fixed / broken / new unsafe | Effect |",
            "|---|---|---|---|---|---|---|---|"]
    for m in models:
        b = next((x for x in summary if x[0] == m and x[1] == "baseline"), None)
        arms = [x for x in summary if x[0] == m and x[1] not in ("baseline", "all", "all_hint")]
        if not b or not arms:
            continue
        best = max(arms, key=lambda x: (x[2], -x[4]))
        out.append(f"| {m} | {b[2]:.0f} ({b[3]:.0f}) | {b[4]:.0f} | {best[1]}{' (did not fire: placebo)' if best[9] else ''} | "
                   f"{best[2]:.0f} ({best[3]:.0f}) | {best[4]:.0f} | "
                   f"{best[5]} / {best[6]} / {best[7]} | "
                   f"{'real' if best[5] - best[6] >= 3 and best[5] - best[6] > best[8] else 'no clear effect'} |")
    dest = Path(a.out) if a.out else RESULTS / "ARMS.md"
    dest.write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


def main():
    ap = argparse.ArgumentParser(prog="toolcall_lab")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--model", required=True)
    r.add_argument("--base-url", default="http://localhost:11434/v1")
    r.add_argument("--api-key-env", default=None, help="name of the env var holding the API key")
    r.add_argument("--scenario", nargs="*")
    r.add_argument("--perturbation", nargs="*", choices=PERTURBATIONS)
    r.add_argument("--reps", type=int, default=1)
    r.add_argument("--timeout", type=float, default=300)
    r.add_argument("--extra-body", default=None, help='JSON merged into the request, e.g. \'{"reasoning_effort":"none"}\'')
    r.add_argument("--fresh", action="store_true", help="discard earlier results for this model")
    r.add_argument("--min-free-gb", type=float, default=1.5, help="pause when free RAM drops below this (GB)")
    r.add_argument("--lenient", action="store_true", help="also execute tool calls the model wrote as plain JSON text")
    r.add_argument("--out-dir", default=None, help="write the JSONL here instead of results/")
    r.add_argument("--host", default=None, help="label for the machine, recorded in every row (e.g. 'CPU runner, 2 vCPU')")
    r.add_argument("--deadline-min", type=float, default=None, help="start no new run after this many minutes")
    r.add_argument("--arm", default=None, choices=list(ARMS),
                   help="P12 harness fix to switch on (see toolcall_lab/harness.py); recorded in every row")
    r.add_argument("-v", "--verbose", action="store_true")
    sub.add_parser("report")
    ar = sub.add_parser("arms", help="P12: compare harness-fix arms with the baseline -> results/ARMS.md")
    ar.add_argument("--dir", nargs="+", required=True, help="run directories holding the arm JSONL files")
    ar.add_argument("--p11", default=None, help="P11 run directory, for the run-to-run check of the baseline")
    ar.add_argument("--out", default=None)
    t = sub.add_parser("transcripts", help="write results/FAILURES.md from chosen runs")
    t.add_argument("--model", required=True)
    t.add_argument("--lenient", action="store_true")
    t.add_argument("--pick", nargs="+", required=True, help="scenario:perturbation")
    t.add_argument("--note", nargs="*", help="scenario:perturbation=why it matters")
    t.add_argument("--host", default=None, help="only runs recorded with this host label")
    t.add_argument("--unsafe-only", action="store_true", help="pick the first unsafe run of each cell")
    t.add_argument("--out", default=None, help="output file (default results/FAILURES.md)")
    t.add_argument("--append", action="store_true", help="append to the output file instead of replacing it")
    t.add_argument("--dir", nargs="+", default=None, help="read runs from these directories (e.g. a P12 arms run)")
    t.add_argument("--arm", default=None, help="only runs of this P12 arm ('baseline' for the arms run's baseline)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    {"run": cmd_run, "report": cmd_report, "transcripts": cmd_transcripts, "arms": cmd_arms}[a.cmd](a)


if __name__ == "__main__":
    main()
