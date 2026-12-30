"""Unit tests for the pure validation/policy layer (no Home Assistant needed).

Run:  python -m pytest tests/ -q     (or: python tests/test_validation.py)
The conftest loads const.py + validation.py as a synthetic package so the
HA-dependent __init__ is never imported.
"""
import importlib.util
import sys
import types
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = ROOT / "custom_components" / "uninus_ai_feed"

# --- load const + validation without importing the HA-dependent package ---
pkg = types.ModuleType("uaf")
pkg.__path__ = [str(PKG_DIR)]
sys.modules.setdefault("uaf", pkg)


def _load(name):
    spec = importlib.util.spec_from_file_location(f"uaf.{name}", PKG_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"uaf.{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


const = _load("const")
val = _load("validation")

ALLOW = list(const.DEFAULT_ALLOWLIST)
NOW = datetime(2026, 12, 30, 12, 0, 0)


def base_payload(**over):
    p = {
        "title": "Z2 土壤濕度持續下降",
        "severity": "critical",
        "category": "irrigation",
        "body_md": "根區濕度 6 小時內自 31% 降至 24%。",
        "entity_refs": ["sensor.soil_moisture_z2", "switch.irrigation_z2"],
        "dedupe_key": "soil_low:z2",
        "source": {"kind": "agent", "name": "Hermes Agent"},
    }
    p.update(over)
    return p


# ---------------- normalize_message ----------------

def test_minimal_payload_ok():
    item = val.normalize_message(base_payload(), ALLOW)
    assert item["severity"] == "critical"
    assert item["dedupe_key"] == "soil_low:z2"
    assert item["actions"] == []


def test_bad_severity_rejected():
    try:
        val.normalize_message(base_payload(severity="urgent"), ALLOW)
        assert False, "should raise"
    except val.ValidationError:
        pass


def test_bad_category_rejected():
    try:
        val.normalize_message(base_payload(category="weather"), ALLOW)
        assert False
    except val.ValidationError:
        pass


def test_title_too_long_rejected():
    try:
        val.normalize_message(base_payload(title="x" * 201), ALLOW)
        assert False
    except val.ValidationError:
        pass


def test_body_too_long_rejected():
    try:
        val.normalize_message(base_payload(body_md="x" * 8001), ALLOW)
        assert False
    except val.ValidationError:
        pass


def test_ttl_out_of_range_rejected():
    try:
        val.normalize_message(base_payload(ttl_hours=0), ALLOW)
        assert False
    except val.ValidationError:
        pass
    try:
        val.normalize_message(base_payload(ttl_hours=1000), ALLOW)
        assert False
    except val.ValidationError:
        pass


def test_source_string_coerced():
    item = val.normalize_message(base_payload(source="cron"), ALLOW)
    assert item["source"] == {"kind": "cron", "name": "cron"}


# ---------------- action validation (security core) ----------------

def test_actuate_valid():
    actions = [{
        "kind": "actuate", "label": "現在灌溉 Z2",
        "service": "switch.turn_on", "target": "switch.irrigation_z2",
        "confirm_text": "開啟 Z2 灌溉",
    }]
    out = val.validate_actions(actions, base_payload()["entity_refs"], ALLOW)
    assert out[0]["service"] == "switch.turn_on"


def test_actuate_target_must_be_in_refs():
    actions = [{
        "kind": "actuate", "label": "開泵", "service": "switch.turn_on",
        "target": "switch.pump_main", "confirm_text": "開",
    }]
    try:
        val.validate_actions(actions, base_payload()["entity_refs"], ALLOW)
        assert False, "target outside entity_refs must be rejected"
    except val.ValidationError as e:
        assert "entity_refs" in str(e)


def test_actuate_outside_allowlist_rejected():
    actions = [{
        "kind": "actuate", "label": " restart", "service": "homeassistant.restart",
        "target": "switch.irrigation_z2", "confirm_text": "x",
    }]
    try:
        val.validate_actions(actions, base_payload()["entity_refs"], ALLOW)
        assert False
    except val.ValidationError:
        pass


def test_denylist_beats_allowlist():
    # even if someone widens the allowlist, denylist prefixes stay blocked
    wide = ALLOW + ["homeassistant.*", "hassio.*"]
    actions = [{
        "kind": "actuate", "label": "x", "service": "homeassistant.restart",
        "target": "switch.irrigation_z2", "confirm_text": "y",
    }]
    try:
        val.validate_actions(actions, base_payload()["entity_refs"], wide)
        assert False, "denylist must win"
    except val.ValidationError:
        pass


def test_actuate_missing_confirm_text_rejected():
    actions = [{
        "kind": "actuate", "label": "x", "service": "switch.turn_on",
        "target": "switch.irrigation_z2",
    }]
    try:
        val.validate_actions(actions, base_payload()["entity_refs"], ALLOW)
        assert False
    except val.ValidationError:
        pass


def test_too_many_actions_rejected():
    actions = [{"kind": "ack", "label": f"a{i}"} for i in range(const.CAP_ACTIONS + 1)]
    try:
        val.validate_actions(actions, [], ALLOW)
        assert False
    except val.ValidationError:
        pass


def test_link_requires_http():
    try:
        val.validate_actions([{"kind": "link", "label": "x", "url": "javascript:alert(1)"}], [], ALLOW)
        assert False
    except val.ValidationError:
        pass


# ---------------- expiry & pruning ----------------

def test_is_expired():
    from datetime import timedelta
    item = {"status": "active", "expires_at": NOW.isoformat()}
    assert val.is_expired(item, NOW + timedelta(minutes=1)) is True
    assert val.is_expired(item, NOW - timedelta(minutes=1)) is False
    item2 = {"status": "acknowledged", "expires_at": NOW.isoformat()}
    assert val.is_expired(item2, NOW + timedelta(hours=11)) is False


def test_snooze_until():
    assert val.snooze_until(NOW, 2) == NOW.replace(hour=14)


# ---------------- context bundle ----------------

def test_context_bundle_contains_sections():
    item = base_payload()
    item["updated_at"] = NOW.isoformat()
    item["history"] = [{"time": "11:59", "text": "已知悉"}]
    related = [base_payload(title="相關問題", updated_at=NOW.isoformat(), severity="warning")]
    bundle = val.context_bundle(
        item, related,
        {"sensor.soil_moisture_z2": "24%"},
        item["history"], "幫我把 Z2 灌溉 20 分鐘", "UNiNUS 溫室・Z2 分區",
    )
    for needle in ["【訊息】", "【內文】", "【相關設備與狀態快照】", "sensor.soil_moisture_z2＝24%",
                   "【相關訊息", "【動作歷史】", "【使用者指示】", "【農場情境】"]:
        assert needle in bundle, needle


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    fails = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as e:
            fails += 1
            print(f"FAIL {fn.__name__}: {e}")
    print(f"\n{len(fns) - fails}/{len(fns)} passed")
    sys.exit(1 if fails else 0)