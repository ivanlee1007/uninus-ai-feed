"""Config flow: single entry, full options form on first run + Options flow.

Import/typing style deliberately mirrors the proven uninus_device_monitor_center
pattern (HA 2026.12 / probatio): module-style selector access, plain-dict select
options, no ConfigFlowResult import, every data_schema field value is a
serializable selector instance — never bare callables.
"""
from __future__ import annotations

import uuid
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigSubentryFlow,
    OptionsFlow,
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_FARM_ALLOWLIST,
    CONF_FARM_CONTEXT,
    CONF_FARM_ID,
    DEFAULT_ALLOWLIST,
    DEFAULT_SNOOZE_HOURS,
    DEFAULT_TTL_HOURS,
    DOMAIN,
    PROPOSAL_TTL_HOURS_DEFAULT,
    RATE_LIMIT_PER_MIN_DEFAULT,
    RATE_LIMIT_PER_MIN_MAX,
    SUBENTRY_TYPE_FARM,
)


def _options_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional("hermes_base_url", default=""): selector.TextSelector(),
            vol.Optional("hermes_api_key", default=""): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
            vol.Optional("hermes_model", default="local"): selector.TextSelector(),
            vol.Optional("hermes_verify_ssl", default=False): selector.BooleanSelector(),
            vol.Optional("hermes_webapp_url", default=""): selector.TextSelector(),
            vol.Optional("ai_chat_target", default="panel"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "panel", "label": "AI 對話面板（內建、永遠可用）"},
                        {"value": "webapp", "label": "Hermes Webapp（外部、需設定 URL）"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional("farm_context", default=""): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
            vol.Optional("popup_critical", default="dialog"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "dialog", "label": "置中對話框"},
                        {"value": "toast", "label": "提示條"},
                        {"value": "off", "label": "關"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional("popup_warning", default="toast"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "toast", "label": "提示條"},
                        {"value": "dialog", "label": "置中對話框"},
                        {"value": "off", "label": "關"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional("popup_info", default="toast"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "toast", "label": "提示條"},
                        {"value": "off", "label": "關"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional("reopen_on_load", default=False): selector.BooleanSelector(),
            vol.Optional("device_allowlist", default=",".join(DEFAULT_ALLOWLIST)): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
            vol.Optional("mirror_enabled", default=False): selector.BooleanSelector(),
            vol.Optional("ttl_hours", default=DEFAULT_TTL_HOURS): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=720, step=1, mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional("rate_limit_per_min", default=RATE_LIMIT_PER_MIN_DEFAULT): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=RATE_LIMIT_PER_MIN_MAX, step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional("proposal_ttl_hours", default=PROPOSAL_TTL_HOURS_DEFAULT): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=720, step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional("propose_only_mode", default=False): selector.BooleanSelector(),
            vol.Optional("snooze_default_hours", default=str(DEFAULT_SNOOZE_HOURS)): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "1", "label": "1 小時（預設）"},
                        {"value": "2", "label": "2 小時"},
                        {"value": "8", "label": "8 小時"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )


class UninusAiFeedConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial config flow (single entry)."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="UNiNUS AI Feed", data=user_input)
        return self.async_show_form(step_id="user", data_schema=_options_schema())

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return UninusAiFeedOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """v0.11.0 多農場綁定（選項 B）：農場＝config subentry。"""
        return {SUBENTRY_TYPE_FARM: FarmSubentryFlowHandler}


def _new_farm_id() -> str:
    """ Stable farm ID（不依名稱／索引；允許同名，故 ID 不可由名稱推導）。"""
    return "farm-" + uuid.uuid4().hex[:10]


def _farm_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required("name"): selector.TextSelector(),
            vol.Optional(CONF_FARM_CONTEXT, default=""): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
            vol.Optional(CONF_FARM_ALLOWLIST, default=""): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
        }
    )


class FarmSubentryFlowHandler(ConfigSubentryFlow):
    """農場 subentry 流程（v0.11.0 多農場綁定，選項 B）。

    新增／編輯農場。stable ID 建立時產生一次（編輯不變）；允許同名（OpenCWB
    慣例）。農場級白名單於執行時與全域取交集（見 runtime.farm_allowlist_for）——
    農場不能擴張全域權限，只能收縮。
    """

    @property
    def _is_new(self) -> bool:
        return self.source == SOURCE_USER

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """新增農場。"""
        return await self.async_step_farm()

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None):
        """編輯既有農場（stable ID 保留）。"""
        return await self.async_step_farm()

    async def async_step_farm(self, user_input: dict[str, Any] | None = None):
        entry = self._get_entry()
        if entry.state != ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")
        errors: dict[str, str] = {}
        existing = None if self._is_new else self._get_reconfigure_subentry()
        if user_input is not None:
            name = str(user_input.get("name") or "").strip()
            if not name:
                errors["name"] = "name_required"
            else:
                data = {
                    CONF_FARM_ID: (existing.data.get(CONF_FARM_ID) if existing else None)
                                  or _new_farm_id(),
                    CONF_FARM_CONTEXT: str(user_input.get(CONF_FARM_CONTEXT) or "").strip(),
                    CONF_FARM_ALLOWLIST: str(user_input.get(CONF_FARM_ALLOWLIST) or "").strip(),
                }
                if self._is_new:
                    return self.async_create_entry(title=name, data=data)
                return self.async_update_and_abort(entry, existing, title=name, data=data)
        prefill: dict[str, Any] = {}
        if existing is not None:
            prefill = {
                "name": existing.title,
                CONF_FARM_CONTEXT: existing.data.get(CONF_FARM_CONTEXT, ""),
                CONF_FARM_ALLOWLIST: existing.data.get(CONF_FARM_ALLOWLIST, ""),
            }
        elif user_input:
            prefill = user_input
        return self.async_show_form(
            step_id="farm",
            data_schema=self.add_suggested_values_to_schema(_farm_schema(), prefill),
            errors=errors or None,
        )


class UninusAiFeedOptionsFlow(OptionsFlow):
    """Options: same schema as the initial flow."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                _options_schema(), self.config_entry.options
            ),
        )