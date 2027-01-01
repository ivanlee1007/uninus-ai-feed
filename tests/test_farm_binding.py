"""多農場綁定（v0.11.0 選項 B：config subentries）單元測試。

涵蓋：get_farms／resolve_farm／farm_context_for／farm_allowlist_for（交集安全）、
chat_system_prompt（農場上下文注入）、_new_farm_id 格式、_farm_schema 鍵、
supported_subentry_types 註冊、storage 的 farm_id 標記與過濾。

subentry 流程 handler 的 create/update/abort 行為留待 .224 實機 E2E（需要完整
ConfigSubentryFlow 機制）。

Run:  python -m pytest tests/test_farm_binding.py -q
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import voluptuous as vol

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.uninus_ai_feed import const  # noqa: E402
from custom_components.uninus_ai_feed.config_flow import (  # noqa: E402
    _farm_schema,
    _new_farm_id,
    FarmSubentryFlowHandler,
    UninusAiFeedConfigFlow,
)
from custom_components.uninus_ai_feed.runtime import (  # noqa: E402
    CHAT_SYSTEM_PROMPT,
    chat_system_prompt,
    farm_allowlist_for,
    farm_context_for,
    get_farms,
    resolve_farm,
)
from custom_components.uninus_ai_feed.storage import FeedStore  # noqa: E402


class FakeSubentry:
    def __init__(self, subentry_id, title, data, subentry_type=const.SUBENTRY_TYPE_FARM):
        self.subentry_id = subentry_id
        self.title = title
        self.data = data
        self.subentry_type = subentry_type


class FakeEntry:
    def __init__(self, subentries):
        self.subentries = subentries


class FakeConfigEntries:
    def __init__(self, entries):
        self._entries = entries

    def async_entries(self, domain):
        return self._entries


class FakeHass:
    def __init__(self, entries):
        self.config_entries = FakeConfigEntries(entries)


def _farm(sid, name, context="", allowlist="", fid=None):
    return FakeSubentry(sid, name, {
        const.CONF_FARM_ID: fid or ("farm-" + sid),
        const.CONF_FARM_CONTEXT: context,
        const.CONF_FARM_ALLOWLIST: allowlist,
    })


GLOBAL_ALLOWLIST = ["switch.turn_on", "switch.turn_off", "fan.set_percentage"]


class TestGetFarms(unittest.TestCase):
    def test_empty_no_subentries(self):
        hass = FakeHass([FakeEntry({})])
        self.assertEqual(get_farms(hass), [])

    def test_no_entries(self):
        hass = FakeHass([])
        self.assertEqual(get_farms(hass), [])

    def test_reads_farm_subentries(self):
        subs = {"s1": _farm("s1", "A農場", context="ctx-A")}
        hass = FakeHass([FakeEntry(subs)])
        farms = get_farms(hass)
        self.assertEqual(len(farms), 1)
        self.assertEqual(farms[0]["name"], "A農場")
        self.assertEqual(farms[0]["context"], "ctx-A")
        self.assertEqual(farms[0]["farm_id"], "farm-s1")

    def test_skips_non_farm_types(self):
        subs = {
            "s1": _farm("s1", "農場一"),
            "s2": FakeSubentry("s2", "other", {}, subentry_type="crop"),
        }
        hass = FakeHass([FakeEntry(subs)])
        farms = get_farms(hass)
        self.assertEqual(len(farms), 1)
        self.assertEqual(farms[0]["name"], "農場一")

    def test_farm_id_falls_back_to_subentry_id(self):
        sub = FakeSubentry("sid-x", "缺ID農場", {const.CONF_FARM_CONTEXT: ""})
        # 無 CONF_FARM_ID → 用 subentry_id
        hass = FakeHass([FakeEntry({"sid-x": sub})])
        farms = get_farms(hass)
        self.assertEqual(farms[0]["farm_id"], "sid-x")


class TestResolveFarm(unittest.TestCase):
    def setUp(self):
        self.hass = FakeHass([FakeEntry({
            "s1": _farm("s1", "North Greenhouse", fid="farm-aaa"),
            "s2": _farm("s2", "South Farm", fid="farm-bbb"),
        })])

    def test_by_farm_id(self):
        f = resolve_farm(self.hass, "farm-aaa")
        self.assertIsNotNone(f)
        self.assertEqual(f["name"], "North Greenhouse")

    def test_by_name_exact(self):
        f = resolve_farm(self.hass, "South Farm")
        self.assertEqual(f["farm_id"], "farm-bbb")

    def test_by_name_case_insensitive(self):
        f = resolve_farm(self.hass, "north greenhouse")
        self.assertEqual(f["farm_id"], "farm-aaa")

    def test_unknown_returns_none(self):
        self.assertIsNone(resolve_farm(self.hass, "nonexistent"))

    def test_empty_ref_returns_none(self):
        self.assertIsNone(resolve_farm(self.hass, ""))
        self.assertIsNone(resolve_farm(self.hass, None))
        self.assertIsNone(resolve_farm(self.hass, "   "))


class TestFarmContext(unittest.TestCase):
    def setUp(self):
        self.hass = FakeHass([FakeEntry({
            "s1": _farm("s1", "F", context="番茄溫室、濕度高", fid="farm-x"),
        })])

    def test_returns_context(self):
        self.assertEqual(farm_context_for(self.hass, "farm-x"), "番茄溫室、濕度高")

    def test_no_farm_id_returns_empty(self):
        self.assertEqual(farm_context_for(self.hass, None), "")
        self.assertEqual(farm_context_for(self.hass, ""), "")

    def test_unknown_farm_returns_empty(self):
        self.assertEqual(farm_context_for(self.hass, "farm-nope"), "")


class TestFarmAllowlist(unittest.TestCase):
    def setUp(self):
        self.hass = FakeHass([FakeEntry({
            "s1": _farm("s1", "Restricted", allowlist="switch.turn_on,fan.set_percentage",
                        fid="farm-r"),
            "s2": _farm("s2", "Open", allowlist="", fid="farm-o"),
            "s3": _farm("s3", "Expand", allowlist="light.turn_on,switch.turn_off",
                        fid="farm-e"),
        })])

    def test_no_farm_uses_global(self):
        self.assertEqual(farm_allowlist_for(self.hass, None, GLOBAL_ALLOWLIST),
                         GLOBAL_ALLOWLIST)

    def test_farm_empty_allowlist_uses_global(self):
        self.assertEqual(farm_allowlist_for(self.hass, "farm-o", GLOBAL_ALLOWLIST),
                         GLOBAL_ALLOWLIST)

    def test_intersection(self):
        # farm-r 要 switch.turn_on＋fan.set_percentage（都在全域）→ 交集＝兩者
        result = farm_allowlist_for(self.hass, "farm-r", GLOBAL_ALLOWLIST)
        self.assertEqual(sorted(result), sorted(["switch.turn_on", "fan.set_percentage"]))

    def test_farm_cannot_expand_global(self):
        # farm-e 要 light.turn_on（不在全域）＋switch.turn_off（在）→ 只剩 switch.turn_off
        result = farm_allowlist_for(self.hass, "farm-e", GLOBAL_ALLOWLIST)
        self.assertEqual(result, ["switch.turn_off"])

    def test_unknown_farm_uses_global(self):
        self.assertEqual(farm_allowlist_for(self.hass, "farm-nope", GLOBAL_ALLOWLIST),
                         GLOBAL_ALLOWLIST)


class TestChatSystemPrompt(unittest.TestCase):
    def test_base_without_farm(self):
        hass = FakeHass([FakeEntry({})])
        self.assertEqual(chat_system_prompt(hass, None), CHAT_SYSTEM_PROMPT)

    def test_injects_farm_context(self):
        hass = FakeHass([FakeEntry({
            "s1": _farm("s1", "F", context="作物：番茄", fid="farm-x"),
        })])
        prompt = chat_system_prompt(hass, "farm-x")
        self.assertTrue(prompt.startswith(CHAT_SYSTEM_PROMPT))
        self.assertIn("【農場內容】", prompt)
        self.assertIn("作物：番茄", prompt)


class TestFarmIdAndSchema(unittest.TestCase):
    def test_farm_id_format(self):
        fid = _new_farm_id()
        self.assertTrue(fid.startswith("farm-"))
        self.assertEqual(len(fid), len("farm-") + 10)
        # 每次不同（stable 但唯一）
        self.assertNotEqual(fid, _new_farm_id())

    def test_schema_keys(self):
        schema = _farm_schema()
        keys = []
        for marker in schema.schema:
            k = marker.schema if isinstance(marker, vol.Marker) else marker
            keys.append(k)
        self.assertIn("name", keys)
        self.assertIn(const.CONF_FARM_CONTEXT, keys)
        self.assertIn(const.CONF_FARM_ALLOWLIST, keys)

    def test_name_required(self):
        schema = _farm_schema()
        name_markers = [m for m in schema.schema
                        if (m.schema if isinstance(m, vol.Marker) else m) == "name"]
        self.assertTrue(any(isinstance(m, vol.Required) for m in name_markers))

    def test_supported_subentry_types(self):
        types = UninusAiFeedConfigFlow.async_get_supported_subentry_types(None)
        self.assertEqual(types, {const.SUBENTRY_TYPE_FARM: FarmSubentryFlowHandler})


class TestStorageFarmBinding(unittest.TestCase):
    """storage 的 farm_id 標記與過濾（跳過 __init__ 測過濾邏輯）。"""

    def _store(self):
        # 跳過 __init__（避免 hass_storage.Store 需要真 hass）；過濾邏輯只碰
        # items/chats＋class 常數，__new__＋手動塞屬性即可測。
        store = FeedStore.__new__(FeedStore)
        store.items = {}
        store.chats = {}
        return store

    def test_create_chat_with_farm_id(self):
        store = self._store()
        chat = store.create_chat("對話", farm_id="farm-x")
        self.assertEqual(chat["farm_id"], "farm-x")

    def test_create_chat_default_farm_id_none(self):
        store = self._store()
        chat = store.create_chat("對話")
        self.assertIsNone(chat["farm_id"])

    def test_list_chats_filter(self):
        store = self._store()
        store.create_chat("A", farm_id="farm-a")
        store.create_chat("B", farm_id="farm-b")
        store.create_chat("C")  # no farm
        self.assertEqual([c["title"] for c in store.list_chats(farm_id="farm-a")], ["A"])
        self.assertEqual(len(store.list_chats()), 3)
        self.assertEqual(len(store.list_chats(farm_id="farm-a")), 1)

    def test_list_items_filter_strict(self):
        store = self._store()
        # 直接塞項目（不走 upsert，聚焦過濾邏輯）
        store.items["i1"] = {"id": "i1", "type": "message", "status": "active",
                             "severity": "info", "severity_rank": 9, "farm_id": "farm-a",
                             "updated_at": "2027-01-01T00:00:00+00:00", "title": "A"}
        store.items["i2"] = {"id": "i2", "type": "message", "status": "active",
                             "severity": "info", "severity_rank": 9, "farm_id": "farm-b",
                             "updated_at": "2027-01-01T00:00:00+00:00", "title": "B"}
        store.items["i3"] = {"id": "i3", "type": "message", "status": "active",
                             "severity": "info", "severity_rank": 9,
                             "updated_at": "2027-01-01T00:00:00+00:00", "title": "no farm"}
        self.assertEqual([i["title"] for i in store.list_items(farm_id="farm-a")], ["A"])
        self.assertEqual(len(store.list_items()), 3)  # 全部視圖含未綁定


if __name__ == "__main__":
    unittest.main()