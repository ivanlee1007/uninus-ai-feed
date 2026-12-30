"""Websocket API: list / snapshot / execute_action / start_chat.

Pattern deliberately mirrors the proven uninus_device_monitor_center
snapshot_ws.py (HA 2026.12): websocket_api imported inside the setup
function, handlers decorated with @websocket_command + @async_response,
signature (hass, connection, msg), results via connection.send_result,
rejections via connection.send_error.

execute_action is the ONLY server-side path for AI-proposed actuation:
admin check from the WS user context, fresh allowlist re-validation,
target membership re-check against the item's entity_refs, entity
existence check, then the service call — every press is logged.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import (
    WS_EXECUTE_ACTION,
    WS_LIST,
    WS_SNAPSHOT,
    WS_START_CHAT,
    MARKDOWN_MODULE,
    STATIC_URL_PATH,
    VERSION,
)
from .runtime import (
    build_context_bundle,
    fire_item_event,
    get_allowlist,
    get_options,
    get_store,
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


def _connection_is_admin(connection: Any) -> bool:
    """Admin check straight off the authenticated connection's user object."""
    user = getattr(connection, "user", None)
    return bool(user and user.is_admin)


def _connection_actor(connection: Any) -> str:
    user = getattr(connection, "user", None)
    return getattr(user, "name", None) or "automation"


def _md_url() -> str:
    """Versioned URL of the shared Markdown module (card + notify import it)."""
    return f"{STATIC_URL_PATH}/{MARKDOWN_MODULE}?v={VERSION}"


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


@callback
def async_setup(hass: HomeAssistant) -> None:
    """Register all feed websocket commands (proven 2026.12 pattern)."""
    from homeassistant.components import websocket_api

    @websocket_api.websocket_command({vol.Required("type"): WS_LIST, **LIST_SCHEMA})
    @websocket_api.async_response
    async def ws_list(hass: Any, connection: Any, msg: dict) -> None:
        store = get_store(hass)
        items = store.list_items(
            severity=msg.get("severity"),
            category=msg.get("category"),
            status=msg.get("status"),
            include_requests=msg.get("include_requests", False),
            limit=msg.get("limit", 50),
        )
        opts = get_options(hass)
        connection.send_result(msg["id"], {
            "items": [_full(store, i) for i in items],
            "counts": store.counts(),
            "policy": {
                "popup_critical": opts["popup_critical"],
                "popup_warning": opts["popup_warning"],
                "popup_info": opts["popup_info"],
                "reopen_on_load": opts["reopen_on_load"],
            },
            "is_admin": _connection_is_admin(connection),
            "server_time": dt_util.utcnow().isoformat(),
            "md_url": _md_url(),
        })

    @websocket_api.websocket_command({vol.Required("type"): WS_SNAPSHOT})
    @websocket_api.async_response
    async def ws_snapshot(hass: Any, connection: Any, msg: dict) -> None:
        """Small payload for the global notify module (J=off: no auto-popup
        on load — this only feeds policy/admin state)."""
        store = get_store(hass)
        opts = get_options(hass)
        live = [i for i in store.list_items(limit=100) if i.get("status") in ("active", "snoozed")]
        connection.send_result(msg["id"], {
            "counts": store.counts(),
            "open_criticals": [store.summarize(i) for i in live if i.get("severity") == "critical"],
            "recent": [store.summarize(i) for i in live[:10]],
            "policy": {
                "popup_critical": opts["popup_critical"],
                "popup_warning": opts["popup_warning"],
                "popup_info": opts["popup_info"],
                "reopen_on_load": opts["reopen_on_load"],
            },
            "is_admin": _connection_is_admin(connection),
            "hermes_webapp_url": opts.get("hermes_webapp_url") or "",
            "md_url": _md_url(),
        })

    @websocket_api.websocket_command({
        vol.Required("type"): WS_EXECUTE_ACTION,
        vol.Required("item_id"): str,
        vol.Required("action_id"): str,
    })
    @websocket_api.async_response
    async def ws_execute_action(hass: Any, connection: Any, msg: dict) -> None:
        if not _connection_is_admin(connection):
            connection.send_error(msg["id"], "admin_required",
                                  "管理員限定：只有管理員可執行設備控制動作")
            return
        store = get_store(hass)
        item = store.get(msg["item_id"])
        if not item or item.get("type") == "request":
            connection.send_error(msg["id"], "not_found", "找不到項目")
            return
        if item.get("status") not in ("active", "snoozed"):
            connection.send_error(msg["id"], "closed", "項目已結案，動作失效")
            return
        action = next(
            (a for a in item.get("actions") or [] if a.get("id") == msg["action_id"]), None)
        if not action or action.get("kind") != "actuate":
            connection.send_error(msg["id"], "bad_action", "動作不存在或不可執行")
            return
        # Fresh re-validation at press time (decision H safety model).
        opts = get_options(hass)
        allowlist = get_allowlist(opts)
        service = action.get("service", "")
        target = action.get("target", "")
        if not service_allowed(service, allowlist):
            connection.send_error(msg["id"], "denied", f"服務 {service} 不在白名單，已拒絕")
            return
        if target not in (item.get("entity_refs") or []):
            connection.send_error(msg["id"], "denied", "目標不在本訊息的 entity_refs，已拒絕")
            return
        if hass.states.get(target) is None:
            connection.send_error(msg["id"], "no_entity", f"實體 {target} 不存在，已拒絕")
            return
        actor = _connection_actor(connection)
        try:
            domain, svc = service.split(".", 1)
            await hass.services.async_call(domain, svc, {"entity_id": target}, blocking=True)
        except Exception as exc:  # noqa: BLE001
            store.add_history(item["id"], actor, f"執行「{action.get('label')}」失敗：{exc}")
            await store.async_save()
            connection.send_error(msg["id"], "call_failed", f"執行失敗：{exc}")
            return
        store.add_history(item["id"], actor,
                          f"確認「{action.get('label')}」→ 呼叫 {service}({target}) 成功")
        await store.async_save()
        fire_item_event(hass, "action_executed", item, store)
        connection.send_result(msg["id"], {"ok": True, "service": service, "target": target})

    @websocket_api.websocket_command({
        vol.Required("type"): WS_START_CHAT,
        vol.Required("item_id"): str,
        vol.Optional("draft", default=""): str,
    })
    @websocket_api.async_response
    async def ws_start_chat(hass: Any, connection: Any, msg: dict) -> None:
        """帶入 AI 對話 (decision L hybrid): context bundle + new Hermes session."""
        store = get_store(hass)
        item = store.get(msg["item_id"])
        if not item:
            connection.send_error(msg["id"], "not_found", "找不到項目")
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
                    {"role": "system",
                     "content": "你是 UNiNUS 農場助理。以下上下文由 AI 診斷 feed 帶入，"
                                "請以多輪對話方式與使用者討論處置方案；需要查證時使用 HA 工具。"},
                    {"role": "user", "content": bundle},
                ],
                session_id=session_id,
            )
            seeded = ok
            detail = "" if ok else f"（Hermes 前置寫入失敗：{text[:120]}）"
        store.add_history(item["id"], _connection_actor(connection),
                          f"帶入 AI 對話：{session_id}{detail}")
        await store.async_save()
        fire_item_event(hass, "chat_started", item, store)
        connection.send_result(msg["id"], {
            "session_id": session_id,
            "webapp_url": opts.get("hermes_webapp_url") or "",
            "context_md": bundle,
            "seeded": seeded,
            "detail": detail,
        })

    websocket_api.async_register_command(hass, ws_list)
    websocket_api.async_register_command(hass, ws_snapshot)
    websocket_api.async_register_command(hass, ws_execute_action)
    websocket_api.async_register_command(hass, ws_start_chat)