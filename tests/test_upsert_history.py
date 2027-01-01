"""dedupe 就地更新留史測試：upsert_message 在標題／嚴重性改變時寫歷史。

背景（2027-01-02 .224 實測）：agent 的 probe 沿用既有項目的 dedupe_key，
把模擬訊息就地覆蓋成 probe 後清除——因為 upsert 不留歷史，事後完全無從
追溯原內容。本測試釘住：
- 標題或嚴重性改變 → 留一筆歷史（含原標題、原嚴重性、來源）
- 內容相同的例行重新張貼 → 不記歷史（避免洗掉有意義的歷史）

Run:  python -m pytest tests/ -q
"""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.uninus_ai_feed.storage import FeedStore  # noqa: E402

TZ = timezone(timedelta(hours=8))
T0 = datetime(2027, 1, 2, 2, 0, 0, tzinfo=TZ)
T1 = datetime(2027, 1, 2, 2, 9, 0, tzinfo=TZ)


def _store(items=None):
    s = object.__new__(FeedStore)
    s.items = items if items is not None else {}
    return s


def _msg(title="加壓泵 P-01 異常停機", severity="warning", body="泵停機",
         dk="sim_pump_p01", src="manual"):
    return {
        "title": title,
        "severity": severity,
        "category": "device",
        "body_md": body,
        "source": {"kind": "manual", "name": src},
        "entity_refs": [],
        "ttl_hours": None,
        "dedupe_key": dk,
        "actions": [],
    }


class TestUpsertHistory(unittest.TestCase):
    def test_title_change_logs_history(self):
        s = _store()
        item, created = s.upsert_message(_msg(), T0)
        self.assertTrue(created)
        self.assertEqual(item["history"], [])
        # 就地覆蓋成 probe（.title 改變）→ 留史
        item2, created2 = s.upsert_message(
            _msg(title="transport probe", severity="info", body="probe"), T1)
        self.assertFalse(created2)
        self.assertIs(item2, item)
        self.assertEqual(item2["update_count"], 2)
        self.assertEqual(len(item2["history"]), 1)
        h = item2["history"][0]
        self.assertIn("就地更新 #2", h["text"])
        self.assertIn("加壓泵 P-01 異常停機", h["text"])  # 原標題可追溯
        self.assertIn("warning", h["text"])              # 原嚴重性可追溯
        self.assertEqual(h["actor"], "manual")           # 來源可追溯

    def test_severity_only_change_logs_history(self):
        s = _store()
        item, _ = s.upsert_message(_msg(), T0)
        s.upsert_message(_msg(severity="critical"), T1)
        self.assertEqual(len(item["history"]), 1)
        self.assertIn("就地更新 #2", item["history"][0]["text"])

    def test_identical_repost_does_not_log(self):
        s = _store()
        item, _ = s.upsert_message(_msg(body="讀值更新", src="agent"), T0)
        # 標題／嚴重性相同、只換內文與來源 → 例行重貼，不記歷史
        s.upsert_message(_msg(body="讀值再更新", src="agent"), T1)
        self.assertEqual(item["update_count"], 2)
        self.assertEqual(item["history"], [])

    def test_history_capped(self):
        s = _store()
        item, _ = s.upsert_message(_msg(), T0)
        for i in range(25):
            s.upsert_message(_msg(title=f"改標題 {i}"), T1 + timedelta(minutes=i))
        # _log 本身 cap 20 筆；每次標題改變都記 → 最多 20 筆歷史
        self.assertLessEqual(len(item["history"]), 20)
        self.assertEqual(item["update_count"], 26)


if __name__ == "__main__":
    unittest.main()