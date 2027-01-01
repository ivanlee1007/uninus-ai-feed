"""Card resource auto-registration + removal (Lovelace storage mode).

Marketplace/HACS installs do not register the Lovelace resource, and the old
one-shot registration raced Lovelace's own setup (our entry can be set up
first on a cold start, so the resource never converged and nothing errored).
These tests cover the ported shipped pattern (uninus_device_monitor_center
v0.8.12 / nutrient-tank / water-control): bounded-retry convergence, own-host
ownership, storage-mode gating, versioned dedupe, uninstall removal, and the
warm-reinstall entry repair.

Fake-hass based (no live core needed): the resource helpers only touch
hass.data / hass.config / the lovelace collection.

Run:  python -m pytest tests/ -q     (or: python tests/test_card_resource.py)
"""
from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from homeassistant.components.lovelace.const import (  # noqa: E402
    LOVELACE_DATA,
    MODE_STORAGE,
    MODE_YAML,
)
from homeassistant.core import CoreState  # noqa: E402

from custom_components.uninus_ai_feed import (  # noqa: E402
    _RESOURCE_REMOVED,
    _async_converge_card_resource,
    _async_schedule_resource_registration,
    _ours,
    _storage_resources,
    async_remove_entry,
)
from custom_components.uninus_ai_feed.const import (  # noqa: E402
    CARD_RESOURCE_PATH,
    CHAT_CARD_RESOURCE_PATH,
    DOMAIN,
    VERSION,
)

DESIRED = f"{CARD_RESOURCE_PATH}?v={VERSION}"
CHAT_DESIRED = f"{CHAT_CARD_RESOURCE_PATH}?v={VERSION}"
FOREIGN = f"https://cdn.example.com{CARD_RESOURCE_PATH}"
INTERNAL = "http://192.168.1.223:8123"


class FakeCollection:
    """Stand-in for Lovelace's ResourceStorageCollection (storage mode)."""

    def __init__(
        self,
        items=None,
        *,
        items_error=False,
        create_error=False,
        update_error=False,
        delete_error=False,
        info_error=False,
    ):
        self._items = []
        self._counter = 0
        for row in items or []:
            self._counter += 1
            item = dict(row)
            item.setdefault("id", f"r{self._counter}")
            item.setdefault("type", "module")
            self._items.append(item)
        self.created: list[dict] = []
        self.updated: list[dict] = []
        self.deleted: list[str] = []
        self._items_error = items_error
        self._create_error = create_error
        self._update_error = update_error
        self._delete_error = delete_error
        self._info_error = info_error

    async def async_get_info(self):
        if self._info_error:
            raise RuntimeError("boom")
        return {"resources": len(self._items)}

    def async_items(self):
        if self._items_error:
            raise RuntimeError("boom")
        return [dict(it) for it in self._items]

    async def async_create_item(self, data):
        if self._create_error:
            raise RuntimeError("boom")
        self._counter += 1
        item = {
            "id": f"r{self._counter}",
            "type": data.get("res_type", "module"),
            "url": data.get("url", ""),
        }
        self._items.append(item)
        self.created.append(dict(item))
        return dict(item)

    async def async_update_item(self, item_id, updates):
        if self._update_error:
            raise RuntimeError("boom")
        for it in self._items:
            if it["id"] == item_id:
                if "res_type" in updates:
                    it["type"] = updates["res_type"]
                if "url" in updates:
                    it["url"] = updates["url"]
                self.updated.append(dict(it))
                return dict(it)
        raise KeyError(item_id)

    async def async_delete_item(self, item_id):
        if self._delete_error:
            raise RuntimeError("boom")
        self._items = [it for it in self._items if it["id"] != item_id]
        self.deleted.append(item_id)


def urls(collection) -> list[str]:
    return sorted(it["url"] for it in collection._items)


def make_hass(collection=None, *, mode=MODE_STORAGE, resource_mode_attr=True,
              config=None, entries=None):
    data = {}
    if collection is not None:
        attrs = {"resources": collection}
        attrs["resource_mode" if resource_mode_attr else "mode"] = mode
        data[LOVELACE_DATA] = SimpleNamespace(**attrs)
    tasks: list = []
    hass = SimpleNamespace(
        data=data,
        config=config or SimpleNamespace(
            server_host=None, internal_url=None, external_url=None),
        state=CoreState.running,
        config_entries=SimpleNamespace(async_entries=lambda d: list(entries or [])),
    )

    def _create_task(coro):
        tasks.append(coro)
        return None

    hass.async_create_task = _create_task
    return hass, tasks


def run(coro):
    return asyncio.run(coro)


class CardResourceOwnershipTests(unittest.TestCase):
    # -- _ours ownership ----------------------------------------------------

    def test_ours_relative_and_versioned(self):
        hass, _ = make_hass()
        self.assertTrue(_ours(hass, CARD_RESOURCE_PATH))
        self.assertTrue(_ours(hass, DESIRED))

    def test_ours_chat_panel_path(self):
        hass, _ = make_hass()
        self.assertTrue(_ours(hass, CHAT_CARD_RESOURCE_PATH))
        self.assertTrue(_ours(hass, CHAT_DESIRED))

    def test_ours_rejects_other_path(self):
        hass, _ = make_hass()
        self.assertFalse(_ours(hass, "/other/card.js"))
        self.assertFalse(_ours(hass, f"/{DOMAIN}/other.js"))

    def test_ours_absolute_on_own_addresses(self):
        hass, _ = make_hass(config=SimpleNamespace(
            internal_url=INTERNAL,
            external_url="https://farm.example.duckdns.org:8123",
            server_host="192.168.1.5:8123",
        ))
        self.assertTrue(_ours(hass, f"{INTERNAL}{CARD_RESOURCE_PATH}"))
        self.assertTrue(
            _ours(hass, f"https://farm.example.duckdns.org:8123{CARD_RESOURCE_PATH}"))
        self.assertTrue(_ours(hass, f"http://192.168.1.5:8123{CARD_RESOURCE_PATH}"))

    def test_ours_foreign_host_is_not_ours(self):
        hass, _ = make_hass(config=SimpleNamespace(
            internal_url=INTERNAL, external_url=None, server_host=None))
        self.assertFalse(_ours(hass, FOREIGN))
        # with no own address configured at all, an absolute URL is foreign too
        hass.config.internal_url = None
        self.assertFalse(_ours(hass, FOREIGN))


class StorageModeGateTests(unittest.TestCase):
    def test_storage_resources_storage_mode(self):
        col = FakeCollection()
        hass, _ = make_hass(col, mode=MODE_STORAGE)
        self.assertIs(_storage_resources(hass), col)

    def test_storage_resources_mode_attribute_fallback(self):
        col = FakeCollection()
        hass, _ = make_hass(col, mode=MODE_STORAGE, resource_mode_attr=False)
        self.assertIs(_storage_resources(hass), col)

    def test_storage_resources_yaml_mode_is_none(self):
        hass, _ = make_hass(FakeCollection(), mode=MODE_YAML)
        self.assertIsNone(_storage_resources(hass))

    def test_storage_resources_absent_is_none(self):
        hass, _ = make_hass(None)
        self.assertIsNone(_storage_resources(hass))


class ConvergenceTests(unittest.TestCase):
    def test_converge_creates_missing(self):
        col = FakeCollection()
        hass, _ = make_hass(col)
        run(_async_converge_card_resource(hass))
        self.assertEqual([DESIRED], urls(col))
        self.assertEqual([DESIRED], [c["url"] for c in col.created])

    def test_converge_chat_panel_path(self):
        col = FakeCollection()
        hass, _ = make_hass(col)
        run(_async_converge_card_resource(hass, CHAT_CARD_RESOURCE_PATH))
        self.assertEqual([CHAT_DESIRED], urls(col))

    def test_converge_one_path_leaves_other_alone(self):
        col = FakeCollection(items=[{"url": DESIRED}])
        hass, _ = make_hass(col)
        run(_async_converge_card_resource(hass, CHAT_CARD_RESOURCE_PATH))
        self.assertEqual(sorted([DESIRED, CHAT_DESIRED]), urls(col))

    def test_converge_upgrades_unversioned_in_place(self):
        col = FakeCollection(items=[{"url": CARD_RESOURCE_PATH}])
        hass, _ = make_hass(col)
        run(_async_converge_card_resource(hass))
        self.assertEqual([DESIRED], urls(col))
        self.assertEqual([], col.created)  # adopted, not duplicated
        self.assertEqual(1, len(col.updated))

    def test_converge_upgrades_stale_version(self):
        col = FakeCollection(items=[{"url": f"{CARD_RESOURCE_PATH}?v=0.0.1"}])
        hass, _ = make_hass(col)
        run(_async_converge_card_resource(hass))
        self.assertEqual([DESIRED], urls(col))
        self.assertEqual(1, len(col.updated))

    def test_converge_dedupes_duplicates_to_one(self):
        col = FakeCollection(items=[
            {"url": CARD_RESOURCE_PATH},
            {"url": f"{CARD_RESOURCE_PATH}?v=0.1.0"},
            {"url": DESIRED},
        ])
        hass, _ = make_hass(col)
        run(_async_converge_card_resource(hass))
        self.assertEqual([DESIRED], urls(col))
        self.assertTrue(col.deleted)

    def test_converge_never_touches_foreign(self):
        col = FakeCollection(items=[
            {"url": FOREIGN},
            {"url": f"{CARD_RESOURCE_PATH}?v=0.1.2"},
        ])
        foreign_id = next(
            it["id"] for it in col._items if it["url"] == FOREIGN
        )
        hass, _ = make_hass(col)
        run(_async_converge_card_resource(hass))
        self.assertIn(FOREIGN, urls(col))
        self.assertEqual(
            1, len([u for u in urls(col) if u.startswith(CARD_RESOURCE_PATH)])
        )
        self.assertNotIn(foreign_id, col.deleted)

    def test_converge_yaml_mode_writes_nothing(self):
        col = FakeCollection()
        hass, _ = make_hass(col, mode=MODE_YAML)
        run(_async_converge_card_resource(hass))
        self.assertEqual([], col.created)
        self.assertEqual([], col.updated)

    def test_converge_errors_are_best_effort(self):
        col = FakeCollection(create_error=True, update_error=True, delete_error=True)
        hass, _ = make_hass(col)
        # must not raise — registration failure logs the manual remedy only
        run(_async_converge_card_resource(hass))
        col2 = FakeCollection(items_error=True)
        hass2, _ = make_hass(col2)
        run(_async_converge_card_resource(hass2))


class ScheduleTests(unittest.TestCase):
    def test_schedule_respects_removed_flag(self):
        col = FakeCollection()
        hass, tasks = make_hass(col)
        hass.data[_RESOURCE_REMOVED] = True
        _async_schedule_resource_registration(hass)
        self.assertEqual(1, len(tasks))
        run(tasks[0])
        self.assertEqual([], col.created)

    def test_schedule_converges_when_ready(self):
        col = FakeCollection()
        hass, tasks = make_hass(col)
        _async_schedule_resource_registration(hass)
        run(tasks[0])
        self.assertEqual(sorted([DESIRED, CHAT_DESIRED]), urls(col))


class RemoveEntryTests(unittest.TestCase):
    def test_remove_entry_deletes_and_flags(self):
        col = FakeCollection(items=[
            {"url": DESIRED},
            {"url": FOREIGN},
        ])
        hass, _ = make_hass(col, entries=[SimpleNamespace(entry_id="e1")])
        entry = SimpleNamespace(entry_id="e1")
        run(async_remove_entry(hass, entry))
        self.assertTrue(hass.data.get(_RESOURCE_REMOVED))
        self.assertEqual([FOREIGN], urls(col))

    def test_remove_entry_deletes_both_our_resources(self):
        col = FakeCollection(items=[
            {"url": DESIRED},
            {"url": CHAT_DESIRED},
            {"url": FOREIGN},
        ])
        hass, _ = make_hass(col, entries=[SimpleNamespace(entry_id="e1")])
        run(async_remove_entry(hass, SimpleNamespace(entry_id="e1")))
        self.assertEqual([FOREIGN], urls(col))

    def test_remove_entry_keeps_resource_while_other_entries_exist(self):
        col = FakeCollection(items=[{"url": DESIRED}])
        other = SimpleNamespace(entry_id="e2")
        hass, _ = make_hass(col, entries=[SimpleNamespace(entry_id="e1"), other])
        run(async_remove_entry(hass, SimpleNamespace(entry_id="e1")))
        self.assertFalse(hass.data.get(_RESOURCE_REMOVED))
        self.assertEqual([DESIRED], urls(col))


if __name__ == "__main__":
    unittest.main(verbosity=2)