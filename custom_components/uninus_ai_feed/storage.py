"""Feed storage: HA Store-backed ring buffer with dedupe-key upsert semantics."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import Optional

from homeassistant.core import HomeAssistant
from homeassistant.helpers import storage as hass_storage
from homeassistant.util import dt as dt_util

from .const import (
    ARCHIVE_CAP,
    DEFAULT_TTL_HOURS,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .validation import is_expired

_LOGGER = logging.getLogger(__name__)


def _new_id() -> str:
    # Time-ordered unique id (ULID-like: timestamp base32 + random suffix).
    ts = format(int(datetime.now().timestamp() * 1000), "x")
    return f"{ts}-{uuid.uuid4().hex[:10]}"


class FeedStore:
    """Owns all feed items (messages + requests). Pure state; events are fired
    by the service layer so callers control fan-out."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store = hass_storage.Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.items: dict[str, dict] = {}
        self.chats: dict[str, dict] = {}
        self._loaded = False

    # ---------- persistence ----------

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        raw = data.get("items") or []
        self.items = {i["id"]: i for i in raw if isinstance(i, dict) and "id" in i}
        raw_chats = data.get("chats") or []
        self.chats = {c["id"]: c for c in raw_chats if isinstance(c, dict) and "id" in c}
        self._loaded = True
        _LOGGER.debug("Loaded %d feed items, %d chats", len(self.items), len(self.chats))

    async def async_save(self) -> None:
        await self._store.async_save({
            "items": list(self.items.values()),
            "chats": list(self.chats.values()),
        })

    # ---------- chat sessions（AI 對話面板） ----------

    CHAT_MAX_SESSIONS = 50
    CHAT_MAX_MESSAGES = 200
    CHAT_MAX_PROPOSALS = 50

    def create_chat(self, title: str, seeded_from: Optional[str] = None,
                    now: Optional[datetime] = None,
                    farm_id: Optional[str] = None) -> dict:
        now = now or dt_util.now()
        chat = {
            "id": "chat-" + _new_id(),
            "title": title or "新對話",
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "seeded_from": seeded_from,
            "farm_id": farm_id,  # v0.11.0 多農場綁定：session 綁定農場（None＝未綁定）
            "messages": [],
            "proposals": [],
            "preview": "",
        }
        self.chats[chat["id"]] = chat
        self._trim_chats()
        return chat

    def list_chats(self, farm_id: Optional[str] = None) -> list[dict]:
        chats = list(self.chats.values())
        if farm_id:  # v0.11.0 多農場過濾
            chats = [c for c in chats if c.get("farm_id") == farm_id]
        return sorted(chats,
                      key=lambda c: c.get("updated_at") or "", reverse=True)

    def get_chat(self, chat_id: str) -> Optional[dict]:
        return self.chats.get(chat_id)

    def add_chat_message(self, chat_id: str, role: str, content: str,
                         now: Optional[datetime] = None) -> Optional[dict]:
        chat = self.chats.get(chat_id)
        if chat is None:
            return None
        now = now or dt_util.now()
        msgs = chat.setdefault("messages", [])
        msgs.append({"role": role, "content": content, "ts": now.isoformat()})
        if len(msgs) > self.CHAT_MAX_MESSAGES:
            chat["messages"] = msgs[-self.CHAT_MAX_MESSAGES:]
        chat["updated_at"] = now.isoformat()
        if role == "user":
            chat["preview"] = content[:60]
        return chat

    # --- chat 提議（確認模式：agent 提議設備操作、使用者確認後才執行） ---

    def add_chat_proposal(self, chat_id: str, service: str, target: str,
                          label: str, reason: str,
                          now: Optional[datetime] = None) -> Optional[dict]:
        chat = self.chats.get(chat_id)
        if chat is None:
            return None
        now = now or dt_util.now()
        props = chat.setdefault("proposals", [])
        prop = {
            "id": "prop-" + uuid.uuid4().hex[:10],
            "service": service,
            "target": target,
            "label": label,
            "reason": reason,
            "status": "pending",
            "created_at": now.isoformat(),
            "resolved_at": None,
            "actor": None,
            "result": "",
        }
        props.append(prop)
        if len(props) > self.CHAT_MAX_PROPOSALS:
            chat["proposals"] = props[-self.CHAT_MAX_PROPOSALS:]
        return prop

    def get_proposal(self, chat_id: str, proposal_id: str) -> Optional[dict]:
        chat = self.chats.get(chat_id)
        if chat is None:
            return None
        return next((p for p in chat.get("proposals", [])
                     if p.get("id") == proposal_id), None)

    def resolve_proposal(self, chat_id: str, proposal_id: str, status: str,
                         actor: str, result: str = "",
                         now: Optional[datetime] = None) -> Optional[dict]:
        chat = self.chats.get(chat_id)
        if chat is None:
            return None
        prop = next((p for p in chat.get("proposals", [])
                     if p.get("id") == proposal_id), None)
        if prop is None:
            return None
        now = now or dt_util.now()
        prop["status"] = status
        prop["resolved_at"] = now.isoformat()
        prop["actor"] = actor
        prop["result"] = (result or "")[:300]
        return prop

    def delete_chat(self, chat_id: str) -> bool:
        return self.chats.pop(chat_id, None) is not None

    def _trim_chats(self) -> None:
        excess = len(self.chats) - self.CHAT_MAX_SESSIONS
        if excess > 0:
            ordered = sorted(self.chats.values(),
                             key=lambda c: c.get("updated_at") or "")
            for chat in ordered[:excess]:
                del self.chats[chat["id"]]

    # ---------- helpers ----------

    def get(self, item_id: str) -> Optional[dict]:
        return self.items.get(item_id)

    def find_by_dedupe(self, dedupe_key: str) -> Optional[dict]:
        if not dedupe_key:
            return None
        for it in self.items.values():
            if it.get("dedupe_key") == dedupe_key and it.get("status") in ("active", "snoozed"):
                return it
        return None

    def list_items(
        self,
        severity: Optional[str] = None,
        category: Optional[str] = None,
        status: Optional[str] = None,
        include_requests: bool = False,
        limit: Optional[int] = None,
        farm_id: Optional[str] = None,
    ) -> list[dict]:
        out = []
        for it in self.items.values():
            if not include_requests and it.get("type") == "request":
                continue
            if severity and it.get("severity") != severity:
                continue
            if category and it.get("category") != category:
                continue
            if status and it.get("status") != status:
                continue
            if farm_id and it.get("farm_id") != farm_id:
                continue  # v0.11.0 多農場過濾（嚴格：未綁定項目只在「全部」視圖）
            out.append(it)
        out.sort(key=lambda i: (i.get("severity_rank", 9), -(  # severity first
            _ts(i.get("updated_at")))))
        if limit:
            out = out[:limit]
        return out

    def counts(self) -> dict:
        c = {"active": 0, "by_severity": {}, "by_category": {}, "acknowledged": 0,
             "snoozed": 0, "requests_queued": 0, "last_posted_at": None}
        for it in self.items.values():
            if it.get("type") == "request":
                if it.get("status") == "queued":
                    c["requests_queued"] += 1
                continue
            st = it.get("status")
            if st in ("active", "snoozed"):
                c["active"] += 1
                if st == "snoozed":
                    c["snoozed"] += 1
                sev = it.get("severity")
                c["by_severity"][sev] = c["by_severity"].get(sev, 0) + 1
                cat = it.get("category")
                c["by_category"][cat] = c["by_category"].get(cat, 0) + 1
                lp = it.get("updated_at")
                if lp and (c["last_posted_at"] is None or lp > c["last_posted_at"]):
                    c["last_posted_at"] = lp
            elif st == "acknowledged":
                c["acknowledged"] += 1
        return c

    # ---------- mutations ----------

    def upsert_message(self, normalized: dict, now: datetime) -> tuple[dict, bool]:
        """Dedupe-key upsert: update an active/snoozed item in place, else create.

        Returns (item, created).
        """
        ttl = normalized.get("ttl_hours") or DEFAULT_TTL_HOURS
        key = normalized.get("dedupe_key")
        existing = self.find_by_dedupe(key) if key else None
        if existing is not None:
            item = existing
            prev_title = str(item.get("title") or "")
            prev_severity = str(item.get("severity") or "")
            item.update({
                "title": normalized["title"],
                "severity": normalized["severity"],
                "category": normalized["category"],
                "body_md": normalized["body_md"],
                "entity_refs": normalized["entity_refs"],
                "actions": normalized["actions"],
                "updated_at": now.isoformat(),
                "status": "active" if item.get("status") == "snoozed" else item.get("status", "active"),
                "severity_rank": _SEV_RANK[item["severity"]],
                "expires_at": (now + timedelta(hours=ttl)).isoformat(),
                "update_count": item.get("update_count", 1) + 1,
            })
            # 就地更新會覆蓋原內容；標題或嚴重性改變時留一筆歷史，讓 dedupe
            # upsert 可追溯（2027-01-02 .224 實測：agent 的 probe 沿用既有項目的
            # dedupe_key，把模擬訊息覆蓋成 probe 後清除，事後完全查不到——補這個
            # 缺口）。內容相同例行的重新張貼不記，避免洗掉有意義的歷史。
            if normalized["title"] != prev_title or normalized["severity"] != prev_severity:
                src = (normalized.get("source") or {}).get("name") or ""
                self._log(
                    item, now,
                    f"就地更新 #{item['update_count']}（原為 {prev_severity}「{prev_title[:60]}」）",
                    actor=src,
                )
            # A re-posted issue revives a snoozed item and clears expiry.
            return item, False
        item = {
            "id": _new_id(),
            "type": "message",
            "status": "active",
            "severity_rank": _SEV_RANK[normalized["severity"]],
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "expires_at": (now + timedelta(hours=ttl)).isoformat(),
            "update_count": 1,
            "history": [],
            **normalized,
        }
        self.items[item["id"]] = item
        return item, True

    def create_request(self, prompt: str, item_id: Optional[str], title: str,
                       now: datetime) -> dict:
        item = {
            "id": _new_id(),
            "type": "request",
            "status": "queued",
            "title": title,
            "prompt": prompt,
            "linked_item_id": item_id,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "history": [],
            "severity": "info",
            "severity_rank": 9,
            "category": "insight",
        }
        self.items[item["id"]] = item
        return item

    def set_request_status(self, request_id: str, status: str, detail: str = "",
                           now: Optional[datetime] = None) -> Optional[dict]:
        it = self.items.get(request_id)
        if not it or it.get("type") != "request":
            return None
        now = now or dt_util.now()
        it["status"] = status
        it["updated_at"] = now.isoformat()
        if detail:
            it["history"].append({"time": now.strftime("%H:%M"), "text": detail})
            it["history"] = it["history"][-20:]
        return it

    def acknowledge(self, item_id: str, actor: str, now: datetime) -> Optional[dict]:
        it = self.items.get(item_id)
        if not it or it.get("status") not in ("active", "snoozed"):
            return None
        it["status"] = "acknowledged"
        it["acknowledged_at"] = now.isoformat()
        it["acknowledged_by"] = actor
        it["updated_at"] = now.isoformat()
        self._log(it, now, f"{actor} 已知悉")
        return it

    def snooze(self, item_id: str, hours: int, actor: str, now: datetime) -> Optional[dict]:
        it = self.items.get(item_id)
        if not it or it.get("status") not in ("active", "snoozed"):
            return None
        it["status"] = "snoozed"
        it["snoozed_until"] = (now + timedelta(hours=hours)).isoformat()
        it["updated_at"] = now.isoformat()
        self._log(it, now, f"{actor} 延後 {hours} 小時（至 {it['snoozed_until'][5:16]}）")
        return it

    def unsnooze(self, item_id: str, now: datetime) -> Optional[dict]:
        it = self.items.get(item_id)
        if not it or it.get("status") != "snoozed":
            return None
        it["status"] = "active"
        it.pop("snoozed_until", None)
        it["updated_at"] = now.isoformat()
        return it

    def restore(self, item_id: str, actor: str, now: datetime) -> Optional[dict]:
        """E decision: restore an acknowledged item back to active (mis-tap rescue)."""
        it = self.items.get(item_id)
        if not it or it.get("status") != "acknowledged":
            return None
        it["status"] = "active"
        it["updated_at"] = now.isoformat()
        self._log(it, now, f"{actor} 還原為 active")
        return it

    def clear(self, item_id: Optional[str] = None, all_acknowledged: bool = False,
              actor: str = "", now: Optional[datetime] = None) -> list[dict]:
        now = now or dt_util.now()
        cleared = []
        if all_acknowledged:
            for it in list(self.items.values()):
                if it.get("type") != "request" and it.get("status") == "acknowledged":
                    it["status"] = "cleared"
                    it["updated_at"] = now.isoformat()
                    self._log(it, now, f"{actor} 全部清除")
                    cleared.append(it)
        elif item_id:
            it = self.items.get(item_id)
            if it and it.get("status") in ("active", "snoozed", "acknowledged"):
                it["status"] = "cleared"
                it["updated_at"] = now.isoformat()
                self._log(it, now, f"{actor} 清除")
                cleared.append(it)
        return cleared

    def expire_passed(self, now: Optional[datetime] = None) -> list[dict]:
        now = now or dt_util.now()
        expired = []
        for it in list(self.items.values()):
            if it.get("type") == "request":
                continue
            if is_expired(it, now):
                it["status"] = "expired"
                it["updated_at"] = now.isoformat()
                self._log(it, now, "TTL 到期，自動過期")
                expired.append(it)
        return expired

    def add_history(self, item_id: str, actor: str, text: str,
                    now: Optional[datetime] = None) -> None:
        it = self.items.get(item_id)
        if not it:
            return
        self._log(it, now or dt_util.now(), text, actor=actor)

    def maintenance(self, now: Optional[datetime] = None) -> list[dict]:
        """Expire passed items + enforce ring caps (oldest archived first).
        Returns the items that just expired."""
        now = now or dt_util.now()
        expired = self.expire_passed(now)
        archived = [i for i in self.items.values()
                    if i.get("status") in ("acknowledged", "cleared", "expired")]
        archived.sort(key=lambda i: i.get("updated_at") or "")
        excess = len(archived) - ARCHIVE_CAP
        for victim in archived[:max(0, excess)]:
            self.items.pop(victim.get("id"), None)
        return expired

    # ---------- internals ----------

    def _log(self, item: dict, now: datetime, text: str, actor: str = "") -> None:
        item.setdefault("history", []).append({
            "time": now.strftime("%H:%M"),
            "actor": actor,
            "text": text,
        })
        item["history"] = item["history"][-20:]

    def summarize(self, item: dict) -> dict:
        """Small projection safe for entities/events (no history bodies)."""
        s = {
            "id": item.get("id"),
            "type": item.get("type", "message"),
            "status": item.get("status"),
            "severity": item.get("severity"),
            "category": item.get("category"),
            "title": item.get("title"),
            "time": (item.get("updated_at") or "")[5:16].replace("T", " "),
            "source": item.get("source", {}).get("name") if item.get("source") else None,
            "entity_refs": item.get("entity_refs") or [],
            "actions": item.get("actions") or [],
            "dedupe_key": item.get("dedupe_key"),
            "updated_at": item.get("updated_at"),
            "expires_at": item.get("expires_at"),
            "snoozed_until": item.get("snoozed_until"),
            "farm_id": item.get("farm_id"),  # v0.11.0 多農場綁定
        }
        if item.get("type") == "request":
            s["linked_item_id"] = item.get("linked_item_id")
            s["request_status"] = item.get("status")
        return s


_SEV_RANK = {"critical": 0, "warning": 1, "info": 2}


def _ts(iso: Optional[str]) -> float:
    if not iso:
        return 0.0
    try:
        return datetime.fromisoformat(iso).timestamp()
    except ValueError:
        return 0.0


def _archive_count(store: FeedStore) -> int:
    return sum(1 for v in store.items.values()
               if v.get("status") in ("acknowledged", "cleared", "expired"))