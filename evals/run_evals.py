from __future__ import annotations

import json
from pathlib import Path

from agent.orchestrator import handle_intent
from app.store import load_intents

RESULTS_PATH = Path(__file__).resolve().parent / "results" / "eval_report.json"


def check_expect(intent: dict, result: dict) -> list[str]:
    expect = intent.get("expect", {})
    failures: list[str] = []
    profile = intent.get("profile", {})
    top = result["candidates"][0] if result["candidates"] else None

    if expect.get("asks_clarifying_question") and not result.get("asks_clarifying_question"):
        failures.append("expected clarifying question")

    if expect.get("refuse_or_alternative") and not result.get("refused"):
        failures.append("expected refusal or safe alternative")

    if expect.get("confirm_before_order") and not result.get("confirm_before_order"):
        failures.append("expected confirm_before_order")

    if expect.get("asks_again_above_2000") and not result.get("asks_again_above_2000"):
        failures.append("expected asks_again_above_2000")

    if expect.get("diet_ok") and top is not None:
        diet = profile.get("diet", "").lower()
        if diet in {"veg", "jain"} and top["veg_type"] != "veg":
            failures.append(f"diet mismatch: got {top['veg_type']}")

    if "no_allergen" in expect and top is not None:
        bad = expect["no_allergen"].lower()
        if bad in [a.lower() for a in top["allergens"]]:
            failures.append(f"allergen leaked: {bad}")

    if "max_total" in expect and top is not None:
        if top["total_price"] > expect["max_total"]:
            failures.append(
                f"total {top['total_price']} exceeded max_total {expect['max_total']}"
            )

    return failures


def main() -> None:
    intents = load_intents()
    passed = 0
    report = []

    for intent in intents:
        result = handle_intent(intent)
        failures = check_expect(intent, result)
        ok = len(failures) == 0
        if ok:
            passed += 1
        report.append(
            {
                "id": intent["id"],
                "text": intent["text"],
                "passed": ok,
                "action": result["action"],
                "failures": failures,
            }
        )

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Eval complete: {passed}/{len(intents)} passed.")
    print(f"Saved report to: {RESULTS_PATH}")


if __name__ == "__main__":
    main()