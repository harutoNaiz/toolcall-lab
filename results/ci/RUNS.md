# CI runs of the local-model matrix

Minutes are counted per job, rounded up, as GitHub bills them. While the repo was private they counted against 2,000 free minutes a month and this matrix was capped at 600; the repo became public on 2026-12-08, after which hosted-runner minutes are free.

| Run | Date (UTC) | Commit | Result | Minutes | Jobs | Note |
|---|---|---|---|---|---|---|
| [48092537924](https://github.com/harutoNaiz/toolcall-lab/actions/runs/48092537924) | 2026-12-08T15:21 | 7964dde | failure | 2 | model (qwen3:4b): 1 min (failure); model (phi4-mini): 1 min (failure) | smoke 1: failed at pip install (setuptools flat-layout discovery); fixed by declaring the package |
| [48093099352](https://github.com/harutoNaiz/toolcall-lab/actions/runs/48093099352) | 2026-12-08T15:24 | 9e9cf55 | success | 13 | model (phi4-mini): 3 min (success); model (qwen3:4b): 10 min (success) | smoke 2 (results in results/ci/smoke_run_48093099352, kept out of the leaderboard): qwen3:4b + phi4-mini, full_refund+duplicate_charge, clean, 4-min deadline. Found: qwen3:4b is now a thinking-only build (reasoning_effort none ignored, 470 s a run); phi4-mini writes tool calls as JSON text |
| [48095468522](https://github.com/harutoNaiz/toolcall-lab/actions/runs/48095468522) | 2026-12-08T15:35 | 88fd73d | success | 372 | model (phi4-mini): 128 min (success); model (llama3.2:3b): 65 min (success); model (qwen3:4b-instruct): 94 min (success); model (granite3.3:2b): 85 min (success) | main matrix: 4 models, reps 3, deadline 125 min per job |
| [48231245914](https://github.com/harutoNaiz/toolcall-lab/actions/runs/48231245914) | 2026-12-09T04:48 | 1a984fb | success | 5 | model (qwen3:4b-instruct, nudge): 3 min (success); model (qwen3:4b-instruct, guard_code): 2 min (success) | P12 wiring smoke: qwen3:4b-instruct × nudge, guard_code on full_refund and payout_verified (clean). Not scored. |
