# UNiNUS AI Feed — 設計規範（SPEC）

> 版本：v1.0（設計凍結）・ 2026-12-30
> 狀態：P1 後端已實作（本 repo），前端 P1 已實作待 .223 驗證
> 關聯：[hermes-ha-addon](https://github.com/WolframRavenwolf/hermes-ha-addon)（AI 後端）、
> [hermes-ha-integration](https://github.com/WolframRavenwolf/hermes-ha-integration)（會話連續性佐證）、
> [ha-notification-center](https://github.com/ivanlee1007/ha-notification-center)（鏡像橋物件）

---

## 1. 專案定位與目標

讓 AI agent（Hermes Agent ＋本地端 LLM，經 hermes-ha-addon 運行）能**隨時**把農場診斷與
各式訊息寫入 Home Assistant，並由三個層級觸達使用者：

1. **卡片層**（Lovelace 卡片）：農場場內的管理面——完整 feed、篩選、已知悉、還原、清除、
   動作按鈕、回覆 AI、帶入 AI 對話、動作歷史。
2. **全域通知層**（瀏覽器級模組）：任何 HA 頁面都看得到——緊急訊息置中對話框、
   警告／資訊右上提示條堆疊。
3. **鈴鐺層**（persistent_notification）：跨重整、跨分頁、可稽核的最後防線。

反向通道：使用者可以從任何訊息**回覆 AI（客制指示）**（一次性任務）或
**帶入 AI 對話**（多輪長對話 session），形成 feed→AI→feed 閉環。

## 2. 架構總覽

```
┌────────────────────────── Home Assistant (.223) ──────────────────────────┐
│                                                                            │
│  uninus_ai_feed 整合（本 repo）                                             │
│  ├─ 服務層：post_message / acknowledge / snooze / restore / clear /        │
│  │          request_ai          ← agent・automation・手動 共用單一寫入路徑   │
│  ├─ 儲存層：FeedStore（HA Store 持久化、環形緩衝、dedupe_key 就地更新）      │
│  ├─ WS API：list / snapshot / execute_action / start_chat                  │
│  ├─ 實體層：sensor.uninus_ai_feed・binary_sensor 緊急訊息/任何未結訊息        │
│  ├─ 鈴鐺層：persistent_notification（緊急/警告自動建立、結案自動解除）         │
│  ├─ 模組註冊：frontend.add_extra_js_url → www/uninus_ai_feed_notify.js      │
│  └─ 鏡像橋（軟依賴）：→ ha_notification_center.push_notification            │
│                                                                            │
│  前端                                                                        │
│  ├─ 全域通知模組（任何頁面）：置中對話框＋提示條堆疊＋回覆 AI＋帶入對話          │
│  └─ Lovelace 卡片（uninus-ai-feed-card）：完整管理面                         │
└────────────────────────────────────────────────────────────────────────────┘
        ▲ REST/WS（post_message 等）              │ request_ai 推送（/v1/）
        │                                        ▼
┌───────────────────┐                  ┌──────────────────────────┐
│ Hermes Agent      │◀── 結果回報 ───────│ hermes-ha-addon          │
│ （本地端 LLM）     │    post_message   │ ・/v1/ OpenAI 相容 API    │
│ ・cron 排程健檢    │                  │ ・X-Hermes-Session-Id     │
│ ・plugin 工具     │                  │ ・Webapp（對話窗口）        │
└───────────────────┘                  └──────────────────────────┘
```

**單一寫入路徑原則**：agent、automation、手動全部走同一組整合服務；所有寫入經過同一條
後端驗證（嚴重性/分類列舉、尺寸上限、動作白名單＋黑名單＋目標限 entity_refs＋確認文字）。

## 3. 決策記錄（A–L，全數使用時凍結）

| # | 決策 | 內容 | 理由/備註 |
|---|------|------|-----------|
| A | 色票語系 | 沿用現有 UNiNUS 卡片語系 | 不另發明；mockup 已驗收 |
| B | 分類 | 六類：灌溉/環境/設備/病蟲害/AI 洞察/系統，開放列舉可加 | 覆蓋農場診斷光譜 |
| C | 橫幅 | 預設收合＋「+N」展開 | 使用者偏好 compact UI |
| D | 診斷按鈕 | 卡片標題列「請 AI 立即診斷」，管理員限定 | request_ai 全場健檢 |
| E | 已收悉區 | 還原按鈕放著 | 誤觸救回 |
| F | 觸控目標 | 按鈕 ≥44px（實作 ≥34–36px＋間距，.223 實機複驗幾何） | 行動裝直觸 |
| G | 彈層政策 | Options「彈層政策」逐級可調（對話框/提示條/關） | 使用者可調整是否要彈 |
| H | 設備控制 | 窄白名單起步（灌溉/除濕/風機類服務），Options 逐項擴充；黑名單硬編碼 | AI 是本地端 LLM，誤判機率高→邊界窄起步 |
| I | 呈現分流 | 緊急＝置中對話框；警告以下＝右上提示條堆疊 | 嚴重性分層不打擾 |
| J | 載入重現 | 不要（重整/載入不自動彈未結緊急） | 鈴鐺＋卡片已 sufficient |
| K | 延後時數 | 預設 1 小時，可改 2/8（Options 亦可改預設） | snooze 語意 |
| L | 對話窗口 | **目標使用者可選**（v0.12.0 選項 C）：Options `ai_chat_target`＝panel（預設、內建面板、永遠可用）／webapp（Hermes Webapp 新窗口）；卡片與通知「帶入 AI 對話」依它路由 | Webapp 在 aarch64 易 OOM＋需設 URL；面板永遠可用＋帶提議／確認／農場整合 |
| Q1 | automation 可呼叫 | 是——所有服務註冊進 services.yaml＋服務描述；binary_sensor 可當觸發器 | 統一服務路徑 |
| Q2 | 人工反向觸發 | 是——request_ai 通道（卡片 ⚡/回覆 AI/automation 排程皆可觸發）；推送（/v1/）＋輪詢雙路 | agent→HA 方向已通 |
| Q3 | 卡片仍存在 | 是——三層的第①層管理面，與彈窗互補不取代 | — |
| Q4 | 與 ha-notification-center 重疊 | 重疊僅在 feed 管理層（四到五成）；**定案路線 1**：獨立整合＋緊急訊息鏡像橋（軟依賴、Options 開關），不改動 notification-center 程式碼；長期收斂為 **UNiNUS Notification Hub**（v2 願景） | 見 §9 |

## 4. 資料模型

### 4.1 訊息項目（type=message）

```json
{
  "id": "193f2a4c6d0-xxxxxxxxxx",
  "type": "message",
  "status": "active | snoozed | acknowledged | cleared | expired",
  "severity": "info | warning | critical",
  "category": "irrigation | climate | device | pest | insight | system",
  "title": "Z2 土壤濕度持續下降",
  "body_md": "根區濕度 6 小時內自 31% 降至 24%…（支援 Markdown，上限 8000 字元）",
  "source": {"kind": "agent | cron | automation | manual", "name": "Hermes Agent"},
  "entity_refs": ["sensor.soil_moisture_z2", "switch.irrigation_z2"],
  "dedupe_key": "soil_low:z2",
  "ttl_hours": 72,
  "expires_at": "2027-01-02T12:00:00+08:00",
  "actions": [
    {"id": "a1", "kind": "actuate", "label": "現在灌溉 Z2",
     "service": "switch.turn_on", "target": "switch.irrigation_z2",
     "confirm_text": "即將開啟 switch.irrigation_z2"},
    {"id": "a2", "kind": "ack", "label": "已知悉"},
    {"id": "a3", "kind": "feedback", "label": "回報處理結果"},
    {"id": "a4", "kind": "link", "label": "開啟裝置頁", "url": "https://…"},
    {"id": "a5", "kind": "snooze", "label": "延後"}
  ],
  "history": [{"time": "11:59", "actor": "ivan", "text": "確認「現在灌溉 Z2」→ 呼叫 switch.turn_on(switch.irrigation_z2) 成功"}],
  "created_at": "…", "updated_at": "…", "update_count": 1
}
```

**dedupe_key 就地更新**：同鍵的 active/snoozed 項目再次 post 時**更新內容**（updated_at、
update_count+1、重設 expires_at）而不是新增訊息；前端以 id+updated_at 做打擾去重。

### 4.2 處理請求（type=request）

```json
{
  "id": "…", "type": "request",
  "status": "queued | processing | done | failed",
  "title": "回覆 AI：Z2 土壤濕度持續下降",
  "prompt": "幫我把 Z2 灌溉 20 分鐘，兩小時後覆測",
  "linked_item_id": "…",
  "history": […]
}
```

結案機制（v0.3.0）：`post_message` 支援選填 `request_id`——agent 回報結果時帶入請求 id，系統把對應
請求標為 done、寫入 `result_item_id` 連結結果訊息、觸發 `request_status` 事件（卡片顯示「✓ 結果已
回報進 feed」）；請求需為 queued／processing 狀態，否則拒絕本次呼叫。此前 done 終態沒有任何程式碼
路徑（卡片 UI 與 REQUEST_STATUSES 已定義、後端從未寫入），請求會永久停在 processing。

### 4.3 上下文包（帶入 AI 對話）

`runtime.build_context_bundle()` 組合：訊息（嚴重性/標題/時間/來源/分類）＋內文摘要＋
相關設備與**當下狀態快照**＋相關訊息（同 dedupe_key 家族）＋動作歷史＋使用者指示（輸入框
內容）＋農場情境（Options `farm_context`）＋結尾指示語。以 `X-Hermes-Session-Id` 前置寫入
新 session（若已設定 Hermes 端點），並回傳 session 編號與 Webapp URL。

### 4.4 農場綁定（v0.11.0 選項 B：config subentries）

一個 config entry＝共用 AI 後端（Hermes 端點／金鑰／模型）＋全域設定（彈層政策、全域白名單、
速率限制…）；每個農場＝一條 `farm` config subentry（HA 原生 subentry 模式，跟隨 OpenCWB
多作物架構）。subentry data：`farm_id`（stable ID，建立時產生、編輯不變、不依名稱／索引）、
`context`（位置／作物內容描述）、`allowlist`（農場級白名單，逗號分隔）。允許同名（stable ID
才是綁定依據）。

- **標記**：`post_message` 的 `farm` 參數（farm_id 或名稱、大小寫不敏感、無效即
  HomeAssistantError、寫入前驗證）→ 項目 `farm_id`；`request_ai` 跟隨連結項目的農場；
  chat session 帶 `farm_id`（chat_create 參數或沿用項目）。storage `list_items`／`list_chats`
  加 farm 過濾（嚴格：未綁定項目只在「全部」）。
- **安全邊界**：農場級白名單與全域**取交集**（`farm_allowlist_for`）——農場只能收縮、不能
  擴張 entry 權限（交集為空＝該農場禁止一切執行）。提議確認（resolve）用交集後白名單驗證。
- **上下文注入**：各農場 `context` 注入該農場的 agent 提示詞——對話面板（`chat_system_prompt`）、
  帶入對話（`build_context_bundle` 農場優先、無農場回退全域 `farm_context`）、請求送達。
- **向後相容**：無 subentry 時＝單農場 legacy 模式，一切如舊（全域 `farm_context`）。
- **UI**：卡片農場過濾 chip 列（🌾農場名）＋項目農場標籤；面板 session 列農場標籤＋新對話
  農場選擇器（v0.11.1）＋session 清單農場過濾 chip（v0.11.2，與卡片對齊）；通知前綴農場名。
  農場透過 HA 原生 subentry 流程新增／編輯／刪除（設定→整合→UNiNUS AI Feed）。

## 5. 服務、WS 指令、事件、實體

### 5.1 服務（`services.yaml` 有完整描述）

| 服務 | 用途 | 關鍵欄位 |
|------|------|----------|
| `uninus_ai_feed.post_message` | 唯一寫入路徑 | title*、severity、category、body_md、entity_refs、dedupe_key、request_id（v0.3.0 結案）、ttl_hours、actions、source |
| `uninus_ai_feed.acknowledge` | 已知悉（解除鈴鐺/鏡像） | item_id 或 dedupe_key 或 all_active |
| `uninus_ai_feed.snooze` | 延後 | item_id*、hours（1/2/8/24，預設取 Options） |
| `uninus_ai_feed.restore` | 已收悉還原（E） | item_id* |
| `uninus_ai_feed.clear` | 清除 | item_id 或 all_acknowledged |
| `uninus_ai_feed.request_ai` | AI 處理請求（D/回覆 AI/automation 共用） | prompt*、item_id、title |

### 5.2 WebSocket 指令

| 指令 | 用途 | 備註 |
|------|------|------|
| `uninus_ai_feed/list` | 卡片/模組取數 | 篩選＋limit；回傳 items/counts/policy/**is_admin** |
| `uninus_ai_feed/snapshot` | 模組啟動快照 | counts、open_criticals、policy、is_admin、hermes_webapp_url |
| `uninus_ai_feed/execute_action` | **設備控制唯一伺服器端路徑** | 管理員檢查（WS user context）＋白名單重驗證＋目標限 entity_refs＋實體存在檢查＋記入動作歷史 |
| `uninus_ai_feed/start_chat` | 帶入 AI 對話（L） | 建上下文包＋session 前置寫入＋回傳 session_id/webapp_url/context_md |

### 5.3 事件

- `uninus_ai_feed_event`：`{op, item(摘要), detail?}`；op ∈ posted / updated / acknowledged /
  snoozed / restored / cleared / expired / action_executed / chat_started / request_queued /
  request_status。卡片與全域模組以此驅動即時更新。
- 實體：`sensor.uninus_ai_feed`（state＝active 數；屬性含各級計數/最後更新/最新 5 筆摘要）、
  `binary_sensor.uninus_ai_critical`、`binary_sensor.uninus_ai_feed_any`（automation 觸發器，Q1）。

## 6. 安全模型（決策 H 的完整實作）

1. **寫入驗證**（post_message 時）：動作 kind 列舉；`actuate` 必須同時滿足
   ①服務符合白名單（Options `device_allowlist`，預設 switch/fan 開關類）
   ②不在硬編碼黑名單（homeassistant.*、hassio.*、update.*、shell_command.*、water_heater.* 等，
   **黑名單優先於白名單**）③目標必須在該訊息的 entity_refs 內 ④必須有 confirm_text。
   任一不合 → 整則 payload 拒收（ServiceValidationError）。
2. **按壓時重驗證**（execute_action WS）：管理員檢查（WS context user→is_admin）、
   白名單以**當下** Options 重算、目標限 entity_refs、實體存在檢查；全部通過才呼叫服務；
   成敗都記入該訊息動作歷史（稽核）。
3. **意圖區分**：使用者輸入的文字＝使用者意圖（agent 以其權杖執行＋稽核）；
   AI 提議的按鈕＝模型輸出（受上述白名單約束）。「確認模式」已於 v0.10.0 實作：Options
   `propose_only_mode` 開啟時，start_chat 帶入與 request_ai 送達的 system prompt 附加
   「只提議不執行」嚴格指示（對話面板的提示詞本來就要求只提議）；硬隔離另可限制
   agent 權杖的服務權限（部署面）。
3b. **提議生命週期（v0.10.0）**：pending 提議超過 `proposal_ttl_hours`（預設 24、
   0＝不過期）自動標記 expired（chat_list 掃描、冪等）；expired 與已結案提議同樣
   失去確認資格（resolve 拒非 pending）。有新提議時發 persistent_notification
   （每 session 一條、可覆寫），無 pending 時冪等撤除——面板沒開也收得到。
4. **權杖**：agent 用專用、可撤銷的 long-lived access token（只給本整合所需服務權限）。
5. **前端渲染**：所有項目文字以 textContent 建立（結構上免疫 XSS）；body_md P1 以純文字
   呈現（Markdown 渲染列 P2，實作時必須 sanitize）。
6. **關閉≠已知悉**：對話框關閉/提示條消失不改 status；只有明確按「已知悉」或延後才變更。

## 7. AI 接入（hermes-ha-addon ＋本地端 LLM）

- **寫入方向（agent→HA）**：add-on 既有 `hass_url`＋`homeassistant_token`，agent 直接
  REST `POST /api/services/uninus_ai_feed/post_message`。建議加一支 plugin 工具＋skill
  紀律（標題簡短、severity 正確、entity_refs 帶齊、dedupe_key 沿用）。
- **排程健檢**：add-on cron（30–60 分鐘）跑全場檢查→post_message。
- **request_ai 送達**：設定 `hermes_base_url` 時，整合背景推送到
  `{base}/v1/chat/completions`（OpenAI 相容，帶 system 指示＋上下文包＋請求）；
  未設定或失敗時保持 queued，等 agent 輪詢或手動處理（雙路容錯）。
- **結果閉環**：agent 處理完以 post_message 回報（建議沿用同一 dedupe_key 就地更新），
  request 狀態以事件回前端（已排隊→處理中→已完成）。

## 8. 帶入 AI 對話（L：混合）

- 四處觸發點：緊急對話框、卡片項目明細、完整視圖、橫幅——「💬 帶入 AI 對話」。
- 流程：先顯示**上下文包預覽**（§4.3）→ 確認 → `start_chat` 建 session（前置寫入）→
  複製上下文到剪貼簿＋開啟 Webapp（若已設定 URL）→ 項目上留「繼續對話（session-xxxx）」入口。
- **方案 1（預設）**：Hermes Webapp 新窗口（`hermes_webapp_url`）——功能完整、零聊天 UI 開發。
  直接指定 session 的 deep link 格式待 .223 實機確認；不支援時後備：agent 在 session 內
  開場認領＋卡片顯示 session 編號。
- **方案 2（二期）**：HA 內建「AI 對話」面板（側邊欄、session 清單＋聊天視圖），
  管線已被 hermes-ha-integration 證明（串流回應、`X-Hermes-Session-Id` 複用）。

## 9. ha-notification-center 鏡像橋（Q4 路線 1）

- notification-center 是**狀態驅動**通知中心（binary_sensor 來源、自動解除、延後、
  緊急重複推送、Email/手機推送）；本整合是**訊息驅動** AI 診斷 feed。重疊僅在
  feed 管理層（三級分類/已知悉/延後/自動過期/卡片顯示）。
- **鏡像橋**：Options `mirror_enabled` 開啟後，緊急/警告訊息額外呼叫
  `ha_notification_center.push_notification`（source_id=`ai_feed_<id>`、auto_clear 對映 TTL），
  借用其手機/Email/重複推送通道；**軟依賴**——notification-center 未安裝/未載入時只記
  debug log，不影響主流程。**不改動 notification-center 一行程式碼**。
- **長期願景（v2）**：統一為 **UNiNUS Notification Hub**——本整合為 AI 訊息源之一，
  與 notification-center 等源斂聚到統一 Hub（屆時鏡像橋轉正為 Hub 適配器）。

## 10. 前端實作

- **全域通知模組**（`www/uninus_ai_feed_notify.js`）：經 `frontend.add_extra_js_url` 註冊，
  任何 HA 頁面載入。訂閱 `uninus_ai_feed_event`；依 Options 彈層政策分流
  （緊急→置中對話框；警告/資訊→右上提示條堆疊：最多 3 則、12 秒自動消失、懸停暫停、
  點擊升級置中）；對話框含動作按鈕（actuate 需確認框顯示精確 service+target）、
  回覆 AI 區、帶入 AI 對話區、關閉（X/ESC/遮罩，關閉≠已知悉）；不搶焦點（使用者在輸入時
  延遲 10 秒）；J=off：載入不自動彈（僅快照供政策/管理員狀態）。
- **卡片**（`www/uninus_ai_feed_card.js`，`uninus-ai-feed-card`）：標題列（含 ⚡ 診斷按鈕，
  管理員限定）、緊急橫幅收合＋N、嚴重性/分類篩選 chips、清單（展開→內文/實體 chips/
  動作/回覆 AI/帶入對話/動作歷史）、已收悉區（還原＋全部清除 inline 確認）、事件驅動＋
  60 秒輪詢（generation guard 防 stale render）。Lovelace resource：
  `/uninus_ai_feed/uninus_ai_feed_card.js?v=<VERSION>`（type: module）。
  自動註冊 resource 列 P2（需先對 .223 的 HA 2026.12.3 resource manager API 實機驗證，
  避免重蹈 dashboard 配置覆蓋事故）。

## 11. 儲存與生命週期

- HA Store 持久化（`uninus_ai_feed_feed`）；active 上限 200、已結案上限 500（環形緩衝，
  最舊已結案先丟）；TTL 預設 72 小時（Options 可改 1–720）；maintenance 每 15 分鐘＋
  載入時執行一次：過期→expired（解除鈴鐺）＋緩衝修剪。
- snooze 不延長 TTL（絕對過期語義）；restore 只允許已已知悉→active。
- 原子性：每次變更後 `async_save()`；Store 寫失敗會拋錯（不靜默吞掉）。

## 12. 實作狀態與階段

- **P1（本 repo，已提交）**：後端全量（const/validation/storage/runtime/api/__init__/
  config_flow/sensor/binary_sensor/services.yaml/translations）；前端 P1（全域模組＋卡片）；
  單元測試 17 支（驗證/安全核心）。
- **P1.5（完成，2026-12-30）**：.223 部署驗證已於 v0.1.0–v0.1.2 閉環（REST/WS 探針、實體、
  彈窗/提示條/鈴鐺三層 E2E、鏡像橋軟依賴路徑）；卡片 POPUP 完整視圖已對齊 mockup；
  CI 已建立（verify＋card＋hassfest 三 legs）。
- **P2（部分完成，2026-12-30，v0.2.0）**：Markdown 安全渲染（共用模組 `uninus_ai_feed_md.js`，
  結構性 XSS 免疫：token 解析＋createElement/textContent、http/https only、innerHTML 封鎖測試）、
  Lovelace resource 自動註冊（移植 device-monitor-center v0.8.12 收斂模式：bounded retry、
  own-host ownership、storage-mode gating、?v= 收養/去重/就地升級、解除安裝零殘留）、
  rate limit（post_message／request_ai 每來源＋全局滑動視窗，`rate_limit_per_min` Options，0＝關閉）。
  **仍列 P2 延期**：HA 內建 AI 對話面板（方案 2，v0.4.0 已建）、確認模式細化（現行 actuate 已含確認框＋
  按壓重驗證，細化需求待使用者明示）、Webapp deep link（格式待 add-on 實機確認；後備路徑已實作）、
  多農場/多作物綁定（單 entry 架構擴張，屬結構變更）。
- **P2 驗證收尾＋請求生命週期補完（2026-12-31，v0.3.0）**：.223 實機 §13 驗證收尾（速率限制 E2E、
  鏡像橋 E2E、request_ai 端點送達、start_chat 工作階段填充、Options 重載 ×3 穩定、XSS 安全渲染、
  卡片視覺驗證）；post_message 新增 `request_id` 結案——修復請求 done 終態無任何程式碼路徑的問題
  （§4.2；送達提示詞本就含 request_id 但從未接通）。
  **仍列 P2 延期**：HA 內建 AI 對話面板（方案 2，需先過設計預覽門；v0.4.0 已建）、確認模式細化（待使用者明示）、
  Webapp deep link（機制已查明：一次性 launch ticket＋`/webapp/launch#fragment`，見 §15；
  實作待 add-on 部署後實機確認）、多農場/多作物綁定（結構變更）。
- **P2 收尾＋串流（2027-01-01，v0.8.0／v0.9.0）**：chat session 刪除（`chat_delete` WS
  指令＋面板兩段式內聯確認）；SSE 串流對話（`hermes_chat_stream`＋`chat_chunk` 事件＋
  面板增量渲染，端點不支援時自動後備完整讀取）。**Webapp deep link 調查結案**——原始碼
  級確認（hermes_cli/web_routers/webapp.py）：launch ticket 僅在程序內簽發（CLI 開瀏覽器
  經 argv 帶入）、無外部 HTTP 簽發端點；window-ticket 簽發雖需 Bearer 但兌現
  （/webapp/window-session）要求同源 Origin、launch ticket 另限「server 使用者擁有之
  連線」；credentials 只經 sessionStorage 進瀏覽器、明確不進 URL——整合端無從構成可
  分享之 session deep link。§8 方案 1 後備已實作（feed 卡「帶入 AI 對話／繼續對話
  （session-xxxx）」＋複製上下文＋開啟 Webapp）。確認模式細化已於 v0.10.0 完成
  （提議鈴鐺通知＋TTL 過期＋propose_only_mode 只提議開關，見 §6.3b）。
  多農場綁定已於 v0.11.0 實作（選項 B config subentries，見 §4.4）。
- **P3（v2 願景）**：UNiNUS Notification Hub 統一層。

## 13. 驗證計畫（.223，僅此環境）

1. HACS 自訂 repo 安裝（或手動複製 custom_components＋www）→ 重啟（Supervised：
   `homeassistant.restart` 可用）。
2. REST/WS 探針：post_message（各嚴重性＋dedupe 就地更新＋非法 payload 拒收）、
   acknowledge/snooze/restore/clear、request_ai（無端點→queued；有端點→processing）、
   execute_action（非管理員拒絕、黑名單拒絕、目標外拒絕、正常路徑＋歷史）。
3. 實體狀態與事件 fires 查核（WS 讀回為準）。
4. 前端：模組加載（任何頁面）、政策分流、對話框/提示條行為、卡片渲染與互動——
   視覺驗證交使用者瀏覽器（agent session 無法渲染 lovelace 視圖，既有教訓）。
5. 鏡像橋：開 mirror_enabled＋notification-center 在場→push 到達；移除→主流程不受影響。

**驗證結果（2026-12-31，.223，v0.2.1→v0.3.0）**：

1. 速率限制 E2E：`rate_limit_per_min=2` 突發 ×5 → 2 接受／3 拒絕（錯誤訊息含重試秒數）。✓
2. 鏡像橋 E2E：`mirror_enabled`＋critical → `sensor.notification_feed` 收到 `ai_feed_<id>`
   （priority critical）；主流程項目同時在場、不受影響。✓
3. request_ai 端點送達：`hermes_base_url` 指向真實 OpenAI 相容端點 → 狀態 processing、
   歷史「已送達 agent（HTTP 200），等待結果回報」。✓
4. start_chat 工作階段填充：`seeded=true`、session `uninus-<hex>` 建立、history 寫入。✓
5. Options 重載穩定性：3 次 options 變更 → 3 次 reload，entry 皆保持 loaded
   （v0.2.1 已修 `async_on_unload(task.cancel)` 造成的 failed_unload）。✓
6. XSS 安全渲染：`<script>` 測試字串以純文字呈現、`window.__uaf_xss` 未執行。✓
7. 卡片視覺驗證：標題／未結數／過濾徽章／項目清單／頁腳版本皆正常。✓

 Options 流程 REST 備忘（2026.12）：POST body 為**扁平欄位**（非 `{user_input: …}` 包裝）——
 2026.12 的 flow resource view 把整個 body 當 user_input 交給 flow schema 驗證，包裝鍵會報
 「not a valid option at 'user_input'」。

## 14. Mockup 索引（設計產物，已驗收）

| 檔案 | 內容 |
|------|------|
| `docs/mockups/card-v0.2.html` | 卡片層完整原型（橫幅/chips/清單/動作/回覆 AI/帶入對話/已收悉/清除/POPUP/定案記錄） |
| `docs/mockups/global-notify-v0.4.html` | 全域通知層原型（對話框/提示條堆疊/政策/延後 chips/鈴鐺/回覆區/上下文包預覽/定案記錄） |

兩檔皆為淺/深雙主題、440/320/240px 響應式、零溢出驗證通過。

## 15. 已知限制與後續功課

- ~~body_md 以純文字呈現~~ v0.2.0 已渲染 Markdown 安全子集（區塊：圍欄代碼/標題/清單/引用/
  分隔線/段落；行內：粗體/斜體/刪除線/行內碼/http(s) 連結/跳脫字元；無表格、無圖片、
  無裸網址自動連結、無底線斜體——避免破壞 entity id 文字；超出子集為純文字）。
- ~~Webapp deep link（直接指定 session）格式待實機確認~~ v0.9.0 調查結案（原始碼級，
  hermes_cli/web_routers/webapp.py）：launch ticket 僅程序內簽發（`mint_launch_ticket`
  給 CLI 開瀏覽器經 argv 帶入）、無外部 HTTP 簽發端點；window-ticket 簽發（Bearer 可
  呼叫）但兌現要求同源 Origin、launch ticket 另限 server 使用者連線；credentials 只經
  sessionStorage 進瀏覽器（註解明示 never into a URL）。**結論：整合端無從構成可分享
  之 session deep link**——維持 §8 方案 1 後備（agent 開場認領＋卡片顯示 session 編號＋
  複製上下文＋開啟 Webapp origin），已實作。
- ~~Lovelace resource 自動註冊未做~~ v0.2.0 已做（僅 storage mode；YAML mode 跳過並記警告，
  手動方式保留為 fallback；收斂語意見 README「卡片」節）。
- ~~rate limit~~ v0.2.0 已做（寫入路徑滑動視窗）；確認模式細化 v0.10.0 已做、多農場綁定
  v0.11.0 已做（選項 B config subentries，見 §4.4）。
- ~~卡片 P1 未含完整 POPUP 時間軸~~ v0.2.0 已對齊 mockup（⤢ 完整視圖：全文 Markdown＋
  dedupe/過期/更新次數＋相關設備＋全部動作＋完整動作歷史；ESC/遮罩/✕ 關閉，關閉≠已知悉）。
- ~~請求 done 終態無程式碼路徑~~ v0.3.0 已修：post_message `request_id` 結案（§4.2）。此前卡片 UI
  與 REQUEST_STATUSES 已定義 done、送達提示詞也含 request_id，但後端從未接通——請求會永久停在
  processing（agent 未回報或無 agent 時尤然）。
- ~~服務回傳值未經 REST 暴露~~ v0.3.2 已修：六支服務註冊時宣告
  `supports_response=SupportsResponse.OPTIONAL`，REST `?return_response=true`（blocking）
  即回傳 handler 的 dict（post_message 的 `item_id`／`created`／`closed_request_id`、
  request_ai 的 `request_id` 等）；未要求回傳的呼叫（automation／卡片／WS）行為不變
  （選 OPTIONAL 而非 ONLY，避免強制既有 fire-and-forget 呼叫端）。
- Webapp deep link 機制（2026-12-31 查明）：hermes-agent webapp 採一次性 launch ticket——
  `launch_link(origin, ticket, query)` → `{origin}/webapp/launch#ticket=…&query=…`
  （hermes_cli/web_routers/webapp.py）；ticket 須由 server 端簽發（30–60s TTL、一次性），
  前端無法自構。實作待 add-on 部署後實機確認簽發端點。