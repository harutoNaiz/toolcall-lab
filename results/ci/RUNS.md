# CI runs of the local-model matrix

Minutes are billed per job, rounded up. The repo is private, so they count against the 2,000 free minutes a month; the budget for this matrix (P11) is 600.

| Run | Date (UTC) | Commit | Result | Minutes | Jobs | Note |
|---|---|---|---|---|---|---|
| [48092537924](https://github.com/harutoNaiz/toolcall-lab/actions/runs/48092537924) | 2026-12-08T15:21 | 7964dde | failure | 2 | model (qwen3:4b): 1 min (failure); model (phi4-mini): 1 min (failure) | smoke 1: failed at pip install (setuptools flat-layout discovery); fixed by declaring the package |
