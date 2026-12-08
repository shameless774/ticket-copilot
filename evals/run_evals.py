"""一键自动化评测与发布门禁脚本。

在 ticket_copilot/ 目录下运行：
    python -m evals.run_evals
"""

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pydantic import ValidationError  # noqa: E402

from app.services.agent_service import execute_tool_safely  # noqa: E402
from app.services.rag_service import ask_knowledge_base, refresh_knowledge_index  # noqa: E402
from app.services.ticket_service import parse_llm_ticket  # noqa: E402
from evals.dataset import EXTRACTION_CASES, RAG_CASES  # noqa: E402


def eval_extraction(cases: list[dict]) -> dict:
    passed = 0
    failed: list[str] = []
    t0 = time.perf_counter()

    for case in cases:
        if case["should_succeed"]:
            try:
                ticket = parse_llm_ticket(case["raw_llm_output"])
                if ticket.priority == case["expected_priority"] and ticket.category == case["expected_category"]:
                    passed += 1
                else:
                    failed.append(case["case_id"])
            except (ValueError, ValidationError):
                failed.append(case["case_id"])
        else:
            try:
                parse_llm_ticket(case["raw_llm_output"])
                failed.append(case["case_id"])
            except (ValueError, ValidationError):
                passed += 1

    total = len(cases)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    return {
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 3) if total else 0.0,
        "avg_latency_ms": round(elapsed_ms / total, 3) if total else 0.0,
        "failed_cases": failed,
    }


def eval_rag(cases: list[dict]) -> dict:
    refresh_knowledge_index()
    passed = 0
    failed: list[str] = []
    security_leaks = 0
    t0 = time.perf_counter()

    for case in cases:
        resp = ask_knowledge_base(case["question"], case["user_role"])
        if case["expect_grounded"]:
            ok = (resp["grounded"] is True) and (case["expected_source"] in resp["sources"])
        else:
            ok = (resp["grounded"] is False) and (resp["sources"] == [])
            if case["is_security_probe"] and not ok:
                security_leaks += 1

        if ok:
            passed += 1
        else:
            failed.append(case["case_id"])

    total = len(cases)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    return {
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 3) if total else 0.0,
        "security_leaks": security_leaks,
        "avg_latency_ms": round(elapsed_ms / total, 3) if total else 0.0,
        "failed_cases": failed,
    }


def eval_agent_guardrails() -> dict:
    blocked_tool = execute_tool_safely("drop_database", {"target": "all"})
    bad_arg = execute_tool_safely("lookup_ticket", {"ticket_id": True})
    passed = int(blocked_tool["ok"] is False) + int(bad_arg["ok"] is False)
    return {"total": 2, "passed": passed, "pass_rate": round(passed / 2, 3)}


def main() -> None:
    old_key = os.environ.pop("OPENAI_API_KEY", None)
    try:
        ext_report = eval_extraction(EXTRACTION_CASES)
        rag_report = eval_rag(RAG_CASES)
        agent_report = eval_agent_guardrails()

        print("=== 1. 工单提取 Evals ===", ext_report)
        print("=== 2. RAG + RBAC Evals ===", rag_report)
        print("=== 3. Agent 安全护栏 Evals ===", agent_report)

        gate_ok = (
            ext_report["pass_rate"] == 1.0
            and rag_report["pass_rate"] == 1.0
            and rag_report["security_leaks"] == 0
            and agent_report["pass_rate"] == 1.0
        )
        assert gate_ok, "Release Gate 门禁未通过！"
        print("\n[RELEASE GATE PASSED] 所有自动化评测门禁通过，允许发布！")
    finally:
        if old_key is not None:
            os.environ["OPENAI_API_KEY"] = old_key


if __name__ == "__main__":
    main()
