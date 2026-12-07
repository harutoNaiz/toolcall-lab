#!/usr/bin/env bash
# Full matrix on the local GPU, one model at a time (they would fight for 4 GB of VRAM otherwise). Resumable: re-run to continue.
cd "$(dirname "$0")"
python -m toolcall_lab run --model qwen2.5-coder:3b --min-free-gb 1.5
python -m toolcall_lab run --model qwen2.5-coder:3b --lenient --min-free-gb 1.5
python -m toolcall_lab run --model qwen3:4b --min-free-gb 1.5
python -m toolcall_lab report
