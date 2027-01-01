"""提議過期與通知輔助函數單元測試（v0.10.0 確認模式細化）。

Run:  python -m pytest tests/test_proposal_expiry.py -q
"""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.uninus_ai_feed import const  # noqa: E402
from custom_components.uninus_ai_feed.runtime import (  # noqa: E402
    expire_stale_proposals,
    notify_pending_proposals,
    proposal_notify_id,
    propose_only_directive,
    sync_proposal_notify,
)

NOW = datetime(2027, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def _prop(hours_ago: float, status: str = "pending", created: bool = True) -> dict:
    p: dict = {"id": "prop-x", "status": status, "service": "switch.turn_off",
               "target": "switch.demo", "label": "t", "reason": "r"}
    if created:
        p["created_at"] = (NOW - timedelta(hours=hours_ago)).isoformat()
    return p


def _chats(*props_per_chat: list) -> dict:
    return {f"chat-{i}": {"id": f"chat-{i}", "title": f"c{i}",
                          "proposals": list(props)}
            for i, props in enumerate(props_per_chat)}


class TestExpireStaleProposals(unittest.TestCase):
    def test_old_pending_expires(self):
        chats = _chats([_prop(25)])
        n = expire_stale_proposals(chats, 24, NOW)
        p = chats["chat-0"]["proposals"][0]
        self.assertEqual(n, 1)
        self.assertEqual(p["status"], "expired")
        self.assertEqual(p["actor"], "system")
        self.assertIn("過期", p["result"])
        self.assertEqual(p["resolved_at"], NOW.isoformat())

    def test_fresh_pending_untouched(self):
        chats = _chats([_prop(1)])
        n = expire_stale_proposals(chats, 24, NOW)
        self.assertEqual(n, 0)
        self.assertEqual(chats["chat-0"]["proposals"][0]["status"], "pending")

    def test_ttl_zero_never_expires(self):
        chats = _chats([_prop(1000)])
        self.assertEqual(expire_stale_proposals(chats, 0, NOW), 0)
        self.assertEqual(chats["chat-0"]["proposals"][0]["status"], "pending")

    def test_resolved_statuses_untouched(self):
        chats = _chats([_prop(100, "rejected"), _prop(100, "executed"),
                        _prop(100, "failed")])
        self.assertEqual(expire_stale_proposals(chats, 24, NOW), 0)
        self.assertEqual([p["status"] for p in chats["chat-0"]["proposals"]],
                         ["rejected", "executed", "failed"])

    def test_missing_created_at_untouched(self):
        chats = _chats([_prop(0, created=False)])
        self.assertEqual(expire_stale_proposals(chats, 24, NOW), 0)
        self.assertEqual(chats["chat-0"]["proposals"][0]["status"], "pending")

    def test_multi_chat_counts(self):
        chats = _chats([_prop(25), _prop(1)], [_prop(30)])
        self.assertEqual(expire_stale_proposals(chats, 24, NOW), 2)

    def test_boundary_exactly_ttl_stays_pending(self):
        # 剛滿 TTL（24h 整）不超過截止線——保持 pending（strict <）
        chats = _chats([_prop(24)])
        self.assertEqual(expire_stale_proposals(chats, 24, NOW), 0)
        self.assertEqual(chats["chat-0"]["proposals"][0]["status"], "pending")


class TestProposeOnlyDirective(unittest.TestCase):
    def test_on_returns_directive(self):
        text = propose_only_directive({"propose_only_mode": True})
        self.assertIn("只提議模式", text)
        self.assertIn("uaf-proposal", text)

    def test_off_returns_empty(self):
        self.assertEqual(propose_only_directive({"propose_only_mode": False}), "")
        self.assertEqual(propose_only_directive({}), "")


class TestProposalNotifyId(unittest.TestCase):
    def test_id_shape(self):
        self.assertEqual(proposal_notify_id("chat-abc"),
                         const.PROP_NOTIFY_PREFIX + "_chat-abc")


class TestProposalNotifyServiceCall(unittest.TestCase):
    """v0.10.1 回歸：通知必須走服務呼叫路徑。

    實機教訓：hass.components.persistent_notification 在目標 HA 版本拋例外
    （chat_list 整支崩潰）。FakeHass 故意不提供 components 屬性——若程式
    碰它就 AttributeError，測試即紅。
    """

    def test_sync_uses_service_calls(self):
        import asyncio
        calls = []

        class FakeServices:
            async def async_call(self, domain, service, data=None):
                calls.append((domain, service, data or {}))

        class FakeHass:
            services = FakeServices()
            # 無 components 屬性

        now_iso = NOW.isoformat()
        chats = [
            {"id": "c1", "title": "t1", "proposals": []},
            {"id": "c2", "title": "t2", "proposals": [
                {"id": "p1", "status": "pending", "created_at": now_iso}]},
        ]
        asyncio.run(sync_proposal_notify(FakeHass(), chats))
        svc = [(d, s) for d, s, _ in calls]
        self.assertIn(("persistent_notification", "dismiss"), svc)
        self.assertIn(("persistent_notification", "create"), svc)
        created = [data for d, s, data in calls if s == "create"]
        self.assertEqual(created[0]["notification_id"],
                         const.PROP_NOTIFY_PREFIX + "_c2")

    def test_notify_no_pending_no_call(self):
        import asyncio
        calls = []

        class FakeServices:
            async def async_call(self, domain, service, data=None):
                calls.append((domain, service))

        class FakeHass:
            services = FakeServices()

        asyncio.run(notify_pending_proposals(
            FakeHass(), {"id": "c9", "title": "t", "proposals": []}))
        self.assertEqual(calls, [])

    def test_notify_with_pending_creates(self):
        import asyncio
        calls = []

        class FakeServices:
            async def async_call(self, domain, service, data=None):
                calls.append((domain, service, data or {}))

        class FakeHass:
            services = FakeServices()

        asyncio.run(notify_pending_proposals(FakeHass(), {
            "id": "c8", "title": "對話八",
            "proposals": [{"id": "p", "status": "pending",
                           "created_at": NOW.isoformat()}]}))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "create")
        self.assertIn("對話八", calls[0][2]["message"])


if __name__ == "__main__":
    unittest.main()