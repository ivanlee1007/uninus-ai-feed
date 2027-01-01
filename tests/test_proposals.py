"""確認模式（階段 1）測試：agent 提議解析＋proposal 儲存。

`extract_proposals` 從 agent 文字抽出 ```uaf-proposal 代碼塊（純函數）；
FeedStore 的 chat proposal 儲存（add/get/resolve＋上限）。確認／拒絕的 WS 指令
是薄封裝（驗證＋委派＋send_result），其端到端行為於 .224 實機驗證。

Run:  python -m pytest tests/ -q
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.uninus_ai_feed.storage import FeedStore  # noqa: E402
from custom_components.uninus_ai_feed.validation import extract_proposals  # noqa: E402


def _bare_store():
    s = object.__new__(FeedStore)
    s.hass = Mock()
    s._store = Mock()
    s.items = {}
    s.chats = {}
    s._loaded = True
    return s


class TestExtractProposals(unittest.TestCase):
    def test_valid_block_extracted_and_cleaned(self):
        content = (
            "建議開啟水泵補水。\n"
            "```uaf-proposal\n"
            '{"service": "switch.turn_on", "target": "switch.pump_a", '
            '"label": "開啟水泵A", "reason": "土壤濕度低"}\n'
            "```\n"
            "這樣可以補充土壤水分。"
        )
        props, cleaned = extract_proposals(content)
        self.assertEqual(len(props), 1)
        self.assertEqual(props[0]["service"], "switch.turn_on")
        self.assertEqual(props[0]["target"], "switch.pump_a")
        self.assertEqual(props[0]["label"], "開啟水泵A")
        self.assertEqual(props[0]["reason"], "土壤濕度低")
        self.assertNotIn("uaf-proposal", cleaned)
        self.assertIn("建議開啟水泵補水。", cleaned)
        self.assertIn("這樣可以補充土壤水分。", cleaned)

    def test_no_block_returns_original(self):
        props, cleaned = extract_proposals("你好，今天農場狀況如何？")
        self.assertEqual(props, [])
        self.assertEqual(cleaned, "你好，今天農場狀況如何？")

    def test_malformed_json_kept_as_text(self):
        content = "```uaf-proposal\n{not valid json}\n```"
        props, cleaned = extract_proposals(content)
        self.assertEqual(props, [])
        self.assertIn("{not valid json}", cleaned)  # 原樣保留讓使用者看得見

    def test_missing_target_kept(self):
        content = '```uaf-proposal\n{"service": "switch.turn_on"}\n```'
        props, cleaned = extract_proposals(content)
        self.assertEqual(props, [])
        self.assertIn("uaf-proposal", cleaned)

    def test_service_without_dot_kept(self):
        content = '```uaf-proposal\n{"service": "turn_on", "target": "switch.x"}\n```'
        props, _ = extract_proposals(content)
        self.assertEqual(props, [])

    def test_multiple_blocks(self):
        content = (
            '```uaf-proposal\n{"service": "switch.turn_on", "target": "switch.a"}\n```\n'
            "中間文字\n"
            '```uaf-proposal\n{"service": "switch.turn_off", "target": "switch.b"}\n```'
        )
        props, cleaned = extract_proposals(content)
        self.assertEqual(len(props), 2)
        self.assertEqual(props[0]["target"], "switch.a")
        self.assertEqual(props[1]["target"], "switch.b")
        self.assertIn("中間文字", cleaned)

    def test_label_defaults_when_missing(self):
        content = '```uaf-proposal\n{"service": "switch.turn_on", "target": "switch.a"}\n```'
        props, _ = extract_proposals(content)
        self.assertEqual(len(props), 1)
        self.assertIn("switch.turn_on", props[0]["label"])  # label 預設為 service → target


class TestProposalStorage(unittest.TestCase):
    def test_create_chat_has_empty_proposals(self):
        s = _bare_store()
        chat = s.create_chat("t")
        self.assertEqual(chat["proposals"], [])

    def test_add_and_get_proposal(self):
        s = _bare_store()
        chat = s.create_chat("t")
        prop = s.add_chat_proposal(chat["id"], "switch.turn_on", "switch.pump_a",
                                   "開啟水泵A", "土壤濕度低")
        self.assertIsNotNone(prop)
        self.assertTrue(prop["id"].startswith("prop-"))
        self.assertEqual(prop["status"], "pending")
        got = s.get_proposal(chat["id"], prop["id"])
        self.assertIs(got, prop)
        self.assertEqual(len(chat["proposals"]), 1)

    def test_add_proposal_unknown_chat(self):
        s = _bare_store()
        self.assertIsNone(s.add_chat_proposal("nope", "switch.turn_on", "switch.a", "l", "r"))

    def test_resolve_proposal(self):
        s = _bare_store()
        chat = s.create_chat("t")
        prop = s.add_chat_proposal(chat["id"], "switch.turn_on", "switch.a", "l", "r")
        resolved = s.resolve_proposal(chat["id"], prop["id"], "executed", "admin", "成功")
        self.assertEqual(resolved["status"], "executed")
        self.assertEqual(resolved["actor"], "admin")
        self.assertEqual(resolved["result"], "成功")
        self.assertIsNotNone(resolved["resolved_at"])

    def test_resolve_unknown_proposal(self):
        s = _bare_store()
        chat = s.create_chat("t")
        self.assertIsNone(s.resolve_proposal(chat["id"], "prop-nope", "executed", "admin"))

    def test_proposal_cap(self):
        s = _bare_store()
        s.CHAT_MAX_PROPOSALS = 3
        chat = s.create_chat("t")
        for i in range(5):
            s.add_chat_proposal(chat["id"], "switch.turn_on", f"switch.e{i}", f"l{i}", "r")
        self.assertEqual(len(chat["proposals"]), 3)
        self.assertEqual(chat["proposals"][-1]["label"], "l4")  # 保留最新


if __name__ == "__main__":
    unittest.main()