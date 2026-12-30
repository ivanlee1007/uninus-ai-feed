"""Summary sensor: state = active count; attributes carry the feed picture."""
from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import EVENT_ITEM
from .runtime import get_store

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([UninusAiFeedSensor(hass, entry)])


class UninusAiFeedSensor(SensorEntity):
    _attr_name = "AI 診斷 feed"
    _attr_icon = "mdi:robot-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self._hass = hass
        self._entry_id = entry.entry_id
        self._unsub = None

    @property
    def unique_id(self) -> str:
        return f"{self._entry_id}-feed"

    @property
    def native_value(self):
        return get_store(self._hass).counts()["active"]

    @property
    def extra_state_attributes(self) -> dict:
        store = get_store(self._hass)
        c = store.counts()
        latest = [
            store.summarize(i)
            for i in store.list_items(limit=5)
            if i.get("status") in ("active", "snoozed")
        ]
        return {
            "active": c["active"],
            "snoozed": c["snoozed"],
            "acknowledged": c["acknowledged"],
            "by_severity": c["by_severity"],
            "by_category": c["by_category"],
            "last_posted_at": c["last_posted_at"],
            "requests_queued": c["requests_queued"],
            "latest": latest,
        }

    async def async_added_to_hass(self) -> None:
        @callback
        def _refresh(_event=None) -> None:
            self.async_write_ha_state()

        self._unsub = self._hass.bus.async_listen(EVENT_ITEM, _refresh)

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub:
            self._unsub()