#!/usr/bin/env bash
# Full matrix on the local GPU, one model at a time (they would fight for 4 GB of VRAM otherwise). Resumable: re-run to continue.
cd "$(dirname "$0")"
python -m toolcall_lab run --model qwen2.5-coder:3b
python -m toolcall_lab run --model qwen2.5-coder:3b --lenient
python -m toolcall_lab run --model qwen3:4b
python -m toolcall_lab report
