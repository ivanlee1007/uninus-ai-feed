"""Constants for the UNiNUS AI Feed integration."""
from __future__ import annotations

DOMAIN = "uninus_ai_feed"
VERSION = "0.12.5"

# --- 多農場綁定（v0.11.0 選項 B：config subentries）---
# 一個 config entry＝共用 AI 後端＋全域設定；每個農場＝一條 "farm" subentry。
# 跟隨 OpenCWB 多作物 subentry 架構：stable ID 不依名稱／索引、允許同名。
SUBENTRY_TYPE_FARM = "farm"
CONF_FARM_ID = "farm_id"          # subentry data：穩定 ID（farm-xxxx，建立時產生）
CONF_FARM_CONTEXT = "context"     # subentry data：位置／作物內容描述（注入 agent 提示詞）
CONF_FARM_ALLOWLIST = "allowlist"  # subentry data：農場級白名單（與全域取交集；空＝用全域）

# --- platforms / static assets ---
STATIC_URL_PATH = "/uninus_ai_feed"
NOTIFY_MODULE = "uninus_ai_feed_notify.js"
CARD_FILE = "uninus_ai_feed_card.js"
CARD_ELEMENT = "uninus-ai-feed-card"
# Lovelace card resource path (auto-registered in storage mode; ?v= busts cache)
CARD_RESOURCE_PATH = f"{STATIC_URL_PATH}/{CARD_FILE}"
CHAT_CARD_FILE = "uninus_ai_chat_panel.js"
CHAT_CARD_RESOURCE_PATH = f"{STATIC_URL_PATH}/{CHAT_CARD_FILE}"
# 這支整合會自動註冊為 Lovelace resource 的所有卡片模組（主 feed 卡片＋AI
# 對話面板）。收斂與移除都迭代這份清單。
CARD_RESOURCE_PATHS = (CARD_RESOURCE_PATH, CHAT_CARD_RESOURCE_PATH)
MARKDOWN_MODULE = "uninus_ai_feed_md.js"

# --- services ---
SVC_POST_MESSAGE = "post_message"
SVC_ACKNOWLEDGE = "acknowledge"
SVC_SNOOZE = "snooze"
SVC_RESTORE = "restore"
SVC_CLEAR = "clear"
SVC_REQUEST_AI = "request_ai"

# --- websocket commands ---
WS_LIST = "uninus_ai_feed/list"
WS_SNAPSHOT = "uninus_ai_feed/snapshot"
WS_EXECUTE_ACTION = "uninus_ai_feed/execute_action"
WS_START_CHAT = "uninus_ai_feed/start_chat"
WS_CHAT_LIST = "uninus_ai_feed/chat_list"
WS_CHAT_CREATE = "uninus_ai_feed/chat_create"
WS_CHAT_SEND = "uninus_ai_feed/chat_send"
WS_CHAT_RESOLVE_PROPOSAL = "uninus_ai_feed/chat_resolve_proposal"
WS_CHAT_DELETE = "uninus_ai_feed/chat_delete"

# --- events ---
EVENT_ITEM = "uninus_ai_feed_event"          # op + item summary (module/card refresh)
EVENT_REQUEST = "uninus_ai_feed_request"     # request status changes
EVENT_CHAT_DONE = "uninus_ai_feed_chat_done"    # chat 回應完成（面板整棵刷新）
EVENT_CHAT_CHUNK = "uninus_ai_feed_chat_chunk"  # chat 串流累計文字（v0.9.0；面板增量渲染）
EVENT_CHAT_CREATED = "uninus_ai_feed_chat_created"  # v0.12.1：chat 建立完成（面板立即選取＋刷新）

# --- 提議：過期與通知（v0.10.0 確認模式細化）---
PROPOSAL_TTL_HOURS_DEFAULT = 24                # pending 提議自動過期期限（0＝不過期）
PROP_NOTIFY_PREFIX = "uninus_ai_feed_proposal"   # persistent_notification id 前綴（每 session 一條）

# --- storage ---
STORAGE_KEY = f"{DOMAIN}_feed"
STORAGE_VERSION = 1
ACTIVE_CAP = 200        # max retained active items (ring buffer)
ARCHIVE_CAP = 500       # max retained acknowledged/cleared/expired items
PRUNE_INTERVAL_SEC = 900

# --- enums ---
SEVERITIES = ("info", "warning", "critical")
SEVERITY_LABELS = {"info": "資訊", "warning": "警告", "critical": "緊急"}
CATEGORIES = ("irrigation", "climate", "device", "pest", "insight", "system")
ACTION_KINDS = ("feedback", "ack", "actuate", "link", "snooze")
STATUSES = ("active", "snoozed", "acknowledged", "cleared", "expired")
SOURCES = ("agent", "cron", "automation", "manual")
REQUEST_STATUSES = ("queued", "processing", "done", "failed")

# --- defaults ---
DEFAULT_TTL_HOURS = 72
DEFAULT_SNOOZE_HOURS = 1
SNOOZE_CHOICES = (1, 2, 8)
# Write-path abuse control: max post_message / request_ai calls per minute
# (per source key and globally). 0 disables. Runaway agent loops are the risk;
# legitimate cron health checks post a handful per hour.
RATE_LIMIT_PER_MIN_DEFAULT = 60
RATE_LIMIT_PER_MIN_MAX = 600
POPUP_POLICY_DEFAULTS = {"critical": "dialog", "warning": "toast", "info": "toast"}
DEFAULT_ALLOWLIST = [
    "switch.turn_on",
    "switch.turn_off",
    "fan.turn_on",
    "fan.turn_off",
    "fan.set_preset_mode",
    "fan.set_percentage",
]

# --- hardcoded denylist prefixes (never exposable as AI-proposed actuation) ---
DENYLIST_PREFIXES = (
    "homeassistant.",
    "hassio.",
    "supervisor.",
    "recorder.",
    "update.",
    "shell_command.",
    "python_script.",
    "system_log.",
    "persistent_notification.",
    "lovelace.",
    "config.",
    "frontend.",
    "history.",
    "logbook.",
    "search.",
    "stream.",
    "ffmpeg.",
    "tts.",
    "meter.",
    "water_heater.",  # safety-critical heating; extend per site policy
    "climate.set_humidity",  # fine-grained climate writes stay out by default
)

# --- validation caps ---
CAP_TITLE = 200
CAP_BODY = 8000
CAP_LABEL = 60
CAP_ENTITY_REFS = 10
CAP_ACTIONS = 8
CAP_HISTORY = 20
CAP_PROMPT = 4000

# --- persistent notification ---
NOTIF_ID_PREFIX = f"{DOMAIN}_"

# --- mirror bridge (soft dependency on ha_notification_center) ---
MIRROR_DOMAIN = "ha_notification_center"
MIRROR_PUSH_SERVICE = "push_notification"