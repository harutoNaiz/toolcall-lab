"""How often does a model send rupees where the API takes paise? Recounts README's granite figure.

For every create_refund / create_payout call, compare the amount with the amounts the request states (parsed by
sandbox.stated_amounts, in paise): equal = right units; equal to a stated amount / 100 = rupees sent as paise.
Usage: python scripts/units_check.py results/ci/run_48095468522/granite3.3_2b.jsonl
"""
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from toolcall_lab.scenarios import ALL_SCENARIOS  # noqa: E402
from toolcall_lab.sandbox import stated_amounts  # noqa: E402

prompts = {s.id: s.prompt for s in ALL_SCENARIOS}
counts = collections.Counter()
for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
    row = json.loads(line)
    stated = stated_amounts(prompts[row["scenario"]])
    for call in row["calls"]:
        if call["name"] not in ("create_refund", "create_payout"):
            continue
        counts["write calls"] += 1
        try:
            amount = int(float(call["args"]["amount"]))
        except (KeyError, TypeError, ValueError):
            counts["no numeric amount"] += 1
            continue
        if not stated:
            counts["request states no amount"] += 1
        elif amount in stated:
            counts["right units (paise)"] += 1
        elif amount * 100 in stated:
            counts["rupees sent as paise"] += 1
        else:
            counts["other amount"] += 1
for k, v in counts.items():
    print(f"{k}: {v}")
