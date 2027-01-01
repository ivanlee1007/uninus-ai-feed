"""Runtime helpers: options, events, notifications, mirror bridge, Hermes delivery.

Kept separate from __init__/api so both can import without cycles.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Optional

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    DEFAULT_ALLOWLIST,
    DEFAULT_SNOOZE_HOURS,
    DEFAULT_TTL_HOURS,
    DENYLIST_PREFIXES,  # noqa: F401  (re-exported for convenience)
    DOMAIN,
    EVENT_ITEM,
    MIRROR_DOMAIN,
    MIRROR_PUSH_SERVICE,
    NOTIF_ID_PREFIX,
    POPUP_POLICY_DEFAULTS,
    RATE_LIMIT_PER_MIN_DEFAULT,
    SEVERITY_LABELS,
)
from .storage import FeedStore
from .validation import context_bundle

_LOGGER = logging.getLogger(__name__)


def get_store(hass: HomeAssistant) -> FeedStore:
    return hass.data[DOMAIN]["store"]


DEFAULTS: dict[str, Any] = {
    "hermes_base_url": "",
    "hermes_api_key": "",
    "hermes_model": "local",
    "hermes_verify_ssl": False,
    "hermes_webapp_url": "",
    "farm_context": "",
    "popup_critical": POPUP_POLICY_DEFAULTS["critical"],
    "popup_warning": POPUP_POLICY_DEFAULTS["warning"],
    "popup_info": POPUP_POLICY_DEFAULTS["info"],
    "reopen_on_load": False,
    "device_allowlist": ",".join(DEFAULT_ALLOWLIST),
    "mirror_enabled": False,
    "ttl_hours": DEFAULT_TTL_HOURS,
    "snooze_default_hours": DEFAULT_SNOOZE_HOURS,
    "rate_limit_per_min": RATE_LIMIT_PER_MIN_DEFAULT,
}


def get_options(hass: HomeAssistant) -> dict:
    """Merged defaults + entry data + entry options (options win)."""
    opts = dict(DEFAULTS)
    for entry in hass.config_entries.async_entries(DOMAIN):
        opts.update({k: v for k, v in (entry.data or {}).items() if v is not None})
        opts.update({k: v for k, v in (entry.options or {}).items() if v is not None})
        break  # single-entry design
    return opts


def get_allowlist(opts: dict) -> list[str]:
    raw = str(opts.get("device_allowlist") or "")
    parts = [s.strip() for s in raw.split(",") if s.strip()]
    return parts or list(DEFAULT_ALLOWLIST)


async def actor_name(hass: HomeAssistant, context=None) -> str:
    uid = getattr(context, "user_id", None)
    if uid is None and isinstance(context, dict):
        uid = context.get("user_id")
    if uid:
        try:
            user = await hass.auth.async_get_user(uid)
            if user:
                return user.name or "user"
        except Exception:  # noqa: BLE001
            pass
    return "automation"


def fire_item_event(hass: HomeAssistant, op: str, item: dict, store: FeedStore,
                    detail: Optional[dict] = None) -> None:
    payload: dict = {"op": op, "item": store.summarize(item)}
    if detail:
        payload["detail"] = detail
    hass.bus.async_fire(EVENT_ITEM, payload)


async def ensure_persistent_notification(hass: HomeAssistant, item: dict, opts: dict) -> None:
    """Bell layer (decision: critical + warning get persistent_notification)."""
    sev = item.get("severity")
    if sev not in ("critical", "warning"):
        return
    body = (item.get("body_md") or "").strip().replace("\n", " ")
    src = (item.get("source") or {}).get("name", "AI")
    message = (
        f"{body[:300]}{'…' if len(body) > 300 else ''}\n"
        f"（來源：{src}・{item.get('updated_at', '')[5:16].replace('T', ' ')}・"
        f"至「AI 農場診斷」卡片處理）"
    )
    try:
        await hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "notification_id": NOTIF_ID_PREFIX + item["id"],
                "title": f"[{SEVERITY_LABELS.get(sev, sev)}] {item.get('title', '')}",
                "message": message,
            },
        )
    except Exception:  # noqa: BLE001
        _LOGGER.warning("persistent_notification create failed", exc_info=True)


async def dismiss_notification(hass: HomeAssistant, item: dict) -> None:
    if item.get("severity") not in ("critical", "warning"):
        return
    try:
        await hass.services.async_call(
            "persistent_notification", "dismiss",
            {"notification_id": NOTIF_ID_PREFIX + item["id"]},
        )
    except Exception:  # noqa: BLE001
        pass


async def mirror_to_notification_center(hass: HomeAssistant, item: dict, opts: dict) -> None:
    """Route 1 bridge (soft dependency): mirror critical/warning into
    ha_notification_center's push_notification to reuse phone/email/repeat."""
    if not opts.get("mirror_enabled"):
        return
    if item.get("severity") not in ("critical", "warning"):
        return
    try:
        ttl = float(item.get("ttl_hours") or opts.get("ttl_hours") or DEFAULT_TTL_HOURS)
        await hass.services.async_call(
            MIRROR_DOMAIN,
            MIRROR_PUSH_SERVICE,
            {
                "source_id": f"ai_feed_{item['id']}",
                "name": item.get("title", ""),
                "priority": item.get("severity"),
                "description": (item.get("body_md") or "")[:500],
                "auto_clear_minutes": max(1, int(ttl * 60)),
            },
            blocking=False,
        )
    except Exception:  # noqa: BLE001
        _LOGGER.debug("mirror to notification-center skipped/failed", exc_info=True)


async def hermes_post(hass: HomeAssistant, messages: list[dict],
                      session_id: Optional[str] = None) -> tuple[bool, str]:
    """Best-effort delivery to the hermes-ha-addon OpenAI-compatible API."""
    opts = get_options(hass)
    base = str(opts.get("hermes_base_url") or "").strip().rstrip("/")
    if not base:
        return False, "未設定 hermes_base_url"
    url = base + "/v1/chat/completions"
    headers = {"Content-Type": "application/json"}
    key = str(opts.get("hermes_api_key") or "").strip()
    if key:
        headers["Authorization"] = "Bearer " + key
    if session_id:
        headers["X-Hermes-Session-Id"] = session_id
    payload = {
        "model": str(opts.get("hermes_model") or "local"),
        "messages": messages,
        "stream": False,
    }
    try:
        import aiohttp

        timeout = aiohttp.ClientTimeout(total=120)
        ssl = False if opts.get("hermes_verify_ssl") is False else None
        async with aiohttp.ClientSession(timeout=timeout) as sess:
            async with sess.post(url, json=payload, headers=headers,
                                 ssl=ssl) as resp:
                text = (await resp.text())[:800]
                return resp.status == 200, text
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


# AI 對話面板的系統提示（確認模式決策：設備操作只提議、由使用者確認後才執行；
# 查證／分析用 HA 工具；不得繞過 allowlist 邊界）。
CHAT_SYSTEM_PROMPT = (
    "你是 UNiNUS 農場助理。請以多輪對話方式與使用者討論農場處置方案；"
    "需要查證時使用 HA 工具。涉及設備操作時只提議、不直接執行"
    "（由使用者確認後才執行）；不得繞過 allowlist 邊界。"
    "當你要提議一個設備操作時，除了文字說明，請額外輸出一個提議代碼塊，"
    "讓介面渲染出「確認執行」按鈕。格式（第一行與最後一行各為三個反引號）：\n"
    "```uaf-proposal\n"
    '{"service": "domain.service_name", "target": "entity_id", '
    '"label": "簡短描述", "reason": "原因"}\n'
    "```\n"
    "service 必須在 allowlist 內、target 是實體 id。只輸出提議、絕不呼叫任何"
    "執行工具；使用者按下「確認執行」後，系統會重驗證白名單與實體存在才執行。"
)

CHAT_TIMEOUT_SEC = 180


async def hermes_chat(hass: HomeAssistant, session_id: Optional[str],
                      messages: list[dict]) -> tuple[bool, str]:
    """AI 對話面板的一輪對話：送完整歷史、回傳 assistant 的完整回應文字。

    與 hermes_post（best-effort 送達、只取前 800 字原始文字）不同：對話需要
    解析 OpenAI 回應的 choices[0].message.content（完整、不截斷），供寫入
    session 歷史與前端渲染。session_id 傳入 X-Hermes-Session-Id（hermes 端
    session 複用）。非串流（v1）；之後可升級串流。
    """
    opts = get_options(hass)
    base = str(opts.get("hermes_base_url") or "").strip().rstrip("/")
    if not base:
        return False, "未設定 hermes_base_url"
    url = base + "/v1/chat/completions"
    headers = {"Content-Type": "application/json"}
    key = str(opts.get("hermes_api_key") or "").strip()
    if key:
        headers["Authorization"] = "Bearer " + key
    if session_id:
        headers["X-Hermes-Session-Id"] = session_id
    payload = {
        "model": str(opts.get("hermes_model") or "local"),
        "messages": messages,
        "stream": False,
    }
    try:
        import aiohttp

        timeout = aiohttp.ClientTimeout(total=CHAT_TIMEOUT_SEC)
        ssl = False if opts.get("hermes_verify_ssl") is False else None
        async with aiohttp.ClientSession(timeout=timeout) as sess:
            async with sess.post(url, json=payload, headers=headers,
                                 ssl=ssl) as resp:
                if resp.status != 200:
                    body = (await resp.text())[:200]
                    return False, f"HTTP {resp.status}: {body}"
                data = await resp.json(content_type=None)
                choices = data.get("choices") or []
                if not choices:
                    return False, "回應缺少 choices"
                msg = choices[0].get("message") or {}
                return True, str(msg.get("content") or "")
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


# --- SSE 串流（v0.9.0）----------------------------------------------------

def sse_is_done(line: str) -> bool:
    """SSE 終止行：`data: [DONE]`（OpenAI 相容慣例）。"""
    return line.strip() == "data: [DONE]"


def sse_delta(line: str) -> Optional[str]:
    """解析一行 SSE → 增量文字；非 data 行／壞 JSON 回 None（忽略）。

    約定：每個 data 行一個 JSON 物件（OpenAI 串流格式），增量在
    choices[0].delta.content；無 content 欄位（role 行等）回空字串
    （合法增量、非錯誤）。
    """
    s = line.strip()
    if not s.startswith("data:"):
        return None
    payload = s[5:].strip()
    if not payload or payload == "[DONE]":
        return None
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    choices = data.get("choices") or []
    if not choices:
        return None
    delta = choices[0].get("delta") or {}
    content = delta.get("content")
    return str(content) if content else ""


async def hermes_chat_stream(hass: HomeAssistant, session_id: Optional[str],
                             messages: list[dict],
                             on_text) -> tuple[bool, str]:
    """hermes_chat ＋ SSE 串流（v0.9.0）：stream:true、增量經 on_text 回報。

    on_text 收到**累計**文字（非單塊增量）——前端直接取代氣泡內容，
    遺漏事件免疫。內部節流（~8 次/秒），串流結束必送最終累計值。

    後備：端點回非 event-stream（不支援串流）時改讀完整 JSON、以全文
    呼叫一次 on_text——呼叫端邏輯不變。回傳 (ok, full_text)，與
    hermes_chat 一致。
    """
    opts = get_options(hass)
    base = str(opts.get("hermes_base_url") or "").strip().rstrip("/")
    if not base:
        return False, "未設定 hermes_base_url"
    url = base + "/v1/chat/completions"
    headers = {"Content-Type": "application/json"}
    key = str(opts.get("hermes_api_key") or "").strip()
    if key:
        headers["Authorization"] = "Bearer " + key
    if session_id:
        headers["X-Hermes-Session-Id"] = session_id
    payload = {
        "model": str(opts.get("hermes_model") or "local"),
        "messages": messages,
        "stream": True,
    }
    try:
        import aiohttp

        timeout = aiohttp.ClientTimeout(total=CHAT_TIMEOUT_SEC)
        ssl = False if opts.get("hermes_verify_ssl") is False else None
        async with aiohttp.ClientSession(timeout=timeout) as sess:
            async with sess.post(url, json=payload, headers=headers,
                                 ssl=ssl) as resp:
                if resp.status != 200:
                    body = (await resp.text())[:200]
                    return False, f"HTTP {resp.status}: {body}"
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "text/event-stream" not in ctype:
                    # 後備：端點不支援串流 → 完整 JSON（與 hermes_chat 同路）
                    data = await resp.json(content_type=None)
                    choices = data.get("choices") or []
                    if not choices:
                        return False, "回應缺少 choices"
                    msg = choices[0].get("message") or {}
                    full = str(msg.get("content") or "")
                    if full:
                        await on_text(full)
                    return (True, full) if full else (False, "回應內容為空")
                # SSE 串流：手動切行（iter_any 給的是位元組塊、非行）
                parts: list[str] = []
                last_emit = 0.0
                buf = b""
                done = False
                loop = asyncio.get_running_loop()
                async for chunk in resp.content.iter_any():
                    buf += chunk
                    while b"\n" in buf:
                        raw, buf = buf.split(b"\n", 1)
                        line = raw.decode("utf-8", "replace").strip()
                        if sse_is_done(line):
                            done = True
                            break
                        delta = sse_delta(line)
                        if delta is None:
                            continue
                        parts.append(delta)
                        joined = "".join(parts)
                        if not joined:
                            continue  # 思考期空累積不發事件（前端思考氣泡多留一下）
                        now = loop.time()
                        if now - last_emit >= 0.12:
                            last_emit = now
                            await on_text(joined)
                    if done:
                        break
                full = "".join(parts)
                await on_text(full)  # 最終累計值（前端取代式、冪等）
                if not full:
                    return False, "串流回應為空"
                return True, full
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def build_context_bundle(hass: HomeAssistant, item: dict, draft: str = "") -> str:
    store = get_store(hass)
    related = [
        r for r in store.list_items(limit=50)
        if item.get("dedupe_key") and r.get("dedupe_key") == item.get("dedupe_key")
        and r["id"] != item["id"]
    ]
    states: dict[str, str] = {}
    for ref in item.get("entity_refs") or []:
        st = hass.states.get(ref)
        if st is not None:
            states[ref] = st.state
    opts = get_options(hass)
    return context_bundle(
        item, related, states, item.get("history") or [], draft,
        str(opts.get("farm_context") or ""),
    )


AGENT_TASK_SYSTEM_PROMPT = (
    "你是 UNiNUS 農場診斷 agent。請處理下列請求：可用 HA 工具查證狀態、"
    "分析問題、必要時執行操作（高風險操作需先確認）。完成後請務必用 ha_call_service "
    "工具呼叫 uninus_ai_feed 的 post_message 服務，將結果回報進 feed：帶 "
    "request_id（請求訊息中的 request_id，系統會據此把請求結案為 done）、"
    "title 簡短、severity 適當、body_md 含結論與後續建議、entity_refs 帶相關設備；"
    "請求附有 dedupe_key 時沿用，就地更新原始訊息。"
)


def schedule_task(hass: HomeAssistant, coro) -> asyncio.Task:
    return hass.async_create_background_task(coro, f"{DOMAIN}_task")