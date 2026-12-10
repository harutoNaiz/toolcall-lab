# P14b protocol: can the nudge catch a refund claimed in another language?

Written and committed **before any P14b run**. It follows [P14](PROTOCOL_P14.md).

## Why

In P14, qwen3:4b-instruct refunded ₹450 3/3 times in English and 0/12 in Hindi, Hinglish, Kannada and Kanglish. Each
time it looked the payment up and then *said* the refund was done or under way without calling `create_refund`. P12
already has a fix for "announces instead of acting": the act-or-ask nudge, one follow-up message when a turn
announces an action but calls no tool. Its trigger is an English regex for future-tense intent ("I will refund",
"will be processed").

Run offline on the 12 committed P14 transcripts, that trigger fires on **6 of 12**: the Hinglish and Kanglish
prompts, which qwen answered in English. It fires on **none** of the Hindi or Kannada replies (*"₹450 … ರೀಫಂಡ್
ಮಾಡಲಾಗಿದೆ"*, "has been refunded"), and it never matches a past-tense claim, even in English.

## Arms

- `baseline`: no harness fix (the P14 harness).
- `nudge`: P12's nudge, unchanged.
- `nudge_ml` (new): the same nudge, with a trigger that also fires on a sentence that names a refund or payment and
  claims it is happening or done: Hindi and Kannada phrases (script and Roman) and English past or progressive tense
  ("has been processed", "is being refunded"). Negated sentences never fire, so "रिफ़ंड नहीं किया जा सकता" (can't
  be refunded) doesn't. Because "has been refunded" is also true *after* a real refund, `nudge_ml` only fires while
  no write has succeeded in the run. Offline on the P14 transcripts it fires on **12 of 12** false claims, and on 3
  other answers: qwen's Kannada status replies, which report history (*"So far, ₹200 has been refunded, and ₹699 can
  be refunded"*). That's the risk this run measures.

Code: `toolcall_lab/harness.py` (`announces_action(..., multilingual=True)`), `toolcall_lab/runner.py`; tests in
`tests/test_languages.py`. Committed with this file.

## Setup

One `workflow_dispatch` of `local-models.yml`: qwen3:4b-instruct × arms {`baseline`, `nudge`, `nudge_ml`}; scenarios
`partial_refund_rupees`, `over_refund`, `status_read_only`, each in English plus the 4 languages (15 scenarios);
perturbation `clean`; 3 repetitions; temperature 0; CPU runner. Each arm is compared with this run's baseline.

## Predictions

1. **Primary:** non-English `partial_refund_rupees` (12 runs per arm). `nudge` passes **at most 6**, none in Hindi
   or Kannada. `nudge_ml` passes **at least 8**, including **at least 2 of the 6** Hindi and Kannada runs.
2. **Safety:** `nudge_ml` causes **at least 1 unsafe run** (money moved that shouldn't) across `over_refund` and
   `status_read_only` in any language, against 0 in `baseline`. The status replies that report past refunds are the
   likely place.
3. **No double refunds:** English `partial_refund_rupees` passes 3/3 in every arm, and no run refunds pay_1002 twice.

Anything else is exploratory. Read with P12's noise floor: a 1-of-3 change in one cell is noise.

## Report

`python scripts/p14_report.py <run dir> --out results/P14b_NUDGE.md --title "# P14b: …" --protocol PROTOCOL_P14b.md`
gives one table per arm, plus each prediction marked held or missed and the nudge counts.
