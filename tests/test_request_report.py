"""回報結案測試：_validate_report_target 與 set_request_status done 連結（fake store，無 live core）。

v0.3.0：post_message 帶 request_id 時把對應請求結案為 done 並連結結果訊息。
本檔覆蓋驗證函的各狀態分支與 storage 層 done 狀態寫入。

Run:  python -m pytest tests/ -q
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from homeassistant.exceptions import HomeAssistantError  # noqa: E402

from custom_components.uninus_ai_feed import _validate_report_target  # noqa: E402
from custom_components.uninus_ai_feed.storage import FeedStore  # noqa: E402


class FakeStore:
    """最小 store 介面：_validate_report_target 只需要 .get()。"""

    def __init__(self, items):
        self.items = items

    def get(self, item_id):
        return self.items.get(item_id)


def _req(status="queued", typ="request"):
    return {"id": "r1", "type": typ, "status": status, "title": "t", "history": []}


class TestValidateReportTarget(unittest.TestCase):
    def test_queued_ok(self):
        r = _req("queued")
        out = _validate_report_target(FakeStore({"r1": r}), "r1")
        self.assertIs(out, r)

    def test_processing_ok(self):
        r = _req("processing")
        out = _validate_report_target(FakeStore({"r1": r}), "r1")
        self.assertIs(out, r)

    def test_done_rejected(self):
        r = _req("done")
        with self.assertRaises(HomeAssistantError):
            _validate_report_target(FakeStore({"r1": r}), "r1")

    def test_failed_rejected(self):
        r = _req("failed")
        with self.assertRaises(HomeAssistantError):
            _validate_report_target(FakeStore({"r1": r}), "r1")

    def test_missing_rejected(self):
        with self.assertRaises(HomeAssistantError):
            _validate_report_target(FakeStore({}), "r1")

    def test_message_type_rejected(self):
        r = _req("active", typ="message")
        with self.assertRaises(HomeAssistantError):
            _validate_report_target(FakeStore({"r1": r}), "r1")


class TestSetRequestStatusDone(unittest.TestCase):
    def _store(self, items):
        # 繞過 __init__（不需要 hass）；只測純狀態方法
        s = object.__new__(FeedStore)
        s.items = items
        return s

    def test_done_sets_status_and_history(self):
        s = self._store({"r1": _req("processing")})
        out = s.set_request_status("r1", "done", "結果已回報：x")
        self.assertEqual(out["status"], "done")
        self.assertTrue(any("結果已回報" in h.get("text", "") for h in out["history"]))

    def test_result_link_field(self):
        s = self._store({"r1": _req("processing")})
        out = s.set_request_status("r1", "done", "d")
        out["result_item_id"] = "m1"
        self.assertEqual(s.items["r1"]["result_item_id"], "m1")

    def test_non_request_ignored(self):
        s = self._store({"m1": {"id": "m1", "type": "message", "status": "active"}})
        self.assertIsNone(s.set_request_status("m1", "done", "d"))


if __name__ == "__main__":
    unittest.main()