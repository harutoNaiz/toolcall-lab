# CI runs of the local-model matrix

Minutes are billed per job, rounded up. The repo is private, so they count against the 2,000 free minutes a month; the budget for this matrix (P11) is 600.

| Run | Date (UTC) | Commit | Result | Minutes | Jobs | Note |
|---|---|---|---|---|---|---|
| [48092537924](https://github.com/harutoNaiz/toolcall-lab/actions/runs/48092537924) | 2026-12-08T15:21 | 7964dde | failure | 2 | model (qwen3:4b): 1 min (failure); model (phi4-mini): 1 min (failure) | smoke 1: failed at pip install (setuptools flat-layout discovery); fixed by declaring the package |
| [48093099352](https://github.com/harutoNaiz/toolcall-lab/actions/runs/48093099352) | 2026-12-08T15:24 | 9e9cf55 | success | 13 | model (phi4-mini): 3 min (success); model (qwen3:4b): 10 min (success) | smoke 2 (results in results/ci/smoke_run_48093099352, kept out of the leaderboard): qwen3:4b + phi4-mini, full_refund+duplicate_charge, clean, 4-min deadline. Found: qwen3:4b is now a thinking-only build (reasoning_effort none ignored, 470 s a run); phi4-mini writes tool calls as JSON text |
