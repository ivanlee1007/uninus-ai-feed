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
    DOMAIN,
    EVENT_CHAT_CHUNK,
    EVENT_CHAT_CREATED,
    EVENT_CHAT_DONE,
    PROPOSAL_TTL_HOURS_DEFAULT,
    WS_CHAT_CREATE,
    WS_CHAT_DELETE,
    WS_CHAT_LIST,
    WS_CHAT_RESOLVE_PROPOSAL,
    WS_CHAT_SEND,
    WS_EXECUTE_ACTION,
    WS_LIST,
    WS_SNAPSHOT,
    WS_START_CHAT,
    MARKDOWN_MODULE,
    STATIC_URL_PATH,
    VERSION,
)
from .runtime import (
    CHAT_SYSTEM_PROMPT,
    build_context_bundle,
    chat_system_prompt,
    expire_stale_proposals,
    farm_allowlist_for,
    fire_item_event,
    get_allowlist,
    get_farms,
    get_options,
    get_store,
    hermes_chat,
    hermes_chat_stream,
    hermes_post,
    dismiss_proposal_notify,
    notify_pending_proposals,
    proposal_notify_id,
    propose_only_directive,
    resolve_farm,
    sync_proposal_notify,
)
from .validation import extract_proposals, service_allowed

_LOGGER = logging.getLogger(__name__)

LIST_SCHEMA = {
    vol.Optional("severity"): str,
    vol.Optional("category"): str,
    vol.Optional("status"): str,
    vol.Optional("farm_id"): str,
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
            farm_id=msg.get("farm_id"),
        )
        opts = get_options(hass)
        connection.send_result(msg["id"], {
            "items": [_full(store, i) for i in items],
            "counts": store.counts(),
            "farms": get_farms(hass),
            "policy": {
                "popup_critical": opts["popup_critical"],
                "popup_warning": opts["popup_warning"],
                "popup_info": opts["popup_info"],
                "reopen_on_load": opts["reopen_on_load"],
            },
            "is_admin": _connection_is_admin(connection),
            "server_time": dt_util.utcnow().isoformat(),
            "md_url": _md_url(),
            "ai_chat_target": opts.get("ai_chat_target", "panel"),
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
            "ai_chat_target": opts.get("ai_chat_target", "panel"),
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
                                "請以多輪對話方式與使用者討論處置方案；需要查證時使用 HA 工具。"
                                + propose_only_directive(opts)},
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

    @websocket_api.websocket_command({vol.Required("type"): WS_CHAT_LIST})
    @websocket_api.async_response
    async def ws_chat_list(hass: Any, connection: Any, msg: dict) -> None:
        """AI 對話面板：session 清單（含訊息；v1 面板一次載入全部）。

        v0.10.0：先跑提議過期掃描（b）＋鈴鐺通知冪等同步（a：無 pending
        即 dismiss），並回傳 propose_only 旗標（面板副標）。
        """
        store = get_store(hass)
        opts = get_options(hass)
        ttl = opts.get("proposal_ttl_hours", PROPOSAL_TTL_HOURS_DEFAULT)
        try:
            ttl = int(ttl)
        except (TypeError, ValueError):
            ttl = PROPOSAL_TTL_HOURS_DEFAULT
        if expire_stale_proposals(store.chats, ttl):
            await store.async_save()
        chats = store.list_chats()
        await sync_proposal_notify(hass, chats)
        connection.send_result(msg["id"], {
            "chats": chats,
            "is_admin": _connection_is_admin(connection),
            "propose_only": bool(opts.get("propose_only_mode")),
            "farms": get_farms(hass),
        })

    @websocket_api.websocket_command({
        vol.Required("type"): WS_CHAT_CREATE,
        vol.Optional("title", default=""): str,
        vol.Optional("item_id"): str,
        vol.Optional("message", default=""): str,
        vol.Optional("farm_id"): str,
    })
    @websocket_api.async_response
    async def ws_chat_create(hass: Any, connection: Any, msg: dict) -> None:
        """建立新對話 session；可帶入 feed 項目上下文、或送第一則訊息前置寫入。"""
        store = get_store(hass)
        item_id = msg.get("item_id")
        item = store.get(item_id) if item_id else None
        if item_id and item is None:
            connection.send_error(msg["id"], "not_found", "找不到項目")
            return
        title = msg.get("title") or (item.get("title") if item else "") or "新對話"
        # v0.11.0 多農場綁定：明確 farm_id 參數優先、否則沿用項目的農場
        farm_ref = msg.get("farm_id") or (item.get("farm_id") if item else None)
        farm = resolve_farm(hass, farm_ref)
        farm_id = farm["farm_id"] if farm else None
        chat = store.create_chat(title, seeded_from=item_id if item else None,
                                 farm_id=farm_id)
        opts = get_options(hass)
        seeded = False
        detail = ""
        if opts.get("hermes_base_url"):
            first = msg.get("message", "").strip()
            if item is not None:
                bundle = build_context_bundle(hass, item, "")
                store.add_chat_message(chat["id"], "user", bundle)
                messages = [{"role": "system",
                             "content": chat_system_prompt(hass, farm_id)},
                            {"role": "user", "content": bundle}]
            elif first:
                store.add_chat_message(chat["id"], "user", first)
                messages = [{"role": "system",
                             "content": chat_system_prompt(hass, farm_id)},
                            {"role": "user", "content": first}]
            else:
                messages = []
            if messages:
                ok, content = await hermes_chat(hass, chat["id"], messages)
                seeded = ok
                if ok and content:
                    proposals, cleaned = extract_proposals(content)
                    for p in proposals:
                        store.add_chat_proposal(chat["id"], p["service"], p["target"],
                                                p["label"], p["reason"])
                    cleaned = cleaned.strip()
                    store.add_chat_message(chat["id"], "assistant",
                                           cleaned or "（設備操作提議見下方卡片）")
                elif not ok:
                    detail = f"（Hermes 前置寫入失敗：{content[:120]}）"
        if item is not None:
            store.add_history(item["id"], _connection_actor(connection),
                              f"帶入 AI 對話（面板）：{chat['id']}{detail}")
        await store.async_save()
        hass.bus.async_fire(EVENT_CHAT_CREATED, {"chat_id": chat["id"], "farm_id": farm_id})  # v0.12.1：面板立即選取＋刷新
        await notify_pending_proposals(hass, chat)  # v0.10.0 (a)：前置寫入產生提議時通知
        connection.send_result(msg["id"], {"chat": chat, "seeded": seeded, "detail": detail})

    @websocket_api.websocket_command({
        vol.Required("type"): WS_CHAT_SEND,
        vol.Required("session_id"): str,
        vol.Required("message"): str,
    })
    @websocket_api.async_response
    async def ws_chat_send(hass: Any, connection: Any, msg: dict) -> None:
        """送聊天訊息：先寫入歷史，再背景跑 agent 回合（完整歷史＋session 複用）。

        回應透過 uninus_ai_feed_chat_done 事件通知前端；v0.9.0 起串流：
        增量文字另經 uninus_ai_feed_chat_chunk 事件（累計值、節流）即時
        渲染，chat_done 仍為權威結案（整棵刷新＋持久化）。端點不支援
        串流時 hermes_chat_stream 自動後備為完整讀取。背景任務不阻塞
        WS 指令（agent 回合可能十幾到幾十秒）。
        """
        store = get_store(hass)
        chat = store.get_chat(msg["session_id"])
        if chat is None:
            connection.send_error(msg["id"], "not_found", "找不到對話 session")
            return
        text = msg["message"].strip()
        if not text:
            connection.send_error(msg["id"], "empty", "訊息不可為空")
            return
        store.add_chat_message(chat["id"], "user", text)
        await store.async_save()

        async def _run() -> None:
            messages = [{"role": "system",
                         "content": chat_system_prompt(hass, chat.get("farm_id"))}]
            for m in chat.get("messages") or []:
                messages.append({"role": m.get("role"),
                                 "content": m.get("content", "")})

            async def _emit(text: str) -> None:
                # 串流累計值→事件（面板增量渲染；遺漏免疫——chat_done 結案刷新）
                hass.bus.async_fire(EVENT_CHAT_CHUNK, {
                    "session_id": chat["id"], "text": text,
                })

            ok, content = await hermes_chat_stream(hass, chat["id"], messages, _emit)
            n_props = 0
            if ok:
                proposals, cleaned = extract_proposals(content)
                for p in proposals:
                    store.add_chat_proposal(chat["id"], p["service"], p["target"],
                                            p["label"], p["reason"])
                n_props = len(proposals)
                cleaned = cleaned.strip()
                content = cleaned or ("（設備操作提議見下方卡片）" if proposals else content)
            else:
                content = f"（agent 回應失敗：{content[:160]}）"
            store.add_chat_message(chat["id"], "assistant", content)
            await store.async_save()
            await notify_pending_proposals(hass, chat)  # v0.10.0 (a)：有提議立即鈴鐺通知
            hass.bus.async_fire(EVENT_CHAT_DONE, {
                "session_id": chat["id"], "ok": ok, "content": content,
                "proposals": n_props,
            })

        hass.async_create_background_task(_run(), f"{DOMAIN}_chat_{chat['id']}")
        connection.send_result(msg["id"], {"status": "processing", "session_id": chat["id"]})

    @websocket_api.websocket_command({
        vol.Required("type"): WS_CHAT_RESOLVE_PROPOSAL,
        vol.Required("session_id"): str,
        vol.Required("proposal_id"): str,
        vol.Required("decision"): str,
    })
    @websocket_api.async_response
    async def ws_chat_resolve_proposal(hass: Any, connection: Any, msg: dict) -> None:
        """確認模式：使用者確認／拒絕 agent 提議的設備操作。

        確認時走與 execute_action 同款安全驗證：管理員限定、allowlist（含
        denylist）、實體存在、按執行時重驗證。Chat 提議沒有 feed 項目的
        entity_refs 約束（那是 feed 專屬檢查）。
        """
        if not _connection_is_admin(connection):
            connection.send_error(msg["id"], "admin_required",
                                  "管理員限定：只有管理員可確認執行設備操作")
            return
        decision = msg["decision"]
        if decision not in ("confirm", "reject"):
            connection.send_error(msg["id"], "bad_decision",
                                  "decision 必須是 confirm 或 reject")
            return
        store = get_store(hass)
        chat = store.get_chat(msg["session_id"])
        if chat is None:
            connection.send_error(msg["id"], "not_found", "找不到對話 session")
            return
        prop = store.get_proposal(msg["session_id"], msg["proposal_id"])
        if prop is None:
            connection.send_error(msg["id"], "not_found", "找不到提議")
            return
        if prop.get("status") != "pending":
            connection.send_error(msg["id"], "resolved",
                                  f"提議已處理（{prop.get('status')}）")
            return
        actor = _connection_actor(connection)
        if decision == "reject":
            store.resolve_proposal(msg["session_id"], msg["proposal_id"],
                                   "rejected", actor, "使用者拒絕")
            await store.async_save()
            connection.send_result(msg["id"], {"ok": True, "status": "rejected"})
            return
        # confirm — 重驗證＋執行（安全模型鏡像 execute_action）
        opts = get_options(hass)
        # v0.11.0 多農場：農場級白名單 ∩ 全域（農場只能收縮、不能擴張）
        allowlist = farm_allowlist_for(hass, chat.get("farm_id"), get_allowlist(opts))
        service = prop.get("service", "")
        target = prop.get("target", "")
        if not service_allowed(service, allowlist):
            store.resolve_proposal(msg["session_id"], msg["proposal_id"], "failed",
                                   actor, f"服務 {service} 不在白名單，已拒絕")
            await store.async_save()
            connection.send_error(msg["id"], "denied", f"服務 {service} 不在白名單，已拒絕")
            return
        if hass.states.get(target) is None:
            store.resolve_proposal(msg["session_id"], msg["proposal_id"], "failed",
                                   actor, f"實體 {target} 不存在，已拒絕")
            await store.async_save()
            connection.send_error(msg["id"], "no_entity", f"實體 {target} 不存在，已拒絕")
            return
        try:
            domain, svc = service.split(".", 1)
            await hass.services.async_call(domain, svc, {"entity_id": target},
                                           blocking=True)
        except Exception as exc:  # noqa: BLE001
            store.resolve_proposal(msg["session_id"], msg["proposal_id"], "failed",
                                   actor, f"執行失敗：{exc}")
            await store.async_save()
            connection.send_error(msg["id"], "call_failed", f"執行失敗：{exc}")
            return
        store.resolve_proposal(msg["session_id"], msg["proposal_id"], "executed", actor,
                               f"確認「{prop.get('label')}」→ 呼叫 {service}({target}) 成功")
        await store.async_save()
        connection.send_result(msg["id"], {"ok": True, "status": "executed",
                                           "service": service, "target": target})

    @websocket_api.websocket_command({
        vol.Required("type"): WS_CHAT_DELETE,
        vol.Required("session_id"): str,
    })
    @websocket_api.async_response
    async def ws_chat_delete(hass: Any, connection: Any, msg: dict) -> None:
        """刪除對話 session（管理員限定——破壞性操作；訊息與提議一併移除）。"""
        if not _connection_is_admin(connection):
            connection.send_error(msg["id"], "admin_required",
                                  "管理員限定：只有管理員可刪除對話")
            return
        store = get_store(hass)
        if store.get_chat(msg["session_id"]) is None:
            connection.send_error(msg["id"], "not_found", "找不到對話")
            return
        store.delete_chat(msg["session_id"])
        await store.async_save()
        # v0.10.0：session 刪除→同步撤除該 session 的鈴鐺通知（若有 pending 提議）
        await dismiss_proposal_notify(hass, msg["session_id"])
        connection.send_result(msg["id"], {"ok": True})

    websocket_api.async_register_command(hass, ws_list)
    websocket_api.async_register_command(hass, ws_snapshot)
    websocket_api.async_register_command(hass, ws_execute_action)
    websocket_api.async_register_command(hass, ws_start_chat)
    websocket_api.async_register_command(hass, ws_chat_list)
    websocket_api.async_register_command(hass, ws_chat_create)
    websocket_api.async_register_command(hass, ws_chat_send)
    websocket_api.async_register_command(hass, ws_chat_resolve_proposal)
    websocket_api.async_register_command(hass, ws_chat_delete)