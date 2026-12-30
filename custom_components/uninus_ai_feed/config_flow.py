"""Config flow: single entry, full options form on first run + Options flow.

Per HA 2026.12 (probatio) compatibility: every data_schema field value is a
serializable selector instance — never bare callables.
"""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import DEFAULT_ALLOWLIST, DEFAULT_SNOOZE_HOURS, DEFAULT_TTL_HOURS, DOMAIN


def _options_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional("hermes_base_url", default=""): TextSelector(
                TextSelectorConfig(placeholder="http://homeassistant.local:9119")
            ),
            vol.Optional("hermes_api_key", default=""): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
            vol.Optional("hermes_model", default="local"): TextSelector(),
            vol.Optional("hermes_verify_ssl", default=False): BooleanSelector(),
            vol.Optional("hermes_webapp_url", default=""): TextSelector(
                TextSelectorConfig(placeholder="http://homeassistant.local:9119/webapp/")
            ),
            vol.Optional("farm_context", default=""): TextSelector(
                TextSelectorConfig(multiline=True, placeholder="UNiNUS 溫室・Z1/Z2/Z3 分區・目前作物…")
            ),
            vol.Optional("popup_critical", default="dialog"): SelectSelector(
                SelectSelectorConfig(
                    options=[SelectOptionDict(value="dialog", label="置中對話框"),
                             SelectOptionDict(value="toast", label="提示條"),
                             SelectOptionDict(value="off", label="關")],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional("popup_warning", default="toast"): SelectSelector(
                SelectSelectorConfig(
                    options=[SelectOptionDict(value="toast", label="提示條"),
                             SelectOptionDict(value="dialog", label="置中對話框"),
                             SelectOptionDict(value="off", label="關")],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional("popup_info", default="toast"): SelectSelector(
                SelectSelectorConfig(
                    options=[SelectOptionDict(value="toast", label="提示條"),
                             SelectOptionDict(value="off", label="關")],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional("reopen_on_load", default=False): BooleanSelector(),
            vol.Optional("device_allowlist", default=",".join(DEFAULT_ALLOWLIST)): TextSelector(
                TextSelectorConfig(multiline=True)
            ),
            vol.Optional("mirror_enabled", default=False): BooleanSelector(),
            vol.Optional("ttl_hours", default=DEFAULT_TTL_HOURS): NumberSelector(
                NumberSelectorConfig(min=1, max=720, step=1, mode=NumberSelectorMode.BOX)
            ),
            vol.Optional("snooze_default_hours", default=str(DEFAULT_SNOOZE_HOURS)): SelectSelector(
                SelectSelectorConfig(
                    options=[SelectOptionDict(value="1", label="1 小時（預設）"),
                             SelectOptionDict(value="2", label="2 小時"),
                             SelectOptionDict(value="8", label="8 小時")],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )


class UninusAiFeedConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial config flow (single entry)."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="UNiNUS AI Feed", data=user_input)
        return self.async_show_form(step_id="user", data_schema=_options_schema())

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return UninusAiFeedOptionsFlow()


class UninusAiFeedOptionsFlow(OptionsFlow):
    """Options: same schema as the initial flow."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self.async_create_entry(data=user_input)
        return self.async_show_form(step_id="init", data_schema=_options_schema())