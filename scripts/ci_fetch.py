"""Fetch one local-models workflow run into results/ci/run_<id>/ and log its Actions minutes.

  python scripts/ci_fetch.py <run_id> [--note "what the run was"]

Downloads every artifact (JSONL + .meta.json + ollama.log, gzipped), then appends a row to results/ci/RUNS.md with the
per-job minutes. GitHub bills each job rounded up to the whole minute, so that is what the log counts.
Needs the GitHub CLI (`gh`) logged in to an account that can read the repo.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import math
import shutil
import subprocess
from pathlib import Path

REPO = "harutoNaiz/toolcall-lab"
CI = Path(__file__).resolve().parents[1] / "results" / "ci"


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def ts(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_id")
    ap.add_argument("--note", default="")
    ap.add_argument("--prefix", default="run", help="destination folder prefix: run (leaderboard), smoke, or arms (P12)")
    a = ap.parse_args()

    run = json.loads(gh("run", "view", a.run_id, "-R", REPO, "--json", "conclusion,createdAt,headSha,jobs"))
    dest = CI / f"{a.prefix}_run_{a.run_id}" if a.prefix != "run" else CI / f"run_{a.run_id}"
    tmp = CI / f".tmp_{a.run_id}"
    shutil.rmtree(tmp, ignore_errors=True)
    dl = subprocess.run(["gh", "run", "download", a.run_id, "-R", REPO, "-D", str(tmp)],
                        capture_output=True, text=True, encoding="utf-8")
    if dl.returncode:
        print(f"no artifacts downloaded: {dl.stderr.strip()[:200]}")
    dest.mkdir(parents=True, exist_ok=True)
    for art in sorted(tmp.iterdir()) if tmp.exists() else []:
        model_files = list((art / "out").glob("*.meta.json")) if (art / "out").exists() else []
        stem = model_files[0].name.removesuffix(".meta.json") if model_files else art.name
        nproc = json.loads(model_files[0].read_text(encoding="utf-8")).get("nproc") if model_files else None
        for f in (art / "out").glob("*") if (art / "out").exists() else []:
            name = f.name if f.suffix in (".jsonl", ".json") else f"{stem}.{f.name}"
            if f.suffix == ".jsonl" and nproc:  # rows carry the workflow's host label; make it match the vCPUs recorded
                rows = [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
                for r in rows:
                    if r.get("host", "").startswith("CPU runner"):
                        r["host"] = f"CPU runner, {nproc} vCPU"
                (dest / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
                continue
            shutil.copy(f, dest / name)
        if (art / "ollama.log").exists():  # per-request timing lines: large, so keep them gzipped
            with open(art / "ollama.log", "rb") as src, gzip.GzipFile(dest / f"{stem}.ollama.log.gz", "wb", mtime=0) as gz:
                shutil.copyfileobj(src, gz)
    shutil.rmtree(tmp, ignore_errors=True)

    jobs, total = [], 0
    for j in run["jobs"]:
        if not j.get("startedAt") or not j.get("completedAt"):
            continue
        mins = math.ceil((ts(j["completedAt"]) - ts(j["startedAt"])).total_seconds() / 60)
        total += mins
        jobs.append(f"{j['name']}: {mins} min ({j['conclusion']})")

    log = CI / "RUNS.md"
    if not log.exists():
        log.write_text("# CI runs of the local-model matrix\n\n"
                       "Minutes are billed per job, rounded up. The repo is private, so they count against the "
                       "2,000 free minutes a month; the budget for this matrix (P11) is 600.\n\n"
                       "| Run | Date (UTC) | Commit | Result | Minutes | Jobs | Note |\n|---|---|---|---|---|---|---|\n",
                       encoding="utf-8")
    with log.open("a", encoding="utf-8") as f:
        f.write(f"| [{a.run_id}](https://github.com/{REPO}/actions/runs/{a.run_id}) | {run['createdAt'][:16]} | "
                f"{run['headSha'][:7]} | {run['conclusion']} | {total} | {'; '.join(jobs)} | {a.note} |\n")
    print(f"{dest}: {sorted(p.name for p in dest.iterdir())}\n{total} billable minutes")


if __name__ == "__main__":
    main()
