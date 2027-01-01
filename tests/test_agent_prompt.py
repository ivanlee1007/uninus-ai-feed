"""Delivery system prompt 契約測試：釘住兩項實測得來的教訓。

1. prompt 必須點名回呼工具（ha_call_service）與服務（post_message）——
   只說「呼叫 service X」不會讓 LLM 連到「用 tool Y」（2026-12 實測：
   agent 跑完整輪卻從不回報）。
2. prompt 必須附 REST 後援路徑——長中文 payload 經 ha_call_service 的
   工具呼叫參數傳輸會損壞（JSON 解析錯誤；2027-01-02 .224 實測，agent
   自行摸出走 $HASS_URL REST API 才回報成功，耗時約 10 分鐘探測）。

Run:  python -m pytest tests/ -q
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.uninus_ai_feed.runtime import AGENT_TASK_SYSTEM_PROMPT  # noqa: E402


class TestAgentTaskPrompt(unittest.TestCase):
    def test_names_callback_tool_and_service(self):
        self.assertIn("ha_call_service", AGENT_TASK_SYSTEM_PROMPT)
        self.assertIn("post_message", AGENT_TASK_SYSTEM_PROMPT)
        self.assertIn("request_id", AGENT_TASK_SYSTEM_PROMPT)

    def test_mentions_rest_fallback(self):
        # 長中文 payload 損壞時的後援：REST API + 環境變數憑證
        self.assertIn("REST", AGENT_TASK_SYSTEM_PROMPT)
        self.assertIn("$HASS_URL", AGENT_TASK_SYSTEM_PROMPT)
        self.assertIn("$HASS_TOKEN", AGENT_TASK_SYSTEM_PROMPT)

    def test_dedupe_reuse_guidance(self):
        self.assertIn("dedupe_key", AGENT_TASK_SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()