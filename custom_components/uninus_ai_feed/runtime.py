"""Runtime helpers: options, events, notifications, mirror bridge, Hermes delivery.

Kept separate from __init__/api so both can import without cycles.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Optional

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    CONF_FARM_ALLOWLIST,
    CONF_FARM_CONTEXT,
    CONF_FARM_ID,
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
    PROP_NOTIFY_PREFIX,
    PROPOSAL_TTL_HOURS_DEFAULT,
    RATE_LIMIT_PER_MIN_DEFAULT,
    SEVERITY_LABELS,
    SUBENTRY_TYPE_FARM,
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
    "proposal_ttl_hours": PROPOSAL_TTL_HOURS_DEFAULT,
    "propose_only_mode": False,
    "ai_chat_target": "panel",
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


# --- 多農場綁定（v0.11.0 選項 B：config subentries）--------------------------

def get_farms(hass: HomeAssistant) -> list[dict]:
    """所有農場 subentry（config entry → subentries，type=farm）。

    回傳 [{farm_id, name, context, allowlist, subentry_id}]；空清單＝單農場
    legacy 模式（向後相容：無 subentry 時一切如舊，farm_context 用全域 Options）。
    """
    farms: list[dict] = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        for sub in (entry.subentries or {}).values():
            if sub.subentry_type != SUBENTRY_TYPE_FARM:
                continue
            data = sub.data or {}
            farms.append({
                "farm_id": str(data.get(CONF_FARM_ID) or sub.subentry_id),
                "name": sub.title or "",
                "context": str(data.get(CONF_FARM_CONTEXT) or ""),
                "allowlist": str(data.get(CONF_FARM_ALLOWLIST) or ""),
                "subentry_id": sub.subentry_id,
            })
        break  # single-entry design
    return farms


def resolve_farm(hass: HomeAssistant, ref: Any) -> Optional[dict]:
    """解析農場參照（farm_id 或名稱、大小寫不敏感）→ farm dict 或 None。"""
    if not ref:
        return None
    ref = str(ref).strip()
    if not ref:
        return None
    farms = get_farms(hass)
    for f in farms:
        if f["farm_id"] == ref:
            return f
    low = ref.casefold()
    for f in farms:
        if f["name"].casefold() == low:
            return f
    return None


def farm_context_for(hass: HomeAssistant, farm_id: Any) -> str:
    """該農場的內容描述文字（注入 agent 提示詞）；無農場或無描述＝空字串。"""
    if not farm_id:
        return ""
    for f in get_farms(hass):
        if f["farm_id"] == str(farm_id):
            return f["context"]
    return ""


def farm_allowlist_for(hass: HomeAssistant, farm_id: Any,
                       global_allowlist: list[str]) -> list[str]:
    """農場級白名單 ∩ 全域（農場只能收縮、不能擴張全域權限）。

    農場白名單空→直接用全域；非空→與全域取交集（不在全域的服務被濾除——
    農場不能超出 entry 權限）。交集為空＝該農場禁止一切執行（安全側）。
    """
    if not farm_id:
        return list(global_allowlist)
    farm = next((f for f in get_farms(hass) if f["farm_id"] == str(farm_id)), None)
    if farm is None or not farm["allowlist"].strip():
        return list(global_allowlist)
    farm_services = {s.strip() for s in farm["allowlist"].split(",") if s.strip()}
    if not farm_services:
        return list(global_allowlist)
    return [s for s in global_allowlist if s in farm_services]


def chat_system_prompt(hass: HomeAssistant, farm_id: Any = None) -> str:
    """CHAT_SYSTEM_PROMPT＋農場內容描述（session 綁定農場時）。"""
    prompt = CHAT_SYSTEM_PROMPT
    ctx = farm_context_for(hass, farm_id)
    if ctx:
        prompt += f"\n\n【農場內容】\n{ctx}"
    return prompt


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
    # v0.11.0 多農場：通知前綴農場名（一眼看出是哪個農場的事）
    farm = resolve_farm(hass, item.get("farm_id"))
    farm_prefix = f"[{farm['name']}] " if farm else ""
    message = (
        f"{farm_prefix}{body[:300]}{'…' if len(body) > 300 else ''}\n"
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


# --- 提議過期與通知（v0.10.0 確認模式細化）---------------------------------

PROPOSE_ONLY_DIRECTIVE = (
    "\n\n【只提議模式】本次工作階段禁止直接執行任何設備操作服務——即使使用者"
    "以文字指示。所有設備操作都必須輸出 uaf-proposal 提議代碼塊，由使用者在"
    "介面上確認後才執行。"
)


def propose_only_directive(opts: dict) -> str:
    """propose_only_mode 開啟時附加到 agent system prompt 的指示文字（c）。"""
    return PROPOSE_ONLY_DIRECTIVE if opts.get("propose_only_mode") else ""


def proposal_notify_id(session_id: str) -> str:
    """persistent_notification id（每 session 一條、內容可覆寫）。"""
    return f"{PROP_NOTIFY_PREFIX}_{session_id}"


def _pending_count(chat: dict) -> int:
    return sum(1 for p in chat.get("proposals", []) or []
               if p.get("status") == "pending")


def expire_stale_proposals(chats: dict, ttl_hours: int,
                           now: Optional[datetime] = None) -> int:
    """把超過 TTL 的 pending 提議標記為 expired（b：防舊提議誤執行）。

    ttl_hours<=0 為永不過期；無 created_at 的提議不檢查（相容舊資料）。
    回傳標記數。結案路徑（resolve／execute）本就拒非 pending——expired
    自動失去確認資格。
    """
    if not ttl_hours or ttl_hours <= 0:
        return 0
    now = now or dt_util.now()
    cutoff = now - timedelta(hours=float(ttl_hours))
    n = 0
    for chat in chats.values():
        for p in chat.get("proposals", []) or []:
            if p.get("status") != "pending":
                continue
            created = p.get("created_at")
            if not created:
                continue
            ts = dt_util.parse_datetime(created)
            if ts is None:
                continue
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
            if ts < cutoff:
                p["status"] = "expired"
                p["resolved_at"] = now.isoformat()
                p["actor"] = "system"
                p["result"] = "超過未確認期限，自動過期"
                n += 1
    return n


async def notify_pending_proposals(hass: HomeAssistant, chat: dict) -> None:
    """(a) 有 pending 提議時立即發鈴鐺通知（面板沒開也看得見）。

    與 ensure_persistent_notification 同款服務呼叫模式（v0.4.0 鈴鐺層已驗證
    路徑）——hass.components API 在本 HA 版本會拋例外（v0.10.0 實機教訓）。
    """
    n = _pending_count(chat)
    if n <= 0:
        return
    await _create_proposal_notify(hass, chat, n)


def _proposal_notify_message(chat: dict, n: int) -> str:
    return (f"對話「{chat.get('title') or chat.get('id')}」有 {n} 筆設備操作"
            f"提議待確認——請前往 AI 對話面板處理。")


async def _create_proposal_notify(hass: HomeAssistant, chat: dict, n: int) -> None:
    try:
        await hass.services.async_call(
            "persistent_notification", "create",
            {"notification_id": proposal_notify_id(chat["id"]),
             "title": "AI 設備操作提議待確認",
             "message": _proposal_notify_message(chat, n)},
        )
    except Exception:  # noqa: BLE001
        _LOGGER.warning("proposal persistent_notification create failed",
                        exc_info=True)


async def dismiss_proposal_notify(hass: HomeAssistant, session_id: str) -> None:
    """撤除該 session 的鈴鐺通知（不存在的 id 為安全 no-op）。"""
    try:
        await hass.services.async_call(
            "persistent_notification", "dismiss",
            {"notification_id": proposal_notify_id(session_id)},
        )
    except Exception:  # noqa: BLE001
        pass


async def sync_proposal_notify(hass: HomeAssistant, chats: list) -> None:
    """冪等同步：有 pending 就更新通知內容、沒有就 dismiss。

    涵蓋所有結案路徑（確認／拒絕／過期／session 刪除）——chat_list 在每次
    面板刷新都會被呼叫，通知不會殘留。
    """
    for chat in chats:
        n = _pending_count(chat)
        if n > 0:
            await _create_proposal_notify(hass, chat, n)
        else:
            await dismiss_proposal_notify(hass, chat["id"])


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
    # v0.11.0 多農場：農場內容描述優先、無農場時回退全域 farm_context
    farm_ctx = (farm_context_for(hass, item.get("farm_id"))
                or str(opts.get("farm_context") or ""))
    return context_bundle(
        item, related, states, item.get("history") or [], draft, farm_ctx,
    )


AGENT_TASK_SYSTEM_PROMPT = (
    "你是 UNiNUS 農場診斷 agent。請處理下列請求：可用 HA 工具查證狀態、"
    "分析問題、必要時執行操作（高風險操作需先確認）。完成後請務必用 ha_call_service "
    "工具呼叫 uninus_ai_feed 的 post_message 服務，將結果回報進 feed：帶 "
    "request_id（請求訊息中的 request_id，系統會據此把請求結案為 done）、"
    "title 簡短、severity 適當、body_md 含結論與後續建議、entity_refs 帶相關設備；"
    "請求附有 dedupe_key 時沿用，就地更新原始訊息。"
    "若 ha_call_service 因長中文 payload 回報 JSON 解析錯誤，改用終端機直接呼叫 "
    "HA REST API 完成同一回報（POST $HASS_URL/api/services/uninus_ai_feed/post_message、"
    "Authorization: Bearer $HASS_TOKEN；建議先將 payload 寫入暫存檔再送出，"
    "避免 shell 跳脫損壞內容）。"
)


def schedule_task(hass: HomeAssistant, coro) -> asyncio.Task:
    return hass.async_create_background_task(coro, f"{DOMAIN}_task")