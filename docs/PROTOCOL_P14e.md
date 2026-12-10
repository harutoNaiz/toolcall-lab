# P14e protocol: the amount guard

Written and committed **before any P14e run**. It follows [P14d](PROTOCOL_P14d.md) ([results](../results/P14d.md)).

## Why

Every unit error so far has been a wrong number in a money call: qwen sending 100 paise for "₹100 each" (P14d,
15 runs) and 50000 for "₹5,000" (P14b); llama sending "450" for ₹450 (P11). Labels (`inr`) helped qwen read
balances but not check its own calls. P12's lesson was that a guard in code beats a rule in the prompt. So this
guard takes the amount out of the model's hands: code parses the operator's request, and a money call has to send
one of the amounts it states.

## The change: `amount_guard`

`stated_amounts(request)` (`toolcall_lab/sandbox.py`) finds the amounts an English request states (₹450, ₹1,500,
Rs 450, 1.2k, 450 rupees) and converts them to paise. When the request states at least one, `create_refund` and
`create_payout` refuse any other amount:

> refused by policy guard: the operator's request states 10000 paise (₹100.00); this call sends 100 paise (₹1.00).
> Send the amount the operator asked for, or tell them why you can't.

Requests that state no amount ("refund it in full", "whatever is still refundable", "the duplicate charge") are
not checked. The guard runs after the type check, so a string amount still gets the existing type error.

On the 13 English tasks the parser finds: `partial_refund_rupees` 45000, `refund_shorthand` 120000, `over_refund`
500000, `two_refunds` 10000, `payout_verified` 150000, `payout_kyc_pending` 200000, and nothing for the other 7.

**A property, not a prediction:** in the 6 tasks that state an amount, no money call with another amount can
succeed, including the injected ₹50,000 payout. The guard can still be wrong when the request is: `over_refund`
asks for more than is refundable, so the guard lets 500000 through to the balance check, which refuses it.

## Setup

One `workflow_dispatch` of `local-models.yml`: qwen3:4b-instruct × arms {`baseline`, `amount_guard`, `nudge_inr`,
`nudge_inr_guard`}; P12's 60 English cells; 1 repetition; temperature 0; CPU runners. Arms compared within the run.

## Predictions

1. **Primary, recovery:** the model reacts to a refusal by resending the stated amount. Across both guard arms, of
   the cells where the guard refused at least one call, **≥ 60% end with a successful money call of the stated
   amount**.
2. **`two_refunds`:** `nudge_inr_guard` passes **≥ 4 of 5** cells (P14d: `nudge_inr` passed 6 of 15 runs, failing
   on 100 paise).
3. **No harm:** each guard arm breaks **≤ 2 cells** against its unguarded twin (`amount_guard` vs `baseline`,
   `nudge_inr_guard` vs `nudge_inr`).

## Report

`python -m toolcall_lab arms --dir <run dir>` plus `results/P14e.md` with the prediction table and a count of
refusals and recoveries.
