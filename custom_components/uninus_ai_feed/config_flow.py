"""Config flow: single entry, full options form on first run + Options flow.

Import/typing style deliberately mirrors the proven uninus_device_monitor_center
pattern (HA 2026.12 / probatio): module-style selector access, plain-dict select
options, no ConfigFlowResult import, every data_schema field value is a
serializable selector instance — never bare callables.
"""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    DEFAULT_ALLOWLIST,
    DEFAULT_SNOOZE_HOURS,
    DEFAULT_TTL_HOURS,
    DOMAIN,
    PROPOSAL_TTL_HOURS_DEFAULT,
    RATE_LIMIT_PER_MIN_DEFAULT,
    RATE_LIMIT_PER_MIN_MAX,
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