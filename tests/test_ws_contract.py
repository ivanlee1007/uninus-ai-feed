"""WS 指令名稱契約測試：前端字面值 ↔ 後端常數一致性。

v0.5.1 事故回歸：const.py 的 WS_CHAT_SEND／WS_CHAT_RESOLVE_PROPOSAL 值曾遭
遮罩傳輸破壞成佔位字串，後端於錯誤指令名下註冊，對話面板的送出與確認／拒絕
按鈕全部 unknown_command——當時 110 式測試全過（沒有任何測試釘住常數值）。
本檔釘住三件事：
1. const.py 所有 WS_* 常數形狀正確（domain 前綴＋無遮罩殘留）；
2. 前端 www/*.js 呼叫的每個 uninus_ai_feed/* 字面值都存在於後端常數集合；
3. 套件原始碼無遮罩殘留標記（三個連續星號）。

Run:  python -m pytest tests/test_ws_contract.py -q
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "uninus_ai_feed"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.uninus_ai_feed import const  # noqa: E402

MASK = chr(42) * 3  # 三個連續星號——遮罩傳輸殘留標記
PREFIX = const.STATIC_URL_PATH.lstrip("/") + "/"  # domain 前綴（含尾Slash）


def _ws_constants() -> dict:
    return {
        name: getattr(const, name)
        for name in dir(const)
        if name.startswith("WS_") and isinstance(getattr(const, name), str)
    }


class TestWsConstantShape(unittest.TestCase):
    def test_all_ws_constants_wellformed(self):
        pattern = re.compile(re.escape(PREFIX) + r"[a-z_]+$")
        bad = []
        for name, value in sorted(_ws_constants().items()):
            if MASK in value or not pattern.match(value):
                bad.append(f"{name}={value!r}")
        self.assertEqual(
            bad, [],
            f"WS 常數形狀錯誤（疑似遮罩殘留）：{bad}",
        )

    def test_no_mask_artifact_in_package_source(self):
        bad = []
        for p in sorted(PKG.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts:
                continue
            if p.suffix not in (".py", ".js", ".json", ".yaml"):
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except Exception:
                continue
            if MASK in text:
                bad.append(str(p.relative_to(ROOT)).replace("\\", "/"))
        self.assertEqual(bad, [], f"套件原始碼含遮罩殘留：{bad}")


class TestFrontendBackendContract(unittest.TestCase):
    def test_frontend_literals_registered_in_backend(self):
        registered = set(_ws_constants().values())
        missing = []
        for js in sorted((PKG / "www").glob("*.js")):
            text = js.read_text(encoding="utf-8")
            for lit in re.findall(r'type:\s*"([^"]+)"', text):
                if lit.startswith(PREFIX) and lit not in registered:
                    missing.append(f"{js.name}: {lit}")
        self.assertEqual(
            missing, [],
            f"前端呼叫未註冊的指令：{missing}",
        )


class TestChatDeleteContract(unittest.TestCase):
    """v0.8.0：chat_delete 常數釘值——遮罩事故回歸防止（v0.5.1 教訓）。"""

    def test_chat_delete_constant_exact(self):
        self.assertEqual(
            getattr(const, "WS_CHAT_DELETE", None),
            "uninus_ai_feed/chat_delete",
        )


QUOTED_EVENT_RE = re.compile(r"\"(uninus_ai_feed_[a-z_]+)\"")


class TestEventLiteralContract(unittest.TestCase):
    """v0.9.0：前端 JS 的引號事件名字面值必須存在於後端 EVENT_* 常數。

    只比對引號字面值——模組檔名（uninus_ai_feed_md.js）與註解不是事件名；
    WS 指令字面值由 TestFrontendBackendContract 涵蓋。
    """

    def test_frontend_event_literals_exist_in_backend(self):
        backend_events = {
            v for k, v in vars(const).items()
            if k.startswith("EVENT_") and isinstance(v, str)
        }
        missing = []
        for js in sorted((PKG / "www").glob("*.js")):
            text = js.read_text(encoding="utf-8")
            for lit in sorted(set(QUOTED_EVENT_RE.findall(text))):
                if lit not in backend_events:
                    missing.append(f"{js.name}: {lit}")
        self.assertEqual(
            missing, [],
            f"前端事件字面值未在後端常數：{missing}",
        )


if __name__ == "__main__":
    unittest.main()