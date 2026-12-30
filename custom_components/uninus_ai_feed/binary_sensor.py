"""Binary sensors: automation hooks (decision Q1 — automations can watch/call)."""
from __future__ import annotations

import logging

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import EVENT_ITEM
from .runtime import get_store

_LOGGER = logging.getLogger(__name__)



async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([
        UninusAiCriticalSensor(hass, entry),
        UninusAiFeedAnySensor(hass, entry),
    ])


class _FeedBinaryBase(BinarySensorEntity):
    _attr_has_entity_name = True

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self._hass = hass
        self._entry_id = entry.entry_id
        self._unsub = None

    @property
    def unique_id(self) -> str:
        raise NotImplementedError

    def _on(self) -> bool:
        raise NotImplementedError

    @property
    def is_on(self) -> bool:
        return self._on()

    async def async_added_to_hass(self) -> None:
        @callback
        def _refresh(_event=None) -> None:
            self.async_write_ha_state()

        self._unsub = self._hass.bus.async_listen(EVENT_ITEM, _refresh)

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub:
            self._unsub()


class UninusAiCriticalSensor(_FeedBinaryBase):
    _attr_name = "緊急訊息"
    _attr_icon = "mdi:alert-octagon-outline"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, entry)
        self.entity_id = "binary_sensor.uninus_ai_feed_critical"

    @property
    def unique_id(self) -> str:
        return f"{self._entry_id}-critical-v2"

    def _on(self) -> bool:
        return bool(get_store(self._hass).counts()["by_severity"].get("critical"))


class UninusAiFeedAnySensor(_FeedBinaryBase):
    _attr_name = "任何未結訊息"
    _attr_icon = "mdi:inbox-arrow-down"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, entry)
        self.entity_id = "binary_sensor.uninus_ai_feed_any"

    @property
    def unique_id(self) -> str:
        return f"{self._entry_id}-any-v2"

    def _on(self) -> bool:
        c = get_store(self._hass).counts()
        return c["active"] > 0