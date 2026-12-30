"""Unit tests for the pure sliding-window rate limiter (no Home Assistant needed).

Run:  python -m pytest tests/ -q     (or: python tests/test_rate_limit.py)
"""
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = ROOT / "custom_components" / "uninus_ai_feed"

pkg = types.ModuleType("uaf")
pkg.__path__ = [str(PKG_DIR)]
sys.modules.setdefault("uaf", pkg)


def _load(name):
    spec = importlib.util.spec_from_file_location(f"uaf.{name}", PKG_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"uaf.{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


rl = _load("rate_limit")


# ---------------- basic window semantics ----------------

def test_burst_within_limit_allowed():
    lim = rl.SlidingWindowLimiter()
    for i in range(5):
        assert lim.allow("agent", now=float(i), limit_per_min=5) is True
    # 6th inside the same window is denied
    assert lim.allow("agent", now=5.5, limit_per_min=5) is False


def test_exactly_at_limit_allowed_one_over_denied():
    lim = rl.SlidingWindowLimiter()
    for i in range(60):
        assert lim.allow("k", now=float(i), limit_per_min=60) is True
    # inside the window the 61st hit is denied ...
    assert lim.allow("k", now=59.5, limit_per_min=60) is False
    # ... but once the t=0.0 hit reaches the 60s cutoff it expires,
    # freeing exactly one slot (boundary semantics: hit age == window is out)
    assert lim.allow("k", now=60.0, limit_per_min=60) is True


def test_window_slides_allows_again():
    lim = rl.SlidingWindowLimiter()
    for i in range(3):
        assert lim.allow("k", now=100.0 + i, limit_per_min=3) is True
    assert lim.allow("k", now=102.5, limit_per_min=3) is False
    # first hit (t=100) expires after 100+60; at t=160.5 the window holds
    # only t=101,102 -> one slot free again
    assert lim.allow("k", now=160.5, limit_per_min=3) is True


def test_hit_exactly_at_window_edge_expires():
    lim = rl.SlidingWindowLimiter()
    assert lim.allow("k", now=100.0, limit_per_min=1) is True
    assert lim.allow("k", now=159.0, limit_per_min=1) is False
    # at exactly 160.0 the t=100 hit is at the cutoff and pruned
    assert lim.allow("k", now=160.0, limit_per_min=1) is True


# ---------------- key isolation ----------------

def test_keys_are_isolated():
    lim = rl.SlidingWindowLimiter()
    for i in range(2):
        assert lim.allow("a", now=float(i), limit_per_min=2) is True
    assert lim.allow("a", now=2.5, limit_per_min=2) is False
    # a different key still has its full budget
    assert lim.allow("b", now=3.0, limit_per_min=2) is True


# ---------------- disabled / degenerate limits ----------------

def test_zero_limit_disables():
    lim = rl.SlidingWindowLimiter()
    for i in range(100):
        assert lim.allow("k", now=float(i), limit_per_min=0) is True


def test_negative_limit_disables():
    lim = rl.SlidingWindowLimiter()
    assert lim.allow("k", now=0.0, limit_per_min=-5) is True


# ---------------- retry_after ----------------

def test_retry_after_zero_when_allowed():
    lim = rl.SlidingWindowLimiter()
    assert lim.retry_after("fresh", now=10.0) == 0.0


def test_retry_after_when_denied():
    lim = rl.SlidingWindowLimiter()
    assert lim.allow("k", now=100.0, limit_per_min=1) is True
    assert lim.allow("k", now=101.0, limit_per_min=1) is False
    ra = lim.retry_after("k", now=101.0)
    assert 58.0 < ra <= 59.0 + 1e-9, ra


def test_retry_after_prunes_expired():
    lim = rl.SlidingWindowLimiter()
    lim.allow("k", now=100.0, limit_per_min=1)
    assert lim.retry_after("k", now=200.0) == 0.0


# ---------------- memory guard ----------------

def test_prune_drops_idle_keys_under_cap():
    lim = rl.SlidingWindowLimiter()
    for i in range(5000):
        lim.allow(f"k{i}", now=0.0, limit_per_min=10)
    # all keys idle by now; a prune pass must shrink the dict
    removed = lim.prune(now=1000.0)
    assert removed > 0
    assert len(lim.keys_snapshot()) < 5000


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