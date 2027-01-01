"""AI 對話面板後端測試：chat session 儲存＋hermes_chat 回應解析。

v0.4.0（方案 2 實作）：對話面板後端——FeedStore 的 chat session 儲存
（create/list/get/add_message/delete＋上限修剪）與 hermes_chat（送完整歷史、
解析 OpenAI 回應 choices[0].message.content）。WS 指令為薄封裝（驗證＋委派
＋send_result），其端到端行為於 .224 實機驗證。

Run:  python -m pytest tests/ -q
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.uninus_ai_feed.runtime import hermes_chat  # noqa: E402
from custom_components.uninus_ai_feed.storage import FeedStore  # noqa: E402


def _bare_store() -> FeedStore:
    # 繞過 __init__（不需要 hass/storage）；只測純狀態方法。
    s = object.__new__(FeedStore)
    s.hass = Mock()
    s._store = Mock()
    s.items = {}
    s.chats = {}
    s._loaded = True
    return s


class TestChatStorage(unittest.TestCase):
    def test_create_chat_fields(self):
        s = _bare_store()
        chat = s.create_chat("溫室對話", seeded_from="item-1")
        self.assertTrue(chat["id"].startswith("chat-"))
        self.assertEqual(chat["title"], "溫室對話")
        self.assertEqual(chat["seeded_from"], "item-1")
        self.assertEqual(chat["messages"], [])
        self.assertEqual(chat["preview"], "")
        self.assertIn(chat["id"], s.chats)

    def test_create_chat_default_title(self):
        s = _bare_store()
        chat = s.create_chat("")
        self.assertEqual(chat["title"], "新對話")

    def test_add_chat_message_user_preview(self):
        s = _bare_store()
        chat = s.create_chat("t")
        s.add_chat_message(chat["id"], "user", "3 區溫度為什麼這麼高？")
        self.assertEqual(len(chat["messages"]), 1)
        self.assertEqual(chat["messages"][0]["role"], "user")
        self.assertEqual(chat["preview"], "3 區溫度為什麼這麼高？")

    def test_add_chat_message_assistant_no_preview_change(self):
        s = _bare_store()
        chat = s.create_chat("t")
        s.add_chat_message(chat["id"], "user", "問題")
        s.add_chat_message(chat["id"], "assistant", "回答內容")
        self.assertEqual(len(chat["messages"]), 2)
        self.assertEqual(chat["preview"], "問題")  # preview 只跟 user 訊息

    def test_add_chat_message_unknown_chat(self):
        s = _bare_store()
        self.assertIsNone(s.add_chat_message("nope", "user", "x"))

    def test_add_chat_message_cap(self):
        s = _bare_store()
        s.CHAT_MAX_MESSAGES = 5
        chat = s.create_chat("t")
        for i in range(7):
            s.add_chat_message(chat["id"], "user", f"m{i}")
        self.assertEqual(len(chat["messages"]), 5)
        self.assertEqual(chat["messages"][-1]["content"], "m6")  # 保留最新

    def test_list_chats_sorted_desc(self):
        s = _bare_store()
        a = s.create_chat("a")
        b = s.create_chat("b")
        a["updated_at"] = "2027-01-01T00:00:00+08:00"
        b["updated_at"] = "2027-01-02T00:00:00+08:00"
        ordered = s.list_chats()
        self.assertEqual([c["title"] for c in ordered], ["b", "a"])

    def test_get_and_delete_chat(self):
        s = _bare_store()
        chat = s.create_chat("t")
        self.assertIs(s.get_chat(chat["id"]), chat)
        self.assertTrue(s.delete_chat(chat["id"]))
        self.assertIsNone(s.get_chat(chat["id"]))
        self.assertFalse(s.delete_chat(chat["id"]))

    def test_trim_chats_keeps_newest(self):
        s = _bare_store()
        s.CHAT_MAX_SESSIONS = 2
        a = s.create_chat("a")
        b = s.create_chat("b")
        c = s.create_chat("c")
        a["updated_at"] = "2027-01-01T00:00:00+08:00"
        b["updated_at"] = "2027-01-02T00:00:00+08:00"
        c["updated_at"] = "2027-01-03T00:00:00+08:00"
        s._trim_chats()
        self.assertNotIn(a["id"], s.chats)  # 最舊被丟
        self.assertIn(b["id"], s.chats)
        self.assertIn(c["id"], s.chats)


def _fake_session_cm(resp_obj):
    # 模擬 aiohttp 的 async context manager 鏈：ClientSession()→sess、
    # sess.post()→resp。
    post_cm = MagicMock()
    post_cm.__aenter__ = AsyncMock(return_value=resp_obj)
    post_cm.__aexit__ = AsyncMock(return_value=False)
    sess = MagicMock()
    sess.post = MagicMock(return_value=post_cm)
    sess_cm = MagicMock()
    sess_cm.__aenter__ = AsyncMock(return_value=sess)
    sess_cm.__aexit__ = AsyncMock(return_value=False)
    return sess_cm


class TestHermesChat(unittest.IsolatedAsyncioTestCase):
    async def test_no_base_url(self):
        with patch("custom_components.uninus_ai_feed.runtime.get_options",
                   return_value={}):
            ok, text = await hermes_chat(Mock(), "sid", [{"role": "user", "content": "hi"}])
        self.assertFalse(ok)
        self.assertIn("hermes_base_url", text)

    async def test_parses_content(self):
        resp = MagicMock()
        resp.status = 200
        resp.json = AsyncMock(return_value={
            "choices": [{"message": {"role": "assistant", "content": "3 區目前 38.5°C"}}],
        })
        opts = {"hermes_base_url": "http://x:8443"}
        with patch("custom_components.uninus_ai_feed.runtime.get_options",
                   return_value=opts), \
             patch("aiohttp.ClientSession", return_value=_fake_session_cm(resp)):
            ok, content = await hermes_chat(Mock(), "sid",
                                            [{"role": "user", "content": "hi"}])
        self.assertTrue(ok)
        self.assertEqual(content, "3 區目前 38.5°C")

    async def test_non_200(self):
        resp = MagicMock()
        resp.status = 500
        resp.text = AsyncMock(return_value="boom")
        opts = {"hermes_base_url": "http://x:8443"}
        with patch("custom_components.uninus_ai_feed.runtime.get_options",
                   return_value=opts), \
             patch("aiohttp.ClientSession", return_value=_fake_session_cm(resp)):
            ok, text = await hermes_chat(Mock(), "sid", [{"role": "user", "content": "hi"}])
        self.assertFalse(ok)
        self.assertIn("HTTP 500", text)

    async def test_missing_choices(self):
        resp = MagicMock()
        resp.status = 200
        resp.json = AsyncMock(return_value={"choices": []})
        opts = {"hermes_base_url": "http://x:8443"}
        with patch("custom_components.uninus_ai_feed.runtime.get_options",
                   return_value=opts), \
             patch("aiohttp.ClientSession", return_value=_fake_session_cm(resp)):
            ok, text = await hermes_chat(Mock(), "sid", [{"role": "user", "content": "hi"}])
        self.assertFalse(ok)
        self.assertIn("choices", text)


if __name__ == "__main__":
    unittest.main()