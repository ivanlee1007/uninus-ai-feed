"""The UNiNUS AI Feed integration.

Layers 2+3 of the design (docs/DESIGN.md): persistent AI diagnostic feed with
services, websocket API, entities, bell-layer notifications, and the global
notify module registered through frontend.add_extra_js_url.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from . import api as ws_api
from .const import (
    CAP_HISTORY,
    CAP_PROMPT,
    CATEGORIES,
    DOMAIN,
    PRUNE_INTERVAL_SEC,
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
from .runtime import (
    AGENT_TASK_SYSTEM_PROMPT,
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
)
from .storage import FeedStore
from .validation import ValidationError, normalize_message

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]

CONFIG_SCHEMA = vol.Schema(
    {
        vol.Optional("hermes_base_url"): str,
        vol.Optional("hermes_api_key"): str,
        vol.Optional("hermes_model"): str,
        vol.Optional("hermes_verify_ssl"): bool,
        vol.Optional("hermes_webapp_url"): str,
        vol.Optional("farm_context"): str,
        vol.Optional("popup_critical"): vol.In(("dialog", "toast", "off")),
        vol.Optional("popup_warning"): vol.In(("dialog", "toast", "off")),
        vol.Optional("popup_info"): vol.In(("dialog", "toast", "off")),
        vol.Optional("reopen_on_load"): bool,
        vol.Optional("device_allowlist"): str,
        vol.Optional("mirror_enabled"): bool,
        vol.Optional("ttl_hours"): vol.All(vol.Coerce(float), vol.Range(min=1, max=720)),
        vol.Optional("snooze_default_hours"): vol.All(vol.Coerce(int), vol.In((1, 2, 8))),
    }
)

SVC_POST_SCHEMA = vol.Schema(
    {
        vol.Required("title"): str,
        vol.Optional("severity", default="info"): vol.In(SEVERITIES),
        vol.Optional("category", default="system"): vol.In(CATEGORIES),
        vol.Optional("body_md", default=""): str,
        vol.Optional("entity_refs", default=[]): [str],
        vol.Optional("dedupe_key"): str,
        vol.Optional("ttl_hours"): vol.All(vol.Coerce(float), vol.Range(min=0.01, max=720)),
        vol.Optional("actions", default=[]): [dict],
        vol.Optional("source", default="agent"): str,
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


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})
    store = FeedStore(hass)
    await store.async_load()
    hass.data[DOMAIN]["store"] = store

    # --- static assets + global notify module (decision: browser-level layer) ---
    # Proven 2026.12 API: async_register_static_paths + StaticPathConfig.
    from homeassistant.components.http import StaticPathConfig

    await hass.http.async_register_static_paths([
        StaticPathConfig(
            STATIC_URL_PATH,
            str(Path(__file__).parent / "www"),
            cache_headers=False,
        )
    ])
    module_url = f"{STATIC_URL_PATH}/{NOTIFY_MODULE}?v={VERSION}"
    try:
        from homeassistant.components import frontend

        frontend.add_extra_js_url(hass, module_url)
    except Exception:  # noqa: BLE001
        _LOGGER.exception("add_extra_js_url failed (notify module won't load)")
    hass.data[DOMAIN]["module_url"] = module_url

    # --- services (single write path; agent + automation + manual all use these) ---
    hass.services.async_register(DOMAIN, SVC_POST_MESSAGE, _make_post(hass), schema=SVC_POST_SCHEMA)
    hass.services.async_register(DOMAIN, SVC_ACKNOWLEDGE, _make_ack(hass), schema=SVC_ACK_SCHEMA)
    hass.services.async_register(DOMAIN, SVC_SNOOZE, _make_snooze(hass), schema=SVC_SNOOZE_SCHEMA)
    hass.services.async_register(DOMAIN, SVC_RESTORE, _make_restore(hass), schema=SVC_RESTORE_SCHEMA)
    hass.services.async_register(DOMAIN, SVC_CLEAR, _make_clear(hass), schema=SVC_CLEAR_SCHEMA)
    hass.services.async_register(DOMAIN, SVC_REQUEST_AI, _make_request(hass), schema=SVC_REQUEST_SCHEMA)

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

    task = hass.async_create_background_task(_maintenance_loop(), f"{DOMAIN}_maintenance")
    entry.async_on_unload(task.cancel)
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


def _make_post(hass: HomeAssistant):
    async def handle(call: ServiceCall) -> dict:
        store: FeedStore = get_store(hass)
        opts = get_options(hass)
        allowlist = get_allowlist(opts)
        data = dict(call.data)
        src = data.pop("source", "agent")
        data["source"] = {"kind": src if src in ("agent", "cron", "automation", "manual") else "manual",
                          "name": src}
        try:
            normalized = normalize_message(data, allowlist)
        except ValidationError as exc:
            raise HomeAssistantError(f"post_message 內容未通過驗證：{exc}") from exc
        now = dt_util.now()
        item, created = store.upsert_message(normalized, now)
        await store.async_save()
        fire_item_event(hass, "posted" if created else "updated", item, store, _detail(item))
        if created:
            await ensure_persistent_notification(hass, item, opts)
            await mirror_to_notification_center(hass, item, opts)
        _LOGGER.info("feed %s [%s] %s", "posted" if created else "updated(dedupe)",
                     item["severity"], item["title"][:80])
        return {"item_id": item["id"], "created": created}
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


def _make_request(hass: HomeAssistant):
    async def handle(call: ServiceCall) -> dict:
        store: FeedStore = get_store(hass)
        opts = get_options(hass)
        prompt = str(call.data["prompt"]).strip()
        if not prompt:
            raise HomeAssistantError("prompt 不可為空")
        if len(prompt) > CAP_PROMPT:
            raise HomeAssistantError(f"prompt 過長（上限 {CAP_PROMPT}）")
        item_id = call.data.get("item_id")
        linked = store.get(item_id) if item_id else None
        now = dt_util.now()
        actor = await actor_name(hass, call.context)
        req = store.create_request(prompt, item_id, str(call.data["title"]), now)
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
                [{"role": "system", "content": AGENT_TASK_SYSTEM_PROMPT},
                 {"role": "user", "content": "\n\n".join(parts)}],
            )
            if ok:
                store.set_request_status(req["id"], "processing", "已送達 agent（HTTP 200），等待結果回報")
            else:
                store.set_request_status(req["id"], "failed", f"送達失敗：{text[:200]}")
            await store.async_save()
            fire_item_event(hass, "request_status", req, store)

        hass.async_create_background_task(_deliver(), f"{DOMAIN}_deliver_{req['id']}")
        return {"request_id": req["id"], "status": "queued"}
    return handle