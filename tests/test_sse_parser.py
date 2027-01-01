"""SSE 解析單元測試（v0.9.0）：sse_is_done／sse_delta 純函數。

Run:  python -m pytest tests/test_sse_parser.py -q
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.uninus_ai_feed.runtime import (  # noqa: E402
    sse_delta,
    sse_is_done,
)


class TestSseIsDone(unittest.TestCase):
    def test_done_line(self):
        self.assertTrue(sse_is_done("data: [DONE]"))
        self.assertTrue(sse_is_done("  data: [DONE]  "))

    def test_non_done(self):
        self.assertFalse(sse_is_done("data: [don e]"))
        self.assertFalse(sse_is_done(""))
        self.assertFalse(sse_is_done('data: {"choices":[]}'))


class TestSseDelta(unittest.TestCase):
    def test_content_delta(self):
        line = 'data: {"choices":[{"delta":{"content":"你好"}}]}'
        self.assertEqual(sse_delta(line), "你好")

    def test_empty_content_is_legal(self):
        line = 'data: {"choices":[{"delta":{"content":""}}]}'
        self.assertEqual(sse_delta(line), "")

    def test_role_delta_no_content(self):
        line = 'data: {"choices":[{"delta":{"role":"assistant"}}]}'
        self.assertEqual(sse_delta(line), "")

    def test_message_shape_without_delta_is_empty(self):
        # 串流中出現 message 形狀（異常但無害）：無 delta → 空字串增量
        line = 'data: {"choices":[{"message":{"content":"x"}}]}'
        self.assertEqual(sse_delta(line), "")

    def test_done_returns_none(self):
        self.assertIsNone(sse_delta("data: [DONE]"))

    def test_empty_data_returns_none(self):
        self.assertIsNone(sse_delta("data:"))
        self.assertIsNone(sse_delta("data:   "))

    def test_comment_and_empty_lines(self):
        self.assertIsNone(sse_delta(": keep-alive"))
        self.assertIsNone(sse_delta(""))
        self.assertIsNone(sse_delta("   "))

    def test_non_data_line(self):
        self.assertIsNone(sse_delta("event: ping"))
        self.assertIsNone(sse_delta("id: 42"))
        self.assertIsNone(sse_delta("retry: 1000"))

    def test_bad_json(self):
        self.assertIsNone(sse_delta("data: {not json"))

    def test_empty_choices(self):
        self.assertIsNone(sse_delta('data: {"choices":[]}'))
        self.assertIsNone(sse_delta("data: {}"))


if __name__ == "__main__":
    unittest.main()