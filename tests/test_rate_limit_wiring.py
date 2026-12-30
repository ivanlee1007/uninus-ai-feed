"""接线测试：_rate_limit_error 读取 Options 并正确拒绝（fake-hass，无 live core）。

Run:  python -m pytest tests/ -q
"""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from homeassistant.exceptions import HomeAssistantError  # noqa: E402

from custom_components.uninus_ai_feed import _rate_limit_error  # noqa: E402
from custom_components.uninus_ai_feed.const import DOMAIN  # noqa: E402
from custom_components.uninus_ai_feed.rate_limit import SlidingWindowLimiter  # noqa: E402


def make_hass(**opt_overrides):
    opts = {"rate_limit_per_min": 60}
    opts.update(opt_overrides)
    hass = SimpleNamespace(
        data={
            DOMAIN: {
                "rate_limiters": {
                    "post": SlidingWindowLimiter(),
                    "request": SlidingWindowLimiter(),
                }
            }
        }
    )
    return hass, opts


class RateLimitWiringTests(unittest.TestCase):
    def test_no_limiters_means_no_limit(self):
        hass = SimpleNamespace(data={})
        err = _rate_limit_error(hass, {"rate_limit_per_min": 60}, "post", "k")
        self.assertIsNone(err)

    def test_zero_disables(self):
        hass, opts = make_hass(rate_limit_per_min=0)
        for i in range(100):
            self.assertIsNone(
                _rate_limit_error(hass, opts, "post", f"k{i}")
            )

    def test_per_key_budget_enforced(self):
        hass, opts = make_hass(rate_limit_per_min=3)
        for i in range(3):
            self.assertIsNone(_rate_limit_error(hass, opts, "post", "same"))
        err = _rate_limit_error(hass, opts, "post", "same")
        self.assertIsInstance(err, HomeAssistantError)
        self.assertIn("速率", str(err))

    def test_other_key_unaffected(self):
        hass, opts = make_hass(rate_limit_per_min=2)
        self.assertIsNone(_rate_limit_error(hass, opts, "post", "a"))
        self.assertIsNone(_rate_limit_error(hass, opts, "post", "a"))
        self.assertIsInstance(
            _rate_limit_error(hass, opts, "post", "a"), HomeAssistantError
        )
        # different key still has full budget
        self.assertIsNone(_rate_limit_error(hass, opts, "post", "b"))

    def test_post_and_request_budgets_isolated(self):
        hass, opts = make_hass(rate_limit_per_min=1)
        self.assertIsNone(_rate_limit_error(hass, opts, "post", "g"))
        self.assertIsInstance(
            _rate_limit_error(hass, opts, "post", "g"), HomeAssistantError
        )
        # request limiter is a separate instance with its own window
        self.assertIsNone(_rate_limit_error(hass, opts, "request", "g"))

    def test_global_key_shared_across_sources(self):
        hass, opts = make_hass(rate_limit_per_min=2)
        # two different sources, but the global key caps combined rate
        self.assertIsNone(_rate_limit_error(hass, opts, "post", "src-a", "g"))
        self.assertIsNone(_rate_limit_error(hass, opts, "post", "src-b", "g"))
        err = _rate_limit_error(hass, opts, "post", "src-c", "g")
        self.assertIsInstance(err, HomeAssistantError)

    def test_malformed_option_falls_back_to_default(self):
        hass, opts = make_hass(rate_limit_per_min="60")
        # string "60" must still work (int() coercion)
        self.assertIsNone(_rate_limit_error(hass, opts, "post", "k"))

    def test_missing_option_uses_default(self):
        hass, opts = make_hass()
        del opts["rate_limit_per_min"]
        # default 60 — a couple of posts must pass
        self.assertIsNone(_rate_limit_error(hass, opts, "post", "k1"))
        self.assertIsNone(_rate_limit_error(hass, opts, "post", "k2"))


if __name__ == "__main__":
    unittest.main(verbosity=2)