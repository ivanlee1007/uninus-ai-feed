"""Pure validation / policy helpers (no Home Assistant imports — unit-testable).

Security model (design decision H + safety section of docs/DESIGN.md):
- The AI proposes actions; the integration decides whether they are exposable.
- `actuate` actions must match the configured allowlist, must NOT match the
  hardcoded denylist, and their target must be one of the item's own
  entity_refs. Anything else is rejected at post_message time.
- Execution additionally re-validates at press time through the
  `uninus_ai_feed/execute_action` websocket command (fresh allowlist check,
  entity existence check, admin check) — stale UI can never drive devices.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from .const import (
    ACTION_KINDS,
    CAP_ACTIONS,
    CAP_BODY,
    CAP_ENTITY_REFS,
    CAP_LABEL,
    CAP_PROMPT,
    CAP_TITLE,
    CATEGORIES,
    DENYLIST_PREFIXES,
    SEVERITIES,
    SOURCES,
)


class ValidationError(Exception):
    """Raised when a post_message / request_ai payload is not acceptable."""


def _fnmatch(service: str, pattern: str) -> bool:
    """Match 'domain.service' against a pattern that may end with '.*'."""
    if pattern.endswith(".*"):
        return service.startswith(pattern[:-1])
    return service == pattern


def service_allowed(service: str, allowlist: list[str]) -> bool:
    if not service or "." not in service:
        return False
    if any(service.startswith(p) or service == p.rstrip(".") for p in DENYLIST_PREFIXES):
        return False
    return any(_fnmatch(service, p) for p in allowlist)


# agent 在 chat 中提議設備操作的標記代碼塊（```uaf-proposal {json}```）。
_PROPOSAL_RE = re.compile(r"```uaf-proposal\s*(.*?)```", re.DOTALL)


def extract_proposals(content: str) -> tuple[list[dict], str]:
    """從 assistant 文字抽出 agent 提議的 ```uaf-proposal 代碼塊。

    回傳 (proposals, cleaned_text)：每個 proposal 為 {service, target, label,
    reason}；cleaned_text 為移除有效提議塊後的原文（格式瑕疵的塊原樣保留、讓
    使用者看得見）。純函數——呼叫端負責儲存提議、並在執行時重驗證。
    """
    if not content or "```uaf-proposal" not in content:
        return [], content
    proposals: list[dict] = []

    def _grab(m) -> str:
        raw = m.group(1).strip()
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return m.group(0)
        if not isinstance(data, dict):
            return m.group(0)
        service = str(data.get("service") or "").strip()
        target = str(data.get("target") or "").strip()
        if not service or "." not in service or not target:
            return m.group(0)
        proposals.append({
            "service": service,
            "target": target,
            "label": str(data.get("label") or "").strip() or f"{service} → {target}",
            "reason": str(data.get("reason") or "").strip(),
        })
        return ""

    cleaned = _PROPOSAL_RE.sub(_grab, content)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return proposals, cleaned


def validate_actions(actions: Any, entity_refs: list[str], allowlist: list[str]) -> list[dict]:
    """Validate and normalize AI-proposed actions. Raises ValidationError."""
    if actions is None:
        return []
    if not isinstance(actions, list):
        raise ValidationError("actions must be a list")
    if len(actions) > CAP_ACTIONS:
        raise ValidationError(f"too many actions (max {CAP_ACTIONS})")
    out: list[dict] = []
    seen_ids: set[str] = set()
    for raw in actions:
        if not isinstance(raw, dict):
            raise ValidationError("each action must be an object")
        kind = raw.get("kind")
        if kind not in ACTION_KINDS:
            raise ValidationError(f"unknown action kind: {kind!r}")
        label = str(raw.get("label") or "").strip()
        if not label or len(label) > CAP_LABEL:
            raise ValidationError(f"action label must be 1..{CAP_LABEL} chars")
        aid = str(raw.get("id") or "").strip() or f"a{len(out) + 1}"
        if aid in seen_ids:
            raise ValidationError(f"duplicate action id: {aid}")
        seen_ids.add(aid)
        act: dict[str, Any] = {"id": aid, "label": label, "kind": kind}
        if kind == "actuate":
            service = str(raw.get("service") or "").strip()
            target = str(raw.get("target") or "").strip()
            confirm_text = str(raw.get("confirm_text") or "").strip()
            if not service or not target:
                raise ValidationError(f"actuate action {aid} needs service + target")
            if target not in entity_refs:
                raise ValidationError(
                    f"actuate target {target!r} is not in the item's entity_refs"
                )
            if not service_allowed(service, allowlist):
                raise ValidationError(f"service {service!r} is not in the actuation allowlist")
            if not confirm_text:
                raise ValidationError(f"actuate action {aid} needs confirm_text")
            act.update({"service": service, "target": target, "confirm_text": confirm_text[:500]})
        elif kind == "link":
            url = str(raw.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                raise ValidationError(f"link action {aid} needs an http(s) url")
            act["url"] = url
        out.append(act)
    return out


def normalize_message(payload: dict, allowlist: list[str]) -> dict:
    """Validate + normalize a post_message payload into a stored item dict."""
    title = str(payload.get("title") or "").strip()
    if not title or len(title) > CAP_TITLE:
        raise ValidationError(f"title must be 1..{CAP_TITLE} chars")
    severity = payload.get("severity", "info")
    if severity not in SEVERITIES:
        raise ValidationError(f"severity must be one of {SEVERITIES}")
    category = payload.get("category", "system")
    if category not in CATEGORIES:
        raise ValidationError(f"category must be one of {CATEGORIES}")
    body = str(payload.get("body_md") or payload.get("body") or "").strip()
    if len(body) > CAP_BODY:
        raise ValidationError(f"body too long (max {CAP_BODY} chars)")
    source = payload.get("source") or {}
    if isinstance(source, str):
        source = {"kind": source if source in SOURCES else "manual", "name": source}
    src_kind = source.get("kind", "manual")
    if src_kind not in SOURCES:
        raise ValidationError(f"source.kind must be one of {SOURCES}")
    refs = payload.get("entity_refs") or []
    if not isinstance(refs, list) or len(refs) > CAP_ENTITY_REFS:
        raise ValidationError(f"entity_refs must be a list (max {CAP_ENTITY_REFS})")
    entity_refs = [str(r).strip() for r in refs if str(r).strip()]
    ttl_hours = payload.get("ttl_hours")
    try:
        ttl_hours = float(ttl_hours) if ttl_hours is not None else None
    except (TypeError, ValueError):
        ttl_hours = None
    if ttl_hours is not None and not (0 < ttl_hours <= 24 * 30):
        raise ValidationError("ttl_hours must be within (0, 720]")
    dedupe_key = payload.get("dedupe_key")
    dedupe_key = str(dedupe_key).strip() if dedupe_key else None
    actions = validate_actions(payload.get("actions"), entity_refs, allowlist)
    return {
        "title": title,
        "severity": severity,
        "category": category,
        "body_md": body,
        "source": {"kind": src_kind, "name": str(source.get("name") or src_kind)},
        "entity_refs": entity_refs,
        "ttl_hours": ttl_hours,
        "dedupe_key": dedupe_key,
        "actions": actions,
    }


def is_expired(item: dict, now: datetime) -> bool:
    if item.get("type") == "request":
        return False
    if item.get("status") not in ("active", "snoozed"):
        return False
    exp = item.get("expires_at")
    return bool(exp) and datetime.fromisoformat(exp) <= now


def prune_items(items: list[dict], active_cap: int, archive_cap: int, now: datetime) -> bool:
    """Enforce ring-buffer caps. Mutates `items` in place; returns changed flag.

    Active items are never dropped (they need attention); the OLDEST archived
    items are dropped first when the archive exceeds its cap.
    """
    changed = False
    archived = [i for i in items if i.get("status") in ("acknowledged", "cleared", "expired")]
    archived.sort(key=lambda i: i.get("updated_at") or "")
    while len(archived) > archive_cap:
        victim = archived.pop(0)
        items.remove(victim)
        changed = True
    # Expire anything past TTL first (caller usually does this before pruning).
    return changed


def context_bundle(item: dict, related: list[dict], entity_states: dict[str, str],
                   history: list[dict], draft: str, farm_context: str) -> str:
    """Build the human-readable context bundle for 帶入 AI 對話 (bring to chat)."""
    lines: list[str] = []
    sev = item.get("severity", "info")
    lines.append(f"【訊息】[{sev}] {item.get('title','')}（{item.get('updated_at','')}・{item.get('source',{}).get('name','')}・{item.get('category','')}）")
    body = (item.get("body_md") or "").strip()
    lines.append(f"【內文】{body[:400]}{'…' if len(body) > 400 else ''}")
    refs = item.get("entity_refs") or []
    if refs:
        snap = "、".join(f"{r}＝{entity_states.get(r, '?')}" if r in entity_states else r for r in refs)
        lines.append(f"【相關設備與狀態快照】{snap}")
    if related:
        rel = "、".join(f"[{r.get('severity')}] {r.get('title')}（{r.get('updated_at','')}）" for r in related[:5])
        lines.append(f"【相關訊息（同 dedupe_key 家族）】{rel}")
    if history:
        h = "；".join(f"{h_.get('time','')} {h_.get('text','')}" for h_ in history[:5])
        lines.append(f"【動作歷史】{h}")
    if draft:
        lines.append(f"【使用者指示】{draft}")
    if farm_context:
        lines.append(f"【農場情境】{farm_context}")
    lines.append("請依據以上上下文與我的後續訊息協助處理；需要時可呼叫 HA 工具查證。")
    return "\n".join(lines)


def snooze_until(now: datetime, hours: int) -> datetime:
    return now + timedelta(hours=hours)