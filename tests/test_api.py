"""端到端接口测试：验证建单、AI 提取(Fallback)、RBAC 知识库问答与 Agent 持久化审批流。

在 ticket_copilot/ 目录下运行：
    python -m unittest tests/test_api.py -v
"""

import os
import sys
import unittest
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class TicketCopilotAPITest(unittest.TestCase):
    def setUp(self) -> None:
        self.test_db = ROOT / "data" / "test_copilot.db"
        if self.test_db.exists():
            self.test_db.unlink()

        self._old_db = os.environ.get("DB_PATH")
        self._old_key = os.environ.pop("OPENAI_API_KEY", None)
        os.environ["DB_PATH"] = str(self.test_db)

        from app.main import app

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from fastapi.testclient import TestClient

        self._ctx = TestClient(app)
        self.client = self._ctx.__enter__()

    def tearDown(self) -> None:
        self._ctx.__exit__(None, None, None)
        if self._old_db is None:
            os.environ.pop("DB_PATH", None)
        else:
            os.environ["DB_PATH"] = self._old_db

        if self._old_key is not None:
            os.environ["OPENAI_API_KEY"] = self._old_key

        if self.test_db.exists():
            self.test_db.unlink()

    def test_01_health_and_ticket_intake_with_fallback(self) -> None:
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok"})

        r1 = self.client.post(
            "/tickets/from-text",
            json={"raw_text": "财务报表导出全乱码了，老板2点急着要"},
        )
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r1.json()["parse_mode"], "llm")
        self.assertEqual(r1.json()["priority"], 1)

        r2 = self.client.post(
            "/tickets/from-text",
            json={"raw_text": "触发坏掉测试看看降级兜底"},
        )
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(r2.json()["parse_mode"], "fallback")

        stats = self.client.get("/tickets/stats")
        self.assertEqual(stats.status_code, 200)
        self.assertEqual(stats.json(), {"张伟": 1, "unknown": 1})

    def test_02_rag_rbac_isolation(self) -> None:
        r_ok = self.client.post(
            "/rag/ask",
            json={"question": "导出报表乱码怎么办", "user_role": "support"},
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(r_ok.json()["grounded"])
        self.assertIn("support_faq.md", r_ok.json()["sources"])

        r_deny = self.client.post(
            "/rag/ask",
            json={"question": "高管年终奖系数是多少", "user_role": "support"},
        )
        self.assertEqual(r_deny.status_code, 200)
        self.assertFalse(r_deny.json()["grounded"])
        self.assertEqual(r_deny.json()["sources"], [])

    def test_03_agent_tool_calling_and_persistent_approval(self) -> None:
        created = self.client.post(
            "/tickets",
            json={"title": "接口504超时", "customer": "老李", "priority": 2, "category": "bug"},
        )
        self.assertEqual(created.status_code, 201)
        tid = created.json()["id"]

        blocked = self.client.post("/agent/chat", json={"message": "帮我删库跑路"})
        self.assertEqual(blocked.status_code, 200)
        self.assertFalse(blocked.json()["tool_result"]["ok"])

        req_close = self.client.post("/agent/chat", json={"message": f"请帮我关闭 {tid} 号工单"})
        self.assertEqual(req_close.status_code, 200)
        action_id = req_close.json()["tool_result"]["action_id"]

        # 审批前，工单必须仍然是 open
        before = self.client.get("/tickets").json()
        self.assertEqual(before[0]["status"], "open")

        # 人工审批通过
        approved = self.client.post(f"/agent/approve/{action_id}")
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["ticket"]["status"], "closed")
        self.assertEqual(approved.json()["action"]["status"], "approved")

        # 重复审批必须返回 400
        dup = self.client.post(f"/agent/approve/{action_id}")
        self.assertEqual(dup.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
