"""送達逾時判斷測試（v0.3.6 選項 C）：_delivery_timed_out。

選項 C：送達逾時不標 failed、維持 processing 延後結案（agent 可能仍在
處理、之後會回報）。_delivery_timed_out 判斷 hermes_post 的錯誤文字是否
為逾時——只看例外型別名部分（第一個冒號之前），逾時型別名都含「Timeout」。

Run:  python -m pytest tests/ -q
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.uninus_ai_feed import _delivery_timed_out  # noqa: E402


class TestDeliveryTimedOut(unittest.TestCase):
    def test_timeout_type_names(self):
        for text in (
            "TimeoutError: ",
            "ServerTimeoutError: total timeout",
            "ConnectionTimeoutError: connect timeout",
            "SocketTimeoutError: read timeout",
            "TimeoutError",  # 無冒號
        ):
            self.assertTrue(_delivery_timed_out(text), text)

    def test_non_timeout_errors(self):
        for text in (
            "ClientConnectorError: Cannot connect to host",
            "ConnectionRefusedError: connection refused",
            "ClientError: bad gateway",
            "aiohttp.ClientConnectorSSLError: ssl",
        ):
            self.assertFalse(_delivery_timed_out(text), text)

    def test_message_mentioning_timeout_not_misread(self):
        # 型別名無 Timeout、訊息恰好含 timeout——不應誤判為逾時。
        self.assertFalse(_delivery_timed_out("ClientError: request timeout occurred"))

    def test_non_200_body(self):
        # 非 200 回傳回應內文（非 {型別名}: {訊息} 格式）——通常不誤判為逾時。
        self.assertFalse(_delivery_timed_out("Internal Server Error"))


if __name__ == "__main__":
    unittest.main()