"""Websocket API: list / snapshot / execute_action / start_chat.

execute_action is the ONLY server-side path for AI-proposed actuation:
admin check from the WS user context, fresh allowlist re-validation,
target membership re-check against the item's entity_refs, entity existence
check, then the service call — every press is logged to the item history.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    WS_EXECUTE_ACTION,
    WS_LIST,
    WS_SNAPSHOT,
    WS_START_CHAT,
)
from .runtime import (
    build_context_bundle,
    fire_item_event,
    get_options,
    get_store,
    get_allowlist,
    hermes_post,
)
from .validation import service_allowed

_LOGGER = logging.getLogger(__name__)

LIST_SCHEMA = {
    vol.Optional("severity"): str,
    vol.Optional("category"): str,
    vol.Optional("status"): str,
    vol.Optional("limit", default=50): vol.All(vol.Coerce(int), vol.Range(min=1, max=200)),
    vol.Optional("include_requests", default=False): bool,
}


async def _user_is_admin(hass: HomeAssistant, msg: dict) -> bool:
    ctx = msg.get("context") or {}
    uid = ctx.get("user_id")
    if not uid:
        return False
    try:
        user = await hass.auth.async_get_user(uid)
    except Exception:  # noqa: BLE001
        return False
    return bool(user and user.is_admin)


async def _actor(hass: HomeAssistant, msg: dict) -> str:
    from .runtime import actor_name
    return await actor_name(hass, msg.get("context"))


@callback
def async_setup(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_list)
    websocket_api.async_register_command(hass, ws_snapshot)
    websocket_api.async_register_command(hass, ws_execute_action)
    websocket_api.async_register_command(hass, ws_start_chat)


@websocket_api.websocket_command({vol.Required("type"): WS_LIST, **LIST_SCHEMA})
@websocket_api.async_response
async def ws_list(hass: HomeAssistant, msg: dict) -> None:
    store = get_store(hass)
    items = store.list_items(
        severity=msg.get("severity"),
        category=msg.get("category"),
        status=msg.get("status"),
        include_requests=msg.get("include_requests", False),
        limit=msg.get("limit", 50),
    )
    opts = get_options(hass)
    websocket_api.result_message(msg["id"], {
        "items": [_full(store, i) for i in items],
        "counts": store.counts(),
        "policy": {
            "popup_critical": opts["popup_critical"],
            "popup_warning": opts["popup_warning"],
            "popup_info": opts["popup_info"],
            "reopen_on_load": opts["reopen_on_load"],
        },
        "is_admin": await _user_is_admin(hass, msg),
        "server_time": dt_util.utcnow().isoformat(),
    })


@websocket_api.websocket_command({vol.Required("type"): WS_SNAPSHOT})
@websocket_api.async_response
async def ws_snapshot(hass: HomeAssistant, msg: dict) -> None:
    """Small payload for the global notify module at page start (J=off:
    no auto-popup on load — this only feeds badge/dialog state if needed)."""
    store = get_store(hass)
    opts = get_options(hass)
    live = [i for i in store.list_items(limit=100) if i.get("status") in ("active", "snoozed")]
    websocket_api.result_message(msg["id"], {
        "counts": store.counts(),
        "open_criticals": [store.summarize(i) for i in live if i.get("severity") == "critical"],
        "recent": [store.summarize(i) for i in live[:10]],
        "policy": {
            "popup_critical": opts["popup_critical"],
            "popup_warning": opts["popup_warning"],
            "popup_info": opts["popup_info"],
            "reopen_on_load": opts["reopen_on_load"],
        },
        "is_admin": await _user_is_admin(hass, msg),
        "hermes_webapp_url": opts.get("hermes_webapp_url") or "",
    })


@websocket_api.websocket_command({
    vol.Required("type"): WS_EXECUTE_ACTION,
    vol.Required("item_id"): str,
    vol.Required("action_id"): str,
})
@websocket_api.async_response
async def ws_execute_action(hass: HomeAssistant, msg: dict) -> None:
    if not await _user_is_admin(hass, msg):
        websocket_api.result_error(msg["id"], "管理員限定：只有管理員可執行設備控制動作")
        return
    store = get_store(hass)
    item = store.get(msg["item_id"])
    if not item or item.get("type") == "request":
        websocket_api.result_error(msg["id"], "找不到項目")
        return
    if item.get("status") not in ("active", "snoozed"):
        websocket_api.result_error(msg["id"], "項目已結案，動作失效")
        return
    action = next((a for a in item.get("actions") or [] if a.get("id") == msg["action_id"]), None)
    if not action or action.get("kind") != "actuate":
        websocket_api.result_error(msg["id"], "動作不存在或不可執行")
        return
    # Fresh re-validation at press time (decision H safety model).
    opts = get_options(hass)
    allowlist = get_allowlist(opts)
    service = action.get("service", "")
    target = action.get("target", "")
    if not service_allowed(service, allowlist):
        websocket_api.result_error(msg["id"], f"服務 {service} 不在白名單，已拒絕")
        return
    if target not in (item.get("entity_refs") or []):
        websocket_api.result_error(msg["id"], "目標不在本訊息的 entity_refs，已拒絕")
        return
    if hass.states.get(target) is None:
        websocket_api.result_error(msg["id"], f".entity {target} 不存在，已拒絕")
        return
    try:
        domain, svc = service.split(".", 1)
        await hass.services.async_call(domain, svc, {"entity_id": target}, blocking=True)
    except Exception as exc:  # noqa: BLE001
        store.add_history(item["id"], await _actor(hass, msg),
                          f"執行「{action.get('label')}」失敗：{exc}")
        await store.async_save()
        websocket_api.result_error(msg["id"], f"執行失敗：{exc}")
        return
    actor = await _actor(hass, msg)
    store.add_history(item["id"], actor, f"確認「{action.get('label')}」→ 呼叫 {service}({target}) 成功")
    await store.async_save()
    fire_item_event(hass, "action_executed", item, store)
    websocket_api.result_message(msg["id"], {"ok": True, "service": service, "target": target})


@websocket_api.websocket_command({
    vol.Required("type"): WS_START_CHAT,
    vol.Required("item_id"): str,
    vol.Optional("draft", default=""): str,
})
@websocket_api.async_response
async def ws_start_chat(hass: HomeAssistant, msg: dict) -> None:
    """帶入 AI 對話 (decision L hybrid): build context bundle, seed a new
    Hermes session when configured, hand back session id + webapp url."""
    store = get_store(hass)
    item = store.get(msg["item_id"])
    if not item:
        websocket_api.result_error(msg["id"], "找不到項目")
        return
    bundle = build_context_bundle(hass, item, msg.get("draft", ""))
    session_id = "uninus-" + uuid.uuid4().hex[:12]
    opts = get_options(hass)
    seeded = False
    detail = ""
    if opts.get("hermes_base_url"):
        ok, text = await hermes_post(
            hass,
            [
                {"role": "system", "content": "你是 UNiNUS 農場助理。以下上下文由 AI 診斷 feed 帶入，"
                                              "請以多輪對話方式與使用者討論處置方案；需要查證時使用 HA 工具。"},
                {"role": "user", "content": bundle},
            ],
            session_id=session_id,
        )
        seeded = ok
        detail = "" if ok else f"（Hermes 前置寫入失敗：{text[:120]}）"
    store.add_history(item["id"], await _actor(hass, msg),
                      f"帶入 AI 對話：{session_id}{detail}")
    await store.async_save()
    fire_item_event(hass, "chat_started", item, store)
    websocket_api.result_message(msg["id"], {
        "session_id": session_id,
        "webapp_url": opts.get("hermes_webapp_url") or "",
        "context_md": bundle,
        "seeded": seeded,
        "detail": detail,
    })


def _full(store, item: dict) -> dict:
    s = store.summarize(item)
    s["body_md"] = item.get("body_md", "")
    s["history"] = (item.get("history") or [])[-20:]
    s["created_at"] = item.get("created_at")
    s["update_count"] = item.get("update_count", 1)
    s["prompt"] = item.get("prompt")
    s["linked_item_id"] = item.get("linked_item_id")
    s["request_status"] = item.get("status") if item.get("type") == "request" else None
    return s