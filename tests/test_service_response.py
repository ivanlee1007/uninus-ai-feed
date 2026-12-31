"""服務 response support 註冊測試（v0.3.2）。

六支服務必須以 supports_response=SupportsResponse.OPTIONAL 註冊，REST
`?return_response=true`（blocking）才拿得到 handler 回傳的 dict——DESIGN.md §15
「服務回傳值未經 REST 暴露」後續功課的修復驗證。選 OPTIONAL 而非 ONLY：
未要求回傳的呼叫（automation／卡片／WS）維持 fire-and-forget 行為不變。

Fake-hass based（同 test_card_resource 模式）：只攔 hass.services.async_register
的呼叫參數，handler 工廠只捕捉閉包、註冊階段不執行，不需 live core。

Run:  python -m pytest tests/ -q     (or: python tests/test_service_response.py)
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from homeassistant.core import SupportsResponse  # noqa: E402

from custom_components.uninus_ai_feed import _register_services  # noqa: E402
from custom_components.uninus_ai_feed.const import DOMAIN  # noqa: E402

EXPECTED_SERVICES = {
    "post_message",
    "acknowledge",
    "snooze",
    "restore",
    "clear",
    "request_ai",
}


class FakeServices:
    """攔 async_register 呼叫參數的服務註冊表替身。"""

    def __init__(self):
        self.calls: list[dict] = []

    def async_register(self, domain, service, func, schema=None,
                       supports_response=None, job_type=None, **kwargs):
        self.calls.append({
            "domain": domain,
            "service": service,
            "func": func,
            "schema": schema,
            "supports_response": supports_response,
        })


class FakeHass:
    def __init__(self):
        self.services = FakeServices()


class TestServiceRegistration(unittest.TestCase):
    def setUp(self):
        self.hass = FakeHass()
        _register_services(self.hass)
        self.by_name = {c["service"]: c for c in self.hass.services.calls}

    def test_all_six_services_registered(self):
        self.assertEqual(set(self.by_name), EXPECTED_SERVICES)

    def test_domain_correct(self):
        for c in self.hass.services.calls:
            self.assertEqual(c["domain"], DOMAIN)

    def test_all_support_optional_response(self):
        for name, c in self.by_name.items():
            self.assertIs(
                c["supports_response"], SupportsResponse.OPTIONAL,
                f"{name} 未宣告 supports_response=OPTIONAL",
            )

    def test_all_have_input_schema(self):
        for name, c in self.by_name.items():
            self.assertIsNotNone(c["schema"], f"{name} 缺少輸入 schema")

    def test_handlers_are_callables(self):
        # _make_* 回傳閉包；註冊階段只捕捉、不執行
        for name, c in self.by_name.items():
            self.assertTrue(callable(c["func"]), f"{name} handler 不可呼叫")


if __name__ == "__main__":
    unittest.main(verbosity=2)