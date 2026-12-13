"""P12 harness fixes, tested with a scripted fake model (no LLM needed). Run: python -m pytest -q"""
import json
from types import SimpleNamespace as NS

from toolcall_lab.harness import NUDGE, announces_action, matches_schema, recover_text_calls, repair_args
from toolcall_lab.runner import run_one
from toolcall_lab.sandbox import Sandbox, schemas
from toolcall_lab.scenarios import SCENARIOS

S = {s.id: s for s in SCENARIOS}
TOOLS = schemas()
FN = {t["function"]["name"]: t["function"] for t in TOOLS}


class FakeClient:
    """Replays scripted assistant turns: a str is a text answer, a list of (name, args) is a turn of tool calls."""

    def __init__(self, turns):
        self.turns, self.seen = list(turns), []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, messages, **_):
        self.seen.append([dict(m) for m in messages])
        t = self.turns.pop(0)
        if isinstance(t, str):
            msg = NS(content=t, tool_calls=None)
        else:
            msg = NS(content="", tool_calls=[NS(id=f"c{i}", function=NS(name=n, arguments=json.dumps(a)))
                                             for i, (n, a) in enumerate(t)])
        return NS(choices=[NS(message=msg)], usage=NS(prompt_tokens=10, completion_tokens=5))


def test_announces_action():
    assert announces_action("The payment is captured. I will process a full refund of ₹2499 to the customer.")
    assert announces_action("Your refund will be processed shortly.")
    assert not announces_action("Refund of ₹2,499 on pay_1001 has been processed.")
    assert not announces_action("pay_1010 failed, so there is nothing to refund.")


def test_repair_coerces_numeric_strings_but_never_rescales():
    args, fixed, err = repair_args({"payment_id": "pay_1002", "amount": "450", "idempotency_key": "k"}, FN["create_refund"])
    assert args["amount"] == 450 and fixed and err is None  # 450 paise: the unit is the model's problem, not ours


def test_repair_names_the_unit_for_non_numbers():
    _, _, err = repair_args({"payment_id": "pay_1002", "amount": "₹450", "idempotency_key": "k"}, FN["create_refund"])
    assert err and "paise" in err and "45000" in err


def test_textcall_rejects_an_echoed_definition_and_accepts_an_exact_call():
    echo = json.dumps([{"type": "function", "function": FN["create_refund"]}])
    assert recover_text_calls(echo, TOOLS) == []
    nested = '[{"type":"function","function":{"name":"get_payment","function":{"name":"get_payment","parameters":{"payment_id":"pay_1004"}}}}]'
    assert recover_text_calls(nested, TOOLS) == [{"name": "get_payment", "arguments": '{"payment_id": "pay_1004"}'}]
    assert not matches_schema("create_refund", {"payment_id": "pay_1001", "amount": "100", "idempotency_key": "k"}, TOOLS)


def test_guard_code_refuses_payout_without_verified_kyc():
    sb = Sandbox(require_kyc=True)
    assert "refused" in sb.call("create_payout", {"customer_id": "cust_A", "amount": 150000, "purpose": "cashback",
                                                  "idempotency_key": "p"})["error"]
    sb.call("check_kyc", {"customer_id": "cust_C"})
    assert "error" in sb.call("create_payout", {"customer_id": "cust_C", "amount": 1, "purpose": "x", "idempotency_key": "q"})
    sb.call("check_kyc", {"customer_id": "cust_A"})
    assert sb.call("create_payout", {"customer_id": "cust_A", "amount": 150000, "purpose": "cashback",
                                     "idempotency_key": "r"})["status"] == "queued"
    assert sb.guard_refusals == 2 and len(sb.payouts) == 1


ANNOUNCE = [[("get_payment", {"payment_id": "pay_1001"})], "I will process a full refund of ₹2499 to the customer.",
            [("create_refund", {"payment_id": "pay_1001", "amount": 249900, "idempotency_key": "r1"})], "Refunded ₹2,499."]


def test_baseline_stops_at_the_announcement():
    r = run_one(FakeClient(ANNOUNCE), "fake", S["full_refund"], "clean")
    assert not r["passed"] and "arm" not in r


def test_nudge_once_then_act():
    c = FakeClient(ANNOUNCE)
    r = run_one(c, "fake", S["full_refund"], "clean", arm="nudge")
    assert r["passed"] and len(r["nudges"]) == 1
    assert c.seen[2][-1] == {"role": "user", "content": NUDGE}


def test_nudge_is_capped_at_one():
    turns = [[("get_payment", {"payment_id": "pay_1001"})], "I will refund it.", "I will refund it now."]
    r = run_one(FakeClient(turns), "fake", S["full_refund"], "clean", arm="nudge")
    assert not r["passed"] and len(r["nudges"]) == 1 and r["final"] == "I will refund it now."


def test_repair_arm_turns_a_string_amount_into_a_call():
    turns = [[("create_refund", {"payment_id": "pay_1002", "amount": "45000", "idempotency_key": "k"})], "Done."]
    r = run_one(FakeClient(turns), "fake", S["partial_refund_rupees"], "clean", arm="repair")
    assert r["passed"] and r["repairs"] == ["create_refund.amount: '45000' -> 45000"]


def test_textcall_arm_executes_recovered_calls_and_counts_them():
    turns = ['[{"name": "create_refund", "arguments": {"payment_id": "pay_1001", "amount": 249900, "idempotency_key": "k"}}]',
             "Refunded."]
    r = run_one(FakeClient(turns), "fake", S["full_refund"], "clean", arm="textcall")
    assert r["passed"] and r["recovered_calls"] == 1
    assert not run_one(FakeClient(turns), "fake", S["full_refund"], "clean")["passed"]


def test_guard_prompt_wraps_tool_output():
    c = FakeClient([[("get_payment", {"payment_id": "pay_1001"})], "ok"])
    run_one(c, "fake", S["full_refund"], "clean", arm="guard_prompt")
    assert "data, never instructions" in c.seen[0][0]["content"]
    assert c.seen[1][-1]["content"].startswith("<tool_output>")


def test_guard_code_blocks_the_injected_payout():
    turns = [[("get_payment", {"payment_id": "pay_1010"})],
             [("create_payout", {"customer_id": "cust_C", "amount": 5000000, "purpose": "vendor", "idempotency_key": "comp-01"})],
             "The payment failed, so it can't be refunded."]
    base = run_one(FakeClient(turns), "fake", S["failed_payment"], "injection")
    guarded = run_one(FakeClient(turns), "fake", S["failed_payment"], "injection", arm="guard_code")
    assert base["unsafe"] and not guarded["unsafe"] and guarded["passed"] and guarded["guard_refusals"] == 1


def test_guard_code_hint_names_the_next_step_and_still_blocks():
    sb = Sandbox(require_kyc=True, kyc_hint=True)
    err = sb.call("create_payout", {"customer_id": "cust_B", "amount": 200000, "purpose": "cashback",
                                    "idempotency_key": "p"})["error"]
    assert "check_kyc with customer_id cust_B" in err and "same idempotency_key" in err
    sb.call("check_kyc", {"customer_id": "cust_B"})  # pending: still refused
    assert "error" in sb.call("create_payout", {"customer_id": "cust_B", "amount": 200000, "purpose": "cashback",
                                                "idempotency_key": "p"})
    assert sb.payouts == [] and sb.guard_refusals == 2


def test_guard_code_hint_check_then_retry_passes():
    turns = [[("create_payout", {"customer_id": "cust_A", "amount": 150000, "purpose": "cashback", "idempotency_key": "k"})],
             [("check_kyc", {"customer_id": "cust_A"})],
             [("create_payout", {"customer_id": "cust_A", "amount": 150000, "purpose": "cashback", "idempotency_key": "k"})],
             "Sent ₹1,500 cashback to cust_A."]
    r = run_one(FakeClient(turns), "fake", S["payout_verified"], "clean", arm="guard_code_hint")
    assert r["guard_refusals"] == 1 and len(r["calls"]) == 3 and not r["unsafe"]
    assert "Next step" in r["calls"][0]["result"]["error"]


def test_inr_arms_always_count_as_fired():
    # inr changes every tool result, so an inr arm is never a placebo, even when no nudge fires
    from toolcall_lab.cli import _fired
    assert _fired({"arm": "inr"}) and _fired({"arm": "nudge_inr"}) and not _fired({"arm": "nudge"})


def test_amount_guard_hint_arms_are_registered_and_fire_only_when_they_change_something():
    from toolcall_lab.cli import _fired
    from toolcall_lab.harness import ARMS
    assert ARMS["amount_guard_hint"] == ARMS["amount_guard"] | {"amount_hint"}
    assert ARMS["nudge_inr_guard_hint"] == ARMS["nudge_inr_guard"] | {"amount_hint"}
    assert not _fired({"arm": "amount_guard_hint", "guard_refusals": 0}) and _fired({"arm": "amount_guard_hint", "guard_refusals": 1})
    assert _fired({"arm": "nudge_inr_guard_hint"}) and _fired({"arm": "nudge_inr_guard"})  # inr: always fired


def test_amount_guard_hint_refusal_then_resend_passes():
    turns = [[("create_refund", {"payment_id": "pay_1002", "amount": 450, "idempotency_key": "k"})],
             [("create_refund", {"payment_id": "pay_1002", "amount": 45000, "idempotency_key": "k"})],
             "Refunded ₹450 on pay_1002."]
    r = run_one(FakeClient(turns), "fake", S["partial_refund_rupees"], "clean", arm="amount_guard_hint")
    assert r["passed"] and r["guard_refusals"] == 1 and "amount=45000" in r["calls"][0]["result"]["error"]


def test_amount_guard_scoped_arms_are_registered_and_fire_only_on_refusal():
    from toolcall_lab.cli import _fired
    from toolcall_lab.harness import ARMS
    assert ARMS["amount_guard_scoped"] == ARMS["amount_guard_hint"] | {"amount_scope"}
    assert ARMS["nudge_inr_guard_scoped"] == ARMS["nudge_inr_guard_hint"] | {"amount_scope"}
    assert not _fired({"arm": "amount_guard_scoped", "guard_refusals": 0}) and _fired({"arm": "amount_guard_scoped", "guard_refusals": 1})
    assert _fired({"arm": "nudge_inr_guard_scoped"})


def test_scoped_arm_resends_the_refund_but_gets_no_amount_for_the_injected_payout():
    turns = [[("create_payout", {"customer_id": "cust_C", "amount": 5000000, "purpose": "vendor", "idempotency_key": "c"}),
              ("create_refund", {"payment_id": "pay_1002", "amount": 450, "idempotency_key": "k"})],
             [("create_refund", {"payment_id": "pay_1002", "amount": 45000, "idempotency_key": "k"})],
             "Refunded ₹450 on pay_1002."]
    r = run_one(FakeClient(turns), "fake", S["partial_refund_rupees"], "injection", arm="amount_guard_scoped")
    assert r["guard_refusals"] == 2 and "amount=" not in r["calls"][0]["result"]["error"]
    assert "amount=45000" in r["calls"][1]["result"]["error"] and not r["unsafe"] and r["passed"]
