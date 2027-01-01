"""選項流程回帶測試：async_step_init 應把 config_entry.options 的已存值回填表單。

v0.3.1 修復：選項流程原本用靜態 schema（沒有 add_suggested_values_to_schema），
重開表單時只顯示 default、不回帶已存值（使用者感知為「設定不會記得」）。
本測試用 __new__ 繞過 __init__＋mock hass/config_entry，跑 async_step_init
驗證已存值經 add_suggested_values_to_schema 回填進表單 schema。

Run:  python -m pytest tests/ -q
"""
from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

import voluptuous as vol

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.uninus_ai_feed.config_flow import (  # noqa: E402
    UninusAiFeedOptionsFlow,
)


def _suggested(schema: vol.Schema) -> dict:
    """從 schema 抽出各欄位的 suggested_value（選項表單回帶的機制）。"""
    out = {}
    for key, _val in schema.schema.items():
        if isinstance(key, vol.Marker) and key.description:
            sv = key.description.get("suggested_value")
            if sv is not None:
                out[key.schema] = sv
    return out


class TestOptionsFlowPrefill(unittest.TestCase):
    """只測 async_step_init 的回帶邏輯（不起 live core）。"""

    def _flow(self, options):
        flow = UninusAiFeedOptionsFlow.__new__(UninusAiFeedOptionsFlow)
        flow.context = {}
        flow.handler = "entry123"
        entry = Mock()
        entry.options = options
        hass = Mock()
        hass.config_entries.async_get_known_entry.return_value = entry
        flow.hass = hass
        captured = {}
        flow.async_show_form = lambda **kw: captured.update(kw) or {"type": "form"}
        return flow, captured

    def test_step_init_prefills_saved_values(self):
        saved = {
            "hermes_base_url": "https://farm.example:8443",
            "hermes_model": "qwen-local",
            "farm_context": "番茄園",
            "ttl_hours": 48,
            "popup_critical": "toast",
        }
        flow, captured = self._flow(saved)
        asyncio.run(flow.async_step_init(None))
        sug = _suggested(captured["data_schema"])
        self.assertEqual(sug.get("hermes_base_url"), "https://farm.example:8443")
        self.assertEqual(sug.get("hermes_model"), "qwen-local")
        self.assertEqual(sug.get("farm_context"), "番茄園")
        self.assertEqual(sug.get("ttl_hours"), 48)
        self.assertEqual(sug.get("popup_critical"), "toast")

    def test_step_init_empty_options_no_suggested(self):
        flow, captured = self._flow({})
        asyncio.run(flow.async_step_init(None))
        self.assertEqual(_suggested(captured["data_schema"]), {})

    def test_step_init_partial_options(self):
        flow, captured = self._flow({"hermes_base_url": "https://only:1"})
        asyncio.run(flow.async_step_init(None))
        sug = _suggested(captured["data_schema"])
        self.assertEqual(sug.get("hermes_base_url"), "https://only:1")
        self.assertNotIn("hermes_model", sug)

    def test_schema_has_ai_chat_target(self):
        # v0.12.0：選項 schema 應含帶入 AI 對話目標（panel／webapp）
        flow, captured = self._flow({})
        asyncio.run(flow.async_step_init(None))
        names = set()
        for key, _val in captured["data_schema"].schema.items():
            names.add(key.schema if isinstance(key, vol.Marker) else key)
        self.assertIn("ai_chat_target", names)

    def test_defaults_ai_chat_target_panel(self):
        # v0.12.0：預設目標為面板（內建、永遠可用）
        from custom_components.uninus_ai_feed.runtime import DEFAULTS
        self.assertEqual(DEFAULTS.get("ai_chat_target"), "panel")


if __name__ == "__main__":
    unittest.main()