"""The UNiNUS AI Feed integration.

Layers 2+3 of the design (docs/DESIGN.md): persistent AI diagnostic feed with
services, websocket API, entities, bell-layer notifications, and the global
notify module registered through frontend.add_extra_js_url.

v0.2.0 adds (docs/DESIGN.md §12 P2):
- Lovelace card resource auto-registration (storage mode), ported from the
  proven uninus_device_monitor_center v0.8.12 pattern: bounded-retry
  convergence, own-host ownership, versioned ?v= dedupe, uninstall cleanup.
- Write-path rate limiting (post_message / request_ai) against runaway loops.
"""
from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from urllib.parse import urlsplit

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import (
    CoreState,
    HomeAssistant,
    ServiceCall,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from . import api as ws_api
from .const import (
    CAP_HISTORY,
    CAP_PROMPT,
    CATEGORIES,
    CARD_RESOURCE_PATH,
    CARD_RESOURCE_PATHS,
    DOMAIN,
    PRUNE_INTERVAL_SEC,
    RATE_LIMIT_PER_MIN_DEFAULT,
    SEVERITIES,
    STATIC_URL_PATH,
    SVC_ACKNOWLEDGE,
    SVC_CLEAR,
    SVC_POST_MESSAGE,
    SVC_RESTORE,
    SVC_REQUEST_AI,
    SVC_SNOOZE,
    VERSION,
    NOTIFY_MODULE,
)
from .rate_limit import SlidingWindowLimiter
from .runtime import (
    AGENT_TASK_SYSTEM_PROMPT,
    propose_only_directive,
    actor_name,
    build_context_bundle,
    dismiss_notification,
    ensure_persistent_notification,
    fire_item_event,
    get_allowlist,
    get_options,
    get_store,
    hermes_post,
    mirror_to_notification_center,
    resolve_farm,
)
from .storage import FeedStore
from .validation import ValidationError, normalize_message

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]
# Shared-resource lifecycle sentinels (hass.data keys), ported from the shipped
# uninus_device_monitor_center / nutrient-tank / water-control pattern: the
# lock serialises the startup task against entry-setup repairs; the flag stops
# a still-pending startup task from re-adding the resource after an uninstall
# removed it.
_RESOURCE_LOCK = f"{DOMAIN}.dashboard_resource_lock"
_RESOURCE_REMOVED = f"{DOMAIN}.dashboard_resource_removed"

SVC_POST_SCHEMA = vol.Schema(
    {
        vol.Required("title"): str,
        vol.Optional("severity", default="info"): vol.In(SEVERITIES),
        vol.Optional("category", default="system"): vol.In(CATEGORIES),
        vol.Optional("body_md", default=""): str,
        vol.Optional("entity_refs", default=[]): [str],
        vol.Optional("dedupe_key"): str,
        vol.Optional("request_id"): str,
        vol.Optional("ttl_hours"): vol.All(vol.Coerce(float), vol.Range(min=0.01, max=720)),
        vol.Optional("actions", default=[]): [dict],
        vol.Optional("source", default="agent"): str,
        vol.Optional("farm"): str,  # v0.11.0 多農場綁定：farm_id 或名稱
    }
)

SVC_ACK_SCHEMA = vol.Schema(
    {
        vol.Optional("item_id"): str,
        vol.Optional("dedupe_key"): str,
        vol.Optional("all_active", default=False): bool,
    }
)

SVC_SNOOZE_SCHEMA = vol.Schema(
    {
        vol.Required("item_id"): str,
        vol.Optional("hours"): vol.All(vol.Coerce(int), vol.In((1, 2, 8, 24))),
    }
)

SVC_RESTORE_SCHEMA = vol.Schema({vol.Required("item_id"): str})

SVC_CLEAR_SCHEMA = vol.Schema(
    {
        vol.Optional("item_id"): str,
        vol.Optional("all_acknowledged", default=False): bool,
    }
)

SVC_REQUEST_SCHEMA = vol.Schema(
    {
        vol.Required("prompt"): str,
        vol.Optional("item_id"): str,
        vol.Optional("title", default="請 AI 處理事件"): str,
    }
)


# ---------------------------------------------------------- card resource
# Ported from the proven uninus_device_monitor_center v0.8.12 pattern
# (nutrient-tank / water-control lineage): Marketplace/HACS installs do not
# register the Lovelace resource, and a one-shot registration races Lovelace's
# own setup (our entry can be set up first on a cold start). Convergence is
# therefore a bounded background retry; ownership is own-host-only; the
# versioned ?v= URL dedupes and upgrades in place; uninstall removes it.


def _ours(hass: HomeAssistant, url: str, paths=None) -> bool:
    """True only for resources pointing at this integration's own card module.

    ``paths`` defaults to every card resource we own (main feed card + AI chat
    panel); per-path convergence passes a single-element list. A relative URL
    on our path is always ours. An absolute URL counts only on one of the
    host's own addresses (server_host / internal_url / external_url) — a
    foreign host serving the same path belongs to someone else and must never
    be touched or deduped against.
    """
    if paths is None:
        paths = CARD_RESOURCE_PATHS
    parts = urlsplit(url)
    if parts.path not in paths:
        return False
    if not parts.netloc:
        return True
    own = [getattr(hass.config, "server_host", None)]
    for field in ("internal_url", "external_url"):
        value = getattr(hass.config, field, None)
        if value:
            own.append(urlsplit(value).netloc)
    own = [value for value in own if value]
    if not own:
        return False
    for value in own:
        if parts.netloc == value:
            return True
        own_host = urlsplit(f"http://{value}").hostname
        if parts.hostname and parts.hostname == own_host:
            return True
    return False


def _storage_resources(hass: HomeAssistant):
    """The Lovelace resource collection, but only in storage mode.

    YAML-mode Lovelace keeps resources in configuration.yaml — that collection
    is read-only and must never be written. ``resource_mode`` is the current
    attribute; ``mode`` is the older name (both probed, ported from shipped).
    Returns None when Lovelace is absent or not in storage mode.
    """
    from homeassistant.components.lovelace.const import LOVELACE_DATA, MODE_STORAGE

    lovelace = hass.data.get(LOVELACE_DATA)
    mode = getattr(lovelace, "resource_mode", None)
    if mode is None:
        mode = getattr(lovelace, "mode", None)
    return getattr(lovelace, "resources", None) if mode == MODE_STORAGE else None


def _card_resource_url(path: str = CARD_RESOURCE_PATH) -> str:
    """Versioned module URL — the ``?v=`` query busts browser caches."""
    return f"{path}?v={VERSION}"


async def _async_converge_card_resource(
    hass: HomeAssistant, path: str = CARD_RESOURCE_PATH
) -> None:
    """Create or update one Lovelace card resource so the dashboard loads it.

    Converges to exactly one versioned resource for ``path``: adopts (and
    dedupes) any existing copy of ours — unversioned, stale-version, or
    duplicated — updating it in place, and never touches foreign-host
    resources. Best effort: a failure logs the manual remedy and never breaks
    setup.
    """
    resources = _storage_resources(hass)
    if resources is None:
        _LOGGER.warning(
            "Card resource registration skipped (Lovelace storage mode "
            "unavailable). Add it manually under Settings > Dashboards > "
            "Resources: %s",
            path,
        )
        return
    desired = _card_resource_url(path)
    try:
        await resources.async_get_info()
        items = [item for item in resources.async_items()]
        ours = [item for item in items
                if _ours(hass, item.get("url") or "", paths=[path])]
        keep = next((item for item in ours if item.get("url") == desired), None)
        if keep is None:
            keep = ours[0] if ours else None
        if keep is None:
            await resources.async_create_item({"res_type": "module", "url": desired})
            _LOGGER.info("Registered card resource %s", desired)
            return
        if keep.get("url") != desired or keep.get("type") != "module":
            await resources.async_update_item(
                keep["id"], {"res_type": "module", "url": desired}
            )
        for item in ours:
            if item["id"] != keep["id"]:
                await resources.async_delete_item(item["id"])
        _LOGGER.info("Converged card resource to %s", desired)
    except Exception:  # noqa: BLE001 - registration is best effort
        _LOGGER.exception(
            "Could not register the card resource; add it manually under "
            "Settings > Dashboards > Resources: %s",
            desired,
        )


async def _async_converge_all_card_resources(hass: HomeAssistant) -> None:
    """Converge every card resource this integration owns (main + chat panel)."""
    for path in CARD_RESOURCE_PATHS:
        await _async_converge_card_resource(hass, path)


async def _async_ensure_card_resource(hass: HomeAssistant) -> None:
    """Serialise the startup task and the config-entry repair of the resource."""
    async with hass.data.setdefault(_RESOURCE_LOCK, asyncio.Lock()):
        await _async_converge_all_card_resources(hass)


def _async_schedule_resource_registration(hass: HomeAssistant) -> None:
    """Converge the card resource once the Lovelace collection is ready.

    A one-shot check raced Lovelace's own setup: our entry can be set up
    first on a cold start, the resource would then never register, and nothing
    errored. Run a bounded background retry instead — poll for the dependency,
    break early when the core is already running without it (a minimal test
    core: it will never appear), then converge under the lock unless an
    uninstall removed the entry in the meantime.
    """
    from homeassistant.components.lovelace.const import LOVELACE_DATA

    async def _ensure_when_ready() -> None:
        for _ in range(10):
            lovelace = hass.data.get(LOVELACE_DATA)
            if lovelace is not None and getattr(lovelace, "resources", None) is not None:
                break
            if hass.state is CoreState.running:
                break
            await asyncio.sleep(0.5)
        async with hass.data.setdefault(_RESOURCE_LOCK, asyncio.Lock()):
            if not hass.data.get(_RESOURCE_REMOVED):
                await _async_converge_all_card_resources(hass)

    hass.async_create_task(_ensure_when_ready())


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the shared card resource once the entry is uninstalled.

    Mirrors the service-residue discipline: the resource is shared by every
    entry of the domain, so it only goes away with the last one. The removed
    flag stops a still-pending startup task from re-adding it moments later;
    a warm reinstall re-registers through the entry-setup repair.
    """
    async with hass.data.setdefault(_RESOURCE_LOCK, asyncio.Lock()):
        if any(
            other.entry_id != entry.entry_id
            for other in hass.config_entries.async_entries(DOMAIN)
        ):
            return
        hass.data[_RESOURCE_REMOVED] = True
        resources = _storage_resources(hass)
        if resources is None:
            return
        await resources.async_get_info()
        for item in list(resources.async_items()):
            if _ours(hass, item.get("url") or ""):
                await resources.async_delete_item(item["id"])


# ---------------------------------------------------------- rate limiting


def _rate_limit_error(
    hass: HomeAssistant, opts: dict, limiter_name: str, *keys: str
) -> "HomeAssistantError | None":
    """Sliding-window abuse control for the write paths (DESIGN.md §12 P2).

    Returns None when allowed, otherwise a HomeAssistantError carrying the
    retry hint. ``limit <= 0`` disables limiting. Each key is checked with its
    own window; a denial records nothing. Callers pass the specific key first
    and the global key last so the more specific budget is consumed first.
    """
    limiter = (
        hass.data.get(DOMAIN, {}).get("rate_limiters", {}).get(limiter_name)
    )
    if limiter is None:
        return None
    limit = int(opts.get("rate_limit_per_min", RATE_LIMIT_PER_MIN_DEFAULT))
    if limit <= 0:
        return None
    now = time.monotonic()
    for key in keys:
        if not limiter.allow(key, now, limit):
            retry = max(1.0, limiter.retry_after(key, now))
            return HomeAssistantError(
                f"已達寫入速率上限（{limit} 次/分鐘，{key}），"
                f"請於 {retry:.0f} 秒後重試"
            )
    return None


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})
    store = FeedStore(hass)
    await store.async_load()
    hass.data[DOMAIN]["store"] = store
    # Write-path rate limiters (DESIGN.md §12 P2): one per service family so
    # a post_message storm cannot exhaust the request_ai budget and vice versa.
    hass.data[DOMAIN]["rate_limiters"] = {
        "post": SlidingWindowLimiter(),
        "request": SlidingWindowLimiter(),
    }

    # --- 服務先註冊（防禦性重註冊，v0.3.5 reload bug 修復） ---
    # async_unload_entry 會移除六支服務；entry reload（options flow）時若後續
    # 設定步驟（如下方 static paths）拋錯，服務就會永久消失（WS 指令因 unload
    # 永不註銷而存活、狀態仍顯示 loaded——§七 bugs-1 的現象）。先註冊服務，
    # 確保寫入路徑在任何 reload 後都存活。
    _register_services(hass)

    # --- static assets + global notify module (decision: browser-level layer) ---
    # Proven 2026.12 API: async_register_static_paths + StaticPathConfig.
    # 容錯（v0.3.5）：entry reload 時 static path 已註冊過，aiohttp 重複加同一
    # 條路由可能拋錯——過去這會中斷 setup_entry、使服務來不及重註冊。捕捉並
    # 繼續：原本的註冊仍提供靜態資源，不該因它拖垮整個 entry 設定。
    from homeassistant.components.http import StaticPathConfig

    try:
        await hass.http.async_register_static_paths([
            StaticPathConfig(
                STATIC_URL_PATH,
                str(Path(__file__).parent / "www"),
                cache_headers=False,
            )
        ])
    except Exception:  # noqa: BLE001
        _LOGGER.warning(
            "static path registration failed (already registered on reload?) — "
            "continuing; assets served from the existing registration",
            exc_info=True,
        )
    module_url = f"{STATIC_URL_PATH}/{NOTIFY_MODULE}?v={VERSION}"
    try:
        from homeassistant.components import frontend

        frontend.add_extra_js_url(hass, module_url)
    except Exception:  # noqa: BLE001
        _LOGGER.exception("add_extra_js_url failed (notify module won't load)")
    hass.data[DOMAIN]["module_url"] = module_url

    # --- Lovelace card resource (v0.2.0, storage mode only) ---
    # Bounded background retry: Lovelace may set up after this component.
    # A fresh (re)install supersedes any stale removal flag from a previous
    # uninstall, so the scheduled convergence is not blocked by it.
    hass.data.pop(_RESOURCE_REMOVED, None)
    _async_schedule_resource_registration(hass)

    # --- websocket API ---
    ws_api.async_setup(hass)

    # --- platforms ---
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_on_options_update))

    # --- maintenance: TTL expiry + ring buffer, once now then periodic ---
    async def _maintenance_loop() -> None:
        while True:
            try:
                await asyncio.sleep(PRUNE_INTERVAL_SEC)
                # Opportunistic rate-limiter housekeeping: drop keys whose
                # window emptied so a long-running core does not accumulate
                # per-source deques (bounded by the prune, not by traffic).
                for lim in hass.data.get(DOMAIN, {}).get("rate_limiters", {}).values():
                    lim.prune(time.monotonic())
                expired = store.maintenance()
                for it in expired:
                    await dismiss_notification(hass, it)
                    fire_item_event(hass, "expired", it, store)
                if expired:
                    await store.async_save()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                _LOGGER.warning("feed maintenance failed", exc_info=True)

    # HA 2026.12：以 entry.async_create_background_task 把維護任務綁進 entry
    # 生命週期——核心在 unload 時自動取消並等待。不可改回
    # hass.async_create_background_task + async_on_unload(task.cancel)：
    # task.cancel() 回傳布林 True，核心把 on_unload 回呼的真值回傳當作協程
    # 排程（"a coroutine was expected, got True"），entry 會卡在 failed_unload。
    entry.async_create_background_task(
        hass, _maintenance_loop(), f"{DOMAIN}_maintenance"
    )
    expired = store.maintenance()
    for it in expired:
        await dismiss_notification(hass, it)
    if expired:
        await store.async_save()

    _LOGGER.info("UNiNUS AI Feed %s loaded (%d items)", VERSION, len(store.items))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        url = hass.data.get(DOMAIN, {}).get("module_url")
        if url:
            try:
                from homeassistant.components import frontend

                frontend.remove_extra_js_url(hass, url)
            except Exception:  # noqa: BLE001
                pass
        for svc in (SVC_POST_MESSAGE, SVC_ACKNOWLEDGE, SVC_SNOOZE,
                    SVC_RESTORE, SVC_CLEAR, SVC_REQUEST_AI):
            hass.services.async_remove(DOMAIN, svc)
        hass.data.pop(DOMAIN, None)
    return ok


async def _on_options_update(hass: HomeAssistant, entry: ConfigEntry) -> None:
    _LOGGER.debug("options updated; reloading entry")
    await hass.config_entries.async_reload(entry.entry_id)


# ---------------------------------------------------------------- services

def _detail(item: dict) -> dict:
    return {
        "body_md": item.get("body_md", ""),
        "history": (item.get("history") or [])[-CAP_HISTORY:],
    }


def _validate_report_target(store: FeedStore, req_id: str) -> dict:
    """v0.3.0：驗證 post_message 的回報結案目標。

    請求需存在、型別為 request、狀態為 queued／processing；
    否則拋 HomeAssistantError（避免為無效請求產生回報訊息）。
    """
    req = store.get(req_id)
    if req is None or req.get("type") != "request":
        raise HomeAssistantError(f"找不到請求 {req_id}")
    if req.get("status") not in ("queued", "processing"):
        raise HomeAssistantError(
            f"請求 {req_id} 已結案（{req.get('status')}），無法重複回報")
    return req


def _make_post(hass: HomeAssistant):
    async def handle(call: ServiceCall) -> dict:
        store: FeedStore = get_store(hass)
        opts = get_options(hass)
        allowlist = get_allowlist(opts)
        data = dict(call.data)
        src = data.pop("source", "agent")
        req_id = data.pop("request_id", None)
        # Rate limit first (before validation/persistence work): per-source key
        # plus a global key so rotating source names cannot bypass the budget.
        err = _rate_limit_error(
            hass, opts, "post", f"post:{str(src)[:64]}", "post:__global__"
        )
        if err is not None:
            raise err
        # v0.3.0：回報結案目標先驗證（在寫入訊息之前）
        if req_id:
            _validate_report_target(store, str(req_id))
        data["source"] = {"kind": src if src in ("agent", "cron", "automation", "manual") else "manual",
                          "name": src}
        try:
            normalized = normalize_message(data, allowlist)
        except ValidationError as exc:
            raise HomeAssistantError(f"post_message 內容未通過驗證：{exc}") from exc
        # v0.11.0 多農場綁定：farm 參數先驗證（寫入前；無效農場即報錯）
        farm_ref = str(data.get("farm") or "").strip()
        farm = resolve_farm(hass, farm_ref) if farm_ref else None
        if farm_ref and farm is None:
            raise HomeAssistantError(f"找不到農場：{farm_ref}")
        now = dt_util.now()
        item, created = store.upsert_message(normalized, now)
        if farm is not None:
            item["farm_id"] = farm["farm_id"]
        # v0.3.0：agent 回報結案——請求標為 done 並連結結果訊息
        closed_req = None
        if req_id:
            closed_req = store.set_request_status(
                str(req_id), "done", f"結果已回報：{item['title'][:80]}", now)
            if closed_req is not None:
                closed_req["result_item_id"] = item["id"]
        await store.async_save()
        fire_item_event(hass, "posted" if created else "updated", item, store, _detail(item))
        if closed_req is not None:
            fire_item_event(hass, "request_status", closed_req, store)
        if created:
            await ensure_persistent_notification(hass, item, opts)
            await mirror_to_notification_center(hass, item, opts)
        _LOGGER.info("feed %s [%s] %s", "posted" if created else "updated(dedupe)",
                     item["severity"], item["title"][:80])
        return {"item_id": item["id"], "created": created,
                "closed_request_id": str(req_id) if closed_req is not None else None}
    return handle


def _make_ack(hass: HomeAssistant):
    async def handle(call: ServiceCall) -> dict:
        store: FeedStore = get_store(hass)
        now = dt_util.now()
        actor = await actor_name(hass, call.context)
        acked = []
        if call.data.get("all_active"):
            for it in list(store.items.values()):
                if it.get("type") != "request" and it.get("status") == "active":
                    store.acknowledge(it["id"], actor, now)
                    acked.append(it)
        elif call.data.get("item_id"):
            it = store.acknowledge(call.data["item_id"], actor, now)
            if it is None:
                raise HomeAssistantError("找不到可已知悉的項目（可能已結案）")
            acked.append(it)
        elif call.data.get("dedupe_key"):
            target = store.find_by_dedupe(call.data["dedupe_key"])
            if target is None:
                raise HomeAssistantError("dedupe_key 沒有對應的 active 項目")
            acked.append(store.acknowledge(target["id"], actor, now))
        else:
            raise HomeAssistantError("需指定 item_id、dedupe_key 或 all_active")
        for it in acked:
            await dismiss_notification(hass, it)
            fire_item_event(hass, "acknowledged", it, store)
        await store.async_save()
        return {"acknowledged": [i["id"] for i in acked]}
    return handle


def _make_snooze(hass: HomeAssistant):
    async def handle(call: ServiceCall) -> dict:
        store: FeedStore = get_store(hass)
        opts = get_options(hass)
        hours = int(call.data.get("hours") or opts.get("snooze_default_hours") or 1)
        now = dt_util.now()
        actor = await actor_name(hass, call.context)
        it = store.snooze(call.data["item_id"], hours, actor, now)
        if it is None:
            raise HomeAssistantError("找不到可延後的項目")
        await store.async_save()
        fire_item_event(hass, "snoozed", it, store)
        return {"item_id": it["id"], "snoozed_until": it.get("snoozed_until")}
    return handle


def _make_restore(hass: HomeAssistant):
    async def handle(call: ServiceCall) -> dict:
        store: FeedStore = get_store(hass)
        now = dt_util.now()
        actor = await actor_name(hass, call.context)
        it = store.restore(call.data["item_id"], actor, now)
        if it is None:
            raise HomeAssistantError("只有已知悉的項目可以還原")
        await store.async_save()
        fire_item_event(hass, "restored", it, store)
        return {"item_id": it["id"]}
    return handle


def _make_clear(hass: HomeAssistant):
    async def handle(call: ServiceCall) -> dict:
        store: FeedStore = get_store(hass)
        actor = await actor_name(hass, call.context)
        cleared = store.clear(
            item_id=call.data.get("item_id"),
            all_acknowledged=bool(call.data.get("all_acknowledged")),
            actor=actor,
        )
        if not cleared:
            raise HomeAssistantError("沒有可清除的項目")
        for it in cleared:
            await dismiss_notification(hass, it)
            fire_item_event(hass, "cleared", it, store)
        await store.async_save()
        return {"cleared": [i["id"] for i in cleared]}
    return handle


def _delivery_timed_out(text: str) -> bool:
    """判斷 hermes_post 錯誤文字是否為逾時（v0.3.6 選項 C）。

    hermes_post 錯誤回傳格式為「{例外型別名}: {訊息}」；逾時型別名
    （TimeoutError／ServerTimeoutError／ConnectionTimeoutError／SocketTimeoutError）
    都含「Timeout」。只檢查型別名部分（第一個冒號之前），避免訊息內文恰好
    出現 timeout 字樣被誤判。
    """
    return "Timeout" in text.split(":", 1)[0]


def _make_request(hass: HomeAssistant):
    async def handle(call: ServiceCall) -> dict:
        store: FeedStore = get_store(hass)
        opts = get_options(hass)
        prompt = str(call.data["prompt"]).strip()
        if not prompt:
            raise HomeAssistantError("prompt 不可為空")
        if len(prompt) > CAP_PROMPT:
            raise HomeAssistantError(f"prompt 過長（上限 {CAP_PROMPT}）")
        # Rate limit (separate budget from post_message): per-actor key plus a
        # global key, so a stuck automation loop cannot exhaust the feed.
        actor_pre = await actor_name(hass, call.context)
        err = _rate_limit_error(
            hass, opts, "request", f"request:{actor_pre[:64]}", "request:__global__"
        )
        if err is not None:
            raise err
        item_id = call.data.get("item_id")
        linked = store.get(item_id) if item_id else None
        now = dt_util.now()
        actor = await actor_name(hass, call.context)
        req = store.create_request(prompt, item_id, str(call.data["title"]), now)
        # v0.11.0 多農場綁定：請求跟隨連結項目的農場
        if linked is not None and linked.get("farm_id"):
            req["farm_id"] = linked["farm_id"]
        store.add_history(req["id"], actor, f"request_ai 建立（{actor}）")
        if linked is not None:
            store.add_history(linked["id"], actor, f"收到指示：{prompt[:120]}")
        await store.async_save()
        fire_item_event(hass, "request_queued", req, store, {"prompt": prompt})

        async def _deliver() -> None:
            if not opts.get("hermes_base_url"):
                store.set_request_status(req["id"], "queued",
                                         "未設定 hermes_base_url：等待 agent 輪詢或手動處理")
                await store.async_save()
                fire_item_event(hass, "request_status", req, store)
                return
            bundle = build_context_bundle(hass, linked, "") if linked else ""
            parts = [f"request_id: {req['id']}"]
            if linked is not None and linked.get("dedupe_key"):
                parts.append(f"dedupe_key: {linked['dedupe_key']}")
            if bundle:
                parts.append("【上下文】\n" + bundle)
            parts.append("【請求】\n" + prompt)
            ok, text = await hermes_post(
                hass,
                [{"role": "system",
                  "content": AGENT_TASK_SYSTEM_PROMPT + propose_only_directive(opts)},
                 {"role": "user", "content": "\n\n".join(parts)}],
            )
            # v0.3.3：agent 可能在送達呼叫同期間就已回報（post_message 先於
            # HTTP 回應返回）——終態（done）不可被送達結果覆寫。
            cur = store.get(req["id"])
            already_done = cur is not None and cur.get("status") == "done"
            if ok:
                if not already_done and cur is not None and cur.get("status") == "queued":
                    store.set_request_status(req["id"], "processing",
                                             "已送達 agent（HTTP 200），等待結果回報")
            elif not already_done:
                if _delivery_timed_out(text):
                    # v0.3.6 選項 C：逾時≠失敗——add-on 冷啟動可能 120s 內沒回，
                    # 但 server 端其實還在處理、之後會回報。不標 failed、維持
                    # processing；agent 若回報，post_message 正常結案（v0.3.3 已防終態覆寫）。
                    store.set_request_status(req["id"], "processing",
                                             f"送達逾時（agent 可能仍在處理，回報時結案）：{text[:160]}")
                else:
                    store.set_request_status(req["id"], "failed", f"送達失敗：{text[:200]}")
            await store.async_save()
            fire_item_event(hass, "request_status", req, store)

        hass.async_create_background_task(_deliver(), f"{DOMAIN}_deliver_{req['id']}")
        return {"request_id": req["id"], "status": "queued"}
    return handle


def _register_services(hass: HomeAssistant) -> None:
    """註冊六支服務（單一寫入路徑；agent＋automation＋手動共用）。

    v0.3.2（DESIGN.md §15 後續功課）：全部宣告
    `supports_response=SupportsResponse.OPTIONAL`——REST
    `?return_response=true`（需 blocking）與等效呼叫端可取得 handler 回傳的
    dict（post_message 的 item_id／created／closed_request_id、acknowledge 的
    acknowledged 清單、request_ai 的 request_id 等），供程式化呼叫端閉環使用。
    選 OPTIONAL 而非 ONLY：未要求回傳的呼叫（automation／卡片／WS）維持
    fire-and-forget 行為不變，現有呼叫端零影響。
    """
    specs = (
        (SVC_POST_MESSAGE, _make_post(hass), SVC_POST_SCHEMA),
        (SVC_ACKNOWLEDGE, _make_ack(hass), SVC_ACK_SCHEMA),
        (SVC_SNOOZE, _make_snooze(hass), SVC_SNOOZE_SCHEMA),
        (SVC_RESTORE, _make_restore(hass), SVC_RESTORE_SCHEMA),
        (SVC_CLEAR, _make_clear(hass), SVC_CLEAR_SCHEMA),
        (SVC_REQUEST_AI, _make_request(hass), SVC_REQUEST_SCHEMA),
    )
    for name, func, schema in specs:
        hass.services.async_register(
            DOMAIN,
            name,
            func,
            schema=schema,
            supports_response=SupportsResponse.OPTIONAL,
        )