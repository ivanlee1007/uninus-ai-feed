"""reload bug 回歸測試（v0.3.5）：entry reload 後六支服務不得消失。

§七 bugs-1：options flow 觸發 entry reload 後六支服務消失——根因是
async_unload_entry 移除服務後，async_setup_entry 因 static path 重複註冊
（aiohttp 重複加同一路由拋錯）而中斷、服務來不及重註冊（WS 指令因 unload
永不註銷而存活、狀態仍顯示 loaded）。修復：服務先註冊＋static paths 容錯。

本測試模擬 static path 註冊拋錯，驗證 async_setup_entry 仍註冊六支服務
並返回 True（服務不再因 static path 失敗而消失）。

Run:  python -m pytest tests/ -q
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.uninus_ai_feed import async_setup_entry  # noqa: E402
from custom_components.uninus_ai_feed.const import (  # noqa: E402
    DOMAIN,
    SVC_ACKNOWLEDGE,
    SVC_CLEAR,
    SVC_POST_MESSAGE,
    SVC_RESTORE,
    SVC_REQUEST_AI,
    SVC_SNOOZE,
)

SIX = (
    SVC_POST_MESSAGE,
    SVC_ACKNOWLEDGE,
    SVC_SNOOZE,
    SVC_RESTORE,
    SVC_CLEAR,
    SVC_REQUEST_AI,
)


def _mock_hass(registered: dict, static_paths_side_effect=None):
    """最小 hass mock：記錄服務註冊；static paths 可注入拋錯。"""
    hass = Mock()
    hass.data = {}
    hass.services.async_register = (
        lambda dom, name, func, **kw: registered.__setitem__(name, func)
    )
    hass.http.async_register_static_paths = AsyncMock(
        side_effect=static_paths_side_effect
    )
    hass.config_entries.async_forward_entry_setups = AsyncMock(return_value=None)
    return hass


def _mock_entry():
    entry = Mock()
    entry.async_on_unload = Mock()
    entry.add_update_listener = Mock(return_value=lambda: None)

    def _bg(h, coro, name):
        coro.close()  # 避免 maintenance 协程 never-awaited 警告
        return Mock()

    entry.async_create_background_task = _bg
    return entry


def _mock_store():
    store = Mock()
    store.async_load = AsyncMock()
    store.maintenance = Mock(return_value=[])
    store.async_save = AsyncMock()
    store.items = []  # len(store.items) 在 setup_entry 結尾被用
    return store


class TestReloadBugFix(unittest.IsolatedAsyncioTestCase):
    """async_setup_entry 在 static path 失敗時仍須註冊六支服務。"""

    async def _run_setup(self, static_paths_side_effect):
        registered: dict = {}
        hass = _mock_hass(registered, static_paths_side_effect)
        entry = _mock_entry()
        store = _mock_store()
        with patch(
            "custom_components.uninus_ai_feed.FeedStore", return_value=store
        ), patch("custom_components.uninus_ai_feed.ws_api.async_setup"), patch(
            "custom_components.uninus_ai_feed._async_schedule_resource_registration"
        ), patch(
            "custom_components.uninus_ai_feed.dismiss_notification", new=AsyncMock()
        ):
            ok = await async_setup_entry(hass, entry)
        return ok, registered

    async def test_services_registered_when_static_paths_fail(self):
        # reload 情境：static path 已註冊過、重複註冊拋錯——服務仍須存活。
        ok, registered = await self._run_setup(RuntimeError("duplicate route"))
        self.assertTrue(ok, "static path 失敗時 setup_entry 仍須回 True")
        for svc in SIX:
            self.assertIn(svc, registered, f"{svc} 未註冊（reload bug 復發）")

    async def test_services_registered_when_static_paths_ok(self):
        # 一般情境（fresh startup）：static path 正常——六支服務註冊。
        ok, registered = await self._run_setup(None)
        self.assertTrue(ok)
        for svc in SIX:
            self.assertIn(svc, registered)


if __name__ == "__main__":
    unittest.main()