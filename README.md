# UNiNUS AI Feed

Home Assistant 自訂整合：讓 AI agent（[hermes-ha-addon](https://github.com/WolframRavenwolf/hermes-ha-addon)＋本地端 LLM）隨時把農場診斷與訊息寫入 HA，並經三層觸達使用者——**Lovelace 卡片**（管理面）、**瀏覽器級全域彈層**（任何頁面）、**鈴鐺**（跨重整）。支援已知悉/延後/還原/清除、AI 提議的設備控制（窄白名單＋確認框＋管理員＋按壓重驗證）、**回覆 AI（客制指示）**與**帶入 AI 對話**（多輪長對話 session）。

**v0.12.5**（修復：變更檢測指數紋排除 server_time）：v0.12.4 的 `_refresh` 變更檢測因 WS 回應含每次呼叫都變的 `server_time` 而永不命中（選取仍會被輪詢清掉）；現以 replacer 排除。harness 實測：相同回應跳過重建、選取持續。

**v0.12.4**（修復：滑鼠無法選取訊息文字）：sections 檢視（hui-sections-view）對整個檢視設 `user-select:none`，卡片／對話面板內所有文字因此無法用滑鼠選取；加上卡片列的 click→`_render()` 會在 mouseup 後清掉選取。修復：① `:host` 明示 `user-select:text` 覆寫繼承的 none；② 拖曳（>6px）click filter——選取拖曳不再誤觸展開/POPUP；③ `_refresh` 變更檢測——server 資料相同即跳過重建，選取得以持續。通知彈窗同補選取規則。177 式通過。

**v0.12.3**（鏈結實測收尾：就地更新留史＋回報路徑後援）：.224 全鏈實測確認 request_ai→agent→post_message 封閉鏈已通（請求結案 done、body_md 完整入庫）。兩個懸案結案：probe 訊息＝agent 自身的 transport 測試（非外來程序）；模擬 P-01 訊息＝被 probe 沿用 dedupe_key 就地覆蓋後清除（非刪除 bug——store 從無刪除 active 項目的路徑）。修補兩個缺口：(1) dedupe 就地更新在標題／嚴重性改變時留一筆歷史（原內容可追溯；內容相同的例行重貼不記、避免洗掉有意義歷史）；(2) 回報系統提示詞加入 REST 後援——長中文 payload 經 ha_call_service 的參數傳輸會損壞（JSON 解析錯誤，實測耗費 agent 約 10 分鐘探測），提示詞現在直接指示改用 `$HASS_URL` REST API＋Bearer `$HASS_TOKEN` 呼叫同一服務。177 式通過。

**v0.12.2**（熱修：「帶入 AI 對話」按鈕修復）：修復按下「帶入 AI 對話」會卡在「帶入中…」不動、也建立不了對話的問題。原因：通知函式 `_toast` 掛到不存在的 `shadowRoot.body`（值是 undefined）、在 `chat_create` 之前就丟出例外、中斷整個按鈕流程——這個 `_toast` 實作自卡片首個實作就存在、提示從沒成功顯示過、在按鈕流程裡正好攔在 `chat_create` 之前。現在 toast 正確掛到 `shadowRoot`（`:host` 加 `position:relative` 錨定卡片）、按下後正確呼叫 `chat_create` 建立對話。已在瀏覽器實測驗證。170 式通過。

**v0.12.1**（熱修：面板立即刷新）：修復「帶入 AI 對話」建好面板對話後、開著的面板最長要等 60 秒才顯示它的問題（卡片與面板沒有溝通、面板靠 60 秒輪詢）。現在 chat_create 完成時後端發 `uninus_ai_feed_chat_created` 事件、面板收到立即選取＋重載那則對話。170 式通過。

**v0.12.0**（帶入 AI 對話目標可選——選項 C）：Options 新增 `ai_chat_target`（panel／webapp，預設 **panel**）——「帶入 AI 對話」依它路由：**panel** 走 `chat_create(item_id)` 建內建 AI 對話面板對話（前置寫入＋抽設備提議、永遠可用、不需 Webapp 設定，解決 `hermes_webapp_url` 未設或 add-on Web UI 被 OOM 殺時的死路）；**webapp** 維持原有行為（start_chat 建 Hermes session＋開 Webapp）。卡片與全域通知的「帶入 AI 對話」都依目標路由；面板目標建立後提示「已帶入面板」＋引導至面板。新增選項契約測試 2 式；170 式通過。

**v0.11.3**（熱修）：「帶入 AI 對話」前置寫入十餘秒間零回饋（看似無反應）＋http 非安全內容下 `navigator.clipboard` 不可用致複製失敗——按鈕改為立即停用＋「⏳ 帶入中…」＋即時 toast；剪貼簿新增 `execCommand` 備援。

**v0.11.2**（面板 session 農場過濾）：AI 對話面板側欄頂部新增農場過濾 chip 列（全部＋各農場，點擊收窄 session 清單，與 feed 卡行為對齊）；過濾結果為空顯示「這個農場還沒有對話」；農場被刪時自動回全部。補齊面板農場體驗的最後一塊。168 式通過。

**v0.11.1**（面板新對話農場選擇器）：AI 對話面板頁首新增農場下拉（有農場時顯示）——「🌾 未綁定（全域上下文）」或特定農場；新對話綁定所選農場（`chat_create` 帶 `farm_id`），agent 取得該農場上下文。補齊選項 B 的面板 UI 最後一塊（農場綁定不再只從 feed 項目流入）。168 式通過。

**v0.11.0**（多農場綁定——選項 B config subentries）：一個 config entry 重新定位為共用 AI 後端＋全域設定，每個農場＝一條 `farm` config subentry（HA 原生模式，跟隨 OpenCWB 多作物架構：stable ID 不依名稱／索引、允許同名）。`post_message` 新增 `farm` 參數（farm_id 或名稱、無效即報錯）標記訊息；feed 項目／對話 session／提議帶 `farm_id`；卡片新增農場過濾 chip 列＋項目 🌾農場標籤；面板 session 列顯示 🌾農場標籤。農場級白名單與全域取交集（農場只能收縮、不能擴張——安全邊界）；各農場內容描述注入該農場的 agent 提示詞（對話／帶入對話／請求送達）。通知前綴農場名。無 subentry 時＝單農場 legacy 模式（完全向後相容）。新增單元測試 28 式；168 式通過。

**v0.10.1／v0.10.2**（熱修）：提議通知改服務呼叫路徑（`hass.components` API 在目標 HA 版本拋例外致 chat_list 崩潰）＋3 式回歸測試；提議結案動詞依狀態精確（expired 顯示「自動過期」而非誤導的「拒絕」）。

**v0.10.0**（確認模式細化）：①**待確認提議鈴鐺通知**——提議產生時立即發 persistent_notification（面板沒開也看得見），結案／過期／刪除後冪等同步撤除；②**提議過期**——pending 提議超過 `proposal_ttl_hours`（預設 24 小時、0＝不過期）自動標記 expired、失去確認資格（後端結案路徑本就拒非 pending），面板顯示「已過期」膠囊、無按鈕；③**只提議模式**——Options `propose_only_mode` 開關：開啟時 start_chat 帶入與 request_ai 送達的 agent system prompt 附加嚴格指示（對話面板的提示詞本來就要求只提議），面板副標顯示「只提議」。新增過期／指示／通知 id 單元測試 10 式；137 式通過。

**v0.9.1**（串流思考期修正）：實機串流證據發現 agent 思考期（5 秒＋）的空累積事件會提前把思考氣泡換成空氣泡（看起來像凍結）——後端節流器跳過空累積＋前端忽略空文字（雙重防護）。重測 0 空事件。127 式通過。

**v0.9.0**（SSE 串流對話）：對話面板的 agent 回應從「等全文一次跳出」改為串流增量渲染——後端 `hermes_chat_stream` 以 `stream:true` 送請求、解析 SSE 增量並節流（~8 次/秒），經 `uninus_ai_feed_chat_chunk` 事件回報**累計**文字；前端以累計值取代串流氣泡（遺漏事件免疫）、思考氣泡由首塊取代、跟底僅在已黏底時（不拉走歷史閱讀）。`chat_done` 仍為權威結案（持久化＋整棵刷新）。端點不支援串流時自動後備為完整讀取——呼叫端邏輯不變。新增 SSE 解析單元測試（11 式）與事件字面值契約測試；127 式通過。

**v0.8.0**（chat session 刪除）：對話面板 session 清單新增管理員刪除鍵——兩段式內聯確認（✕→「刪除這個對話？」＋確認刪除／取消），破壞性操作留在情境內、不用阻斷對話框；後端新增 `chat_delete` WS 指令（管理員限定、訊息與提議一併移除、立即持久化），契約測試釘住常數值（v0.5.1 遮罩事故回歸防止）。114 式通過。

**v0.7.1**（面板首刷重試）：面板首次刷新若遇瞬態失敗（視圖切換期間 WS 短暫中斷），3 秒後一次性重試——不再停在「離線／空狀態」最長 60 秒；hass 到達前副標顯示「載入中…」而非「離線」。

**v0.7.0**（對話面板視覺升級）：依核准之 mockup v0.2 實作——頁首品牌圖示＋狀態副標（連線指示點、對話數）、訊息角色頭像＋時間戳、動態三段點思考指示、提議卡狀態彩色膠囊＋服務／實體等寬碼框＋≥44px 觸控按鈕＋結案處理人／時間／失敗原因、session 相對時間、卡片化選取態；資料面全用後端既有欄位（`ts`／`actor`／`resolved_at`／`result`）。

**v0.6.1**（捲動修復補丁）：非黏底重渲染恢復原捲動像素位置（v0.6.0 只記錄黏底布林）——歷史閱讀不被新訊息或背景刷新拉走。

**v0.6.0**（對話面板結構修復＋側欄拖曳）：host 改固定高度 `clamp(480px,72vh,860px)`，修復 sections 檢視下卡片無限長高；訊息區內部捲動＋黏底跟底；重渲染保留捲動位置與輸入焦點（hass 更新去抖 400ms）；側欄寬度可拖曳（180–520px、localStorage 持久、雙擊重設、方向鍵微調）。

**v0.5.1**（修復 chat 指令註冊名稱）：`const.py` 的 `WS_CHAT_SEND` 與 `WS_CHAT_RESOLVE_PROPOSAL` 值曾遭編輯管線的遮罩殘留破壞成佔位字串，後端因此把這兩支 chat 指令註冊在錯誤的名稱下——對話面板的送出與「確認執行／拒絕」按鈕自 v0.4.0 起實際無法使用（前端呼叫正確名稱、後端無對應註冊）。還原兩個常數值，並新增 `test_ws_contract.py` 契約測試釘住「前端字面值↔後端註冊」一致性與遮罩殘留掃描，此類事故自此無法溜過測試套件。
**v0.5.0**（chat 內確認卡片——確認模式實作）：agent 在對話中提議設備操作時輸出 `uaf-proposal` 代碼塊，後端解析存為提議（綁 session、狀態 pending）；對話面板渲染提議卡＋「確認執行／拒絕」按鈕（管理員限定——非管理員只看到提示、沒有按鈕）。確認時走與 execute_action 同款安全驗證（allowlist 含 denylist、實體存在、按執行時重驗證），拒絕則記錄；提議狀態（已執行／已拒絕／失敗）顯示在卡上。新增 `extract_proposals` 純函數、chat 提議儲存（add/get/resolve＋上限 50）、`chat_resolve_proposal` WS 指令；系統提示教 agent 提議塊格式。110 式通過。

**v0.4.1**（AI 對話面板資源自動註冊）：資源收斂擴展到對話面板模組——新增 `CARD_RESOURCE_PATHS` 清單（主 feed 卡片＋`uninus_ai_chat_panel.js`）、`_ours` 與收斂函數按路徑參數化、收斂與解除安裝移除都迭代清單。安裝後對話面板的 Lovelace resource 自動註冊（不需手動新增）。97 式通過。

**v0.4.0**（AI 對話面板，方案 2）：HA 內建「AI 對話」面板——session 清單＋聊天視圖。
後端：chat session 儲存（FeedStore、與 feed 同持久化）＋`hermes_chat`（解析 OpenAI 回應取
assistant 完整回覆、`X-Hermes-Session-Id` 複用）＋三支 WS 指令（`chat_list`／`chat_create`／
`chat_send`）＋`chat_done` 事件。前端：`uninus-ai-chat-panel` 卡片（session 清單側邊欄＋聊天
視圖＋輸入框，vanilla HTMLElement＋shadow DOM、與現有卡片一致、跟隨 HA 主題變數）。確認模式
納進系統提示（設備操作只提議、使用者確認後才執行）。v1 非串流（回應一次回來）；串流（SSE
逐塊）列其後加強。93 式通過。

**v0.3.6**（送達逾時策略 C）：送達逾時不再標 failed——維持 processing 延後結案。add-on
冷啟動時第一則可能 120s 內回不來，但 server 端其實還在處理、之後會回報；舊邏輯會立即標
failed（錯殺）。現在逾時（TimeoutError 等）維持 processing、agent 回報時 post_message 正常
結案；其他失敗（連線拒絕、非 200）仍標 failed。80 式通過。

**v0.3.5**（reload bug 修復）：entry reload 後六支服務不再消失。根因（§七 bugs-1）：
`async_unload_entry` 移除服務後，`async_setup_entry` 因 static path 重複註冊（aiohttp 重複加
同一條路由拋錯）而中斷、服務來不及重註冊（WS 指令因 unload 永不註銷而存活、狀態仍顯示
loaded）。修復：服務先註冊（防禦性重註冊）＋static paths 容錯（捕捉並繼續）。新增回歸測試
（模擬 static path 拋錯、驗證服務仍註冊），並確認無修復時測試會失敗。76 式通過。

**v0.3.4**（agent 回報修正）：`AGENT_TASK_SYSTEM_PROMPT` 明確點名 `ha_call_service` 工具——.224
實測發現 request_ai 投遞後 agent 收了請求、也跑了 LLM，唯獨沒呼叫 post_message 回報（對照組：直接
curl 明確指示「呼叫 ha_call_service 工具」就會成功寫進 feed）。原本 system prompt 只說「呼叫
uninus_ai_feed.post_message」、沒點名工具，agent 沒連想到要用 ha_call_service。74 式通過。

**v0.3.3**（送達競態修復）：`_deliver` 不再覆蓋 agent 已結案的 done 終態——先前 agent 的回報
（post_message→done）會先於 hermes_post 的同步 HTTP 回應返回，接著 `_deliver` 收到 200 後無條件
設 processing、把 done 蓋掉（症狀：請求永久停 processing、無法結案）。現在先查終態再寫（成功、
失敗兩邊都守）。.224 閉環實測發現；74 式通過。

**v0.3.2**（REST 回傳值暴露）：六支服務註冊時宣告 `supports_response=OPTIONAL`——REST
`?return_response=true` 現在回傳 handler 的 dict（post_message 的 `item_id`／`created`／
`closed_request_id`、request_ai 的 `request_id` 等），程式化呼叫端（agent）可直接閉環；
未要求回傳的呼叫（automation／卡片／WS）行為不變。74 式通過。

**v0.3.1**（選項回帶修復）：選項流程改用 `add_suggested_values_to_schema` 把 `config_entry.options` 的已存值回帶進表單——修復重開選項只顯示預設值的問題（使用者感知為「設定不會記得」）；選項本身其實一直有存、也由整合套用。新增回帶測試；69 式通過。

**v0.3.0**（P2 驗證收尾＋請求生命週期補完）：post_message 新增 `request_id`——agent 回報結果時帶入
請求 id，系統自動把對應請求結案為 done 並連結結果訊息（修復 done 終態此前無任何程式碼路徑、請求永久
卡在 processing 的問題）；.223 實機 §13 驗證收尾（速率限制、鏡像橋、端點送達、start_chat 工作階段
填充、Options 重載穩定性、XSS 安全渲染全數通過）。

**v0.2.0**（P1.5＋P2 切片）：卡片 POPUP 完整視圖（對齊 mockup）、body_md Markdown 安全渲染
（共用模組，結構性 XSS 免疫）、Lovelace resource 自動註冊（storage mode、版本化 ?v= 收斂、
解除安裝零殘留）、寫入路徑速率限制（post_message／request_ai 滑動視窗，Options 可調）。

完整設計與決策記錄（A–L）見 **[docs/DESIGN.md](docs/DESIGN.md)**；互動原型見 `docs/mockups/`。

## 安裝

### HACS（建議）
1. HACS → 右上方選單 → Custom repositories
2. 加入 `https://github.com/ivanlee1007/uninus-ai-feed`，類別選 **Integration**
3. 安裝「UNiNUS AI Feed」→ 重新啟動 HA
4. 設定 → 裝置與服務 → 新增整合 → **UNiNUS AI Feed**（首次精靈即完整選項表單）

### 手動
複製 `custom_components/uninus_ai_feed/` 到 HA 設定目錄的 `custom_components/`，重新啟動。

### 卡片（Lovelace resource）

**v0.2.0 起自動註冊**：整合啟動時以背景收斂任務把 `/uninus_ai_feed/uninus_ai_feed_card.js?v=<版本>`
註冊進 Lovelace resource（僅 storage mode；YAML mode 會跳過並記警告，改用下方手動方式）。
收斂採「收養＋去重＋就地升級」語意：升級後舊 `?v=` 自動更新、不產生重複項目、外機路徑永不觸碰。

YAML mode 或自動註冊不可用時手動加入（設定 → 儀錶板 → 資源，或 `configuration.yaml`）：

```yaml
lovelace:
  resources:
    - url: /uninus_ai_feed/uninus_ai_feed_card.js?v=0.2.0
      type: module
```

然後在儀錶板加卡片：

```yaml
type: custom:uninus-ai-feed-card
title: AI 農場診斷
max_items: 20
```

## 設定選項（Integration Options）

| 選項 | 預設 | 用途 |
|------|------|------|
| `hermes_base_url` | （空） | Hermes Agent API 端點（如 `http://homeassistant.local:9119`）；設定後 request_ai 會主動推送 |
| `hermes_api_key` | （空） | add-on access password（Bearer） |
| `hermes_model` | `local` | /v1/ 的 model 名稱 |
| `hermes_verify_ssl` | 否 | 自簽憑證時關閉驗證 |
| `hermes_webapp_url` | （空） | 「帶入 AI 對話」開啟的 Webapp URL |
| `ai_chat_target` | `panel` | 「帶入 AI 對話」目標：panel＝內建 AI 對話面板（永遠可用、不需 Webapp）；webapp＝Hermes Webapp（需設 `hermes_webapp_url`） |
| `farm_context` | （空） | 農場情境（分區/作物），會寫進上下文包 |
| `popup_critical` / `popup_warning` / `popup_info` | 對話框/提示條/提示條 | 彈層政策逐級可調（對話框/提示條/關） |
| `reopen_on_load` | 否 | 載時不重現彈層（J） |
| `device_allowlist` | switch/fan 開關類 | 設備控制白名單（逗號分隔，可逐項擴充） |
| `mirror_enabled` | 否 | 鏡像橋：緊急/警告同步推給 ha-notification-center（軟依賴） |
| `ttl_hours` | 72 | 訊息存活小時（1–720） |
| `snooze_default_hours` | 1 | 延後預設（1/2/8） |
| `rate_limit_per_min` | 60 | 寫入速率上限（post_message／request_ai 各自每來源與全局每分鐘次數；0＝關閉） |

## 使用例

### AI agent 寫訊息（add-on 內既有的 hass_url/token 即可）

```bash
curl -X POST http://homeassistant.local:8123/api/services/uninus_ai_feed/post_message \
  -H "Authorization: Bearer <HA_TOKEN>" -H "Content-Type: application/json" \
  -d '{
    "title": "Z2 土壤濕度持續下降",
    "severity": "critical",
    "category": "irrigation",
    "body_md": "根區濕度 6 小時內自 31% 降至 24%，建議立即灌溉。",
    "entity_refs": ["sensor.soil_moisture_z2", "switch.irrigation_z2"],
    "dedupe_key": "soil_low:z2",
    "actions": [
      {"kind": "actuate", "label": "現在灌溉 Z2", "service": "switch.turn_on",
       "target": "switch.irrigation_z2", "confirm_text": "即將開啟 Z2 灌溉"},
      {"kind": "ack", "label": "已知悉"}
    ],
    "source": "agent"
  }'
```

同 `dedupe_key` 的 active 訊息再 post 會**就地更新**（不洗版）。

### automation 觸發（Q1）

```yaml
automation:
  - alias: 緊急訊息 5 分鐘無人處理就加發手機推送
    triggers:
      - trigger: state
        entity_id: binary_sensor.uninus_ai_critical
        to: "on"
        for: "00:05:00"
    actions:
      - action: notify.mobile_app
        data:
          title: AI 診斷 feed 有緊急訊息未處理
```

### 請 AI 處理（request_ai）

卡片「⚡ 請 AI 立即診斷」、每則訊息的「回覆 AI」輸入框、或 automation 排程，全部走
`uninus_ai_feed.request_ai`；設定 `hermes_base_url` 時主動推送給 agent，否則保持 queued
等 agent 輪詢。結果由 agent 以 post_message 回報（沿用 dedupe_key 就地更新；帶 request_id 結案請求為 done）。

### 帶入 AI 對話（L）

每則訊息的「💬 帶入 AI 對話」：上下文包（訊息/設備快照/相關訊息/動作歷史/指示/農場情境）。
目標依 Options `ai_chat_target`（v0.12.0）路由：**panel**（預設）→ `chat_create` 建內建 AI 對話面板對話（永遠可用、不需 Webapp）；**webapp** → 寫入新 Hermes session＋複製上下文＋開啟 Webapp。項目上留「繼續對話」入口。

## 安全模型（摘要）

- AI 提議的設備控制：白名單（Options，預設窄）×黑名單（硬編碼，優先）×目標限該訊息
  entity_refs×確認框×管理員限定×**按壓時伺服器端重驗證**（`execute_action` WS）×全程動作歷史稽核。
- 使用者輸入的文字＝使用者意圖；AI 提議的按鈕＝模型輸出（受白名單約束）。
- 所有前端文字以 textContent 渲染（XSS-safe）；body_md 的 Markdown 渲染為**結構性免疫**：
  解析器只產生 token、渲染器只用 createElement/textContent（測試以 Proxy 封鎖 innerHTML），
  連結只允許 http/https，原始 HTML 標籤一律呈現為純文字。
- 寫入路徑速率限制：post_message／request_ai 各有每來源＋全局滑動視窗（`rate_limit_per_min`，
  0＝關閉），封鎖失控 agent／automation 迴圈洗版。

## 與 ha-notification-center 的關係

重疊僅在 feed 管理層；本整合為**訊息驅動** AI 診斷 feed，可選（Options 開關）把
緊急/警告鏡像到 notification-center 的 `push_notification`，借用其手機/Email/重複推送通道。
軟依賴：未安裝時主流程不受影響。長期願景：UNiNUS Notification Hub（見 DESIGN.md §9）。

## 開發

```
custom_components/uninus_ai_feed/
├── __init__.py        # 服務註冊、前端掛載、resource 自動註冊、maintenance、速率限制
├── api.py             # WS：list/snapshot/execute_action/start_chat（含 md_url 下發）
├── config_flow.py     # 首次精靈＋Options（selector schema）
├── const.py           # 網域/枚舉/預設值/黑名單/版本契約
├── rate_limit.py      # 滑動視窗速率限制器（純函數，無 HA 依賴）
├── runtime.py         # 選項合併、事件、鈴鐺、鏡像橋、Hermes 推送
├── storage.py         # FeedStore（持久化、環形緩衝、dedupe upsert）
├── validation.py      # 純函數驗證層（含安全核心）
├── sensor.py / binary_sensor.py
├── services.yaml / strings.json / translations/
└── www/
    ├── uninus_ai_feed_notify.js  # 全域通知模組（add_extra_js_url）
    ├── uninus_ai_feed_card.js    # Lovelace 卡片（POPUP 完整視圖）
    └── uninus_ai_feed_md.js      # Markdown 安全渲染共用模組（card/notify 共用）
tests/
├── test_validation.py        # 驗證層單元測試（無需 HA）
├── test_rate_limit.py        # 速率限制器單元測試（無需 HA）
├── test_version_contract.py  # 版本契約：manifest == const == card
├── test_card_resource.py     # resource 自動註冊/收斂/解除安裝（fake-hass）
└── markdown.test.cjs         # Markdown 渲染安全測試（node --test tests/）
docs/DESIGN.md                    # 完整設計規範（決策 A–L）
docs/mockups/                     # 已驗收的互動原型
```

## 授權

MIT（見 LICENSE）