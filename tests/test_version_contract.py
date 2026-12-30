"""Version contract: manifest.json == const.VERSION == card CARD_VERSION.

The served card resource URL (?v=) comes from const.VERSION; the card prints
CARD_VERSION in its footer; Marketplace/HACS reads the manifest. Drift between
the three caused real cache/provenance incidents in the sibling repos, so the
family discipline pins them together (RED-first bump on every release).

Run:  python -m pytest tests/ -q     (or: python tests/test_version_contract.py)
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "uninus_ai_feed"


def _manifest_version() -> str:
    data = json.loads((PKG / "manifest.json").read_text(encoding="utf-8"))
    return str(data.get("version") or "")


def _const_version() -> str:
    m = re.search(r'^VERSION\s*=\s*"([^"]+)"',
                  (PKG / "const.py").read_text(encoding="utf-8"), re.M)
    assert m, "VERSION not found in const.py"
    return m.group(1)


def _card_version() -> str:
    m = re.search(r'const CARD_VERSION\s*=\s*"([^"]+)"',
                  (PKG / "www" / "uninus_ai_feed_card.js").read_text(encoding="utf-8"))
    assert m, "CARD_VERSION not found in uninus_ai_feed_card.js"
    return m.group(1)


def test_versions_consistent():
    manifest = _manifest_version()
    const = _const_version()
    card = _card_version()
    assert manifest and manifest == manifest.strip(), "manifest version malformed"
    assert const == manifest, f"const.VERSION ({const}) != manifest ({manifest})"
    assert card == manifest, f"card CARD_VERSION ({card}) != manifest ({manifest})"


def test_card_resource_path_matches_static_layout():
    from importlib.util import module_from_spec, spec_from_file_location
    import types
    pkg = types.ModuleType("uafc")
    pkg.__path__ = [str(PKG)]
    sys.modules.setdefault("uafc", pkg)
    spec = spec_from_file_location("uafc.const", PKG / "const.py")
    const = module_from_spec(spec)
    sys.modules["uafc.const"] = const
    spec.loader.exec_module(const)
    assert const.CARD_RESOURCE_PATH == f"{const.STATIC_URL_PATH}/{const.CARD_FILE}"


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