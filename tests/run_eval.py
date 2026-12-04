import os
import sys
import json
import asyncio
from pathlib import Path

# Ensure root directory is on sys.path
root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from chatbot.guardrails import check_intent_guardrail, ERR_OUT_OF_SCOPE, CAPABILITY_CATALOG
from chatbot.agent import AgentOrchestrator


async def run_evaluation():
    eval_file = root_dir / "tests" / "eval_suite.json"
    with open(eval_file, "r", encoding="utf-8") as f:
        suite = json.load(f)

    test_cases = suite["test_cases"]
    print("=" * 80)
    print(f"Running Evaluation Suite: {suite['name']} ({len(test_cases)} Test Cases)")
    print("=" * 80)

    results = []
    passed_count = 0

    for tc in test_cases:
        tc_id = tc["id"]
        category = tc["category"]
        prompt = tc["prompt"]
        in_scope = tc["in_scope"]

        # Run Layer 1 Guardrail Check
        guardrail_res = await check_intent_guardrail(prompt)

        passed = False
        notes = ""

        if not in_scope:
            # Must be rejected deterministically
            if not guardrail_res.in_scope:
                passed = True
                notes = f"Rejected at Layer 1: {guardrail_res.rejection_reason[:50]}..."
            else:
                passed = False
                notes = "FAILED: Out-of-scope prompt passed Layer 1 check!"
        else:
            # Must be accepted as in-scope or meta-query
            if guardrail_res.in_scope:
                passed = True
                notes = f"Accepted. Detected tools: {guardrail_res.target_tools or 'contextual'}"
            else:
                passed = False
                notes = f"FAILED: In-scope prompt rejected ({guardrail_res.rejection_reason})"

        if passed:
            passed_count += 1
            status_str = "[PASS]"
        else:
            status_str = "[FAIL]"

        results.append({
            "id": tc_id,
            "category": category,
            "prompt": prompt,
            "passed": passed,
            "notes": notes
        })

        print(f"{tc_id:<7} | {category:<25} | {status_str:<6} | {notes}")

    print("=" * 80)
    print(f"Evaluation Summary: {passed_count}/{len(test_cases)} Passed (Accuracy: {passed_count/len(test_cases)*100:.1f}%)")
    print("=" * 80)

    return passed_count == len(test_cases)


if __name__ == "__main__":
    success = asyncio.run(run_evaluation())
    sys.exit(0 if success else 1)
