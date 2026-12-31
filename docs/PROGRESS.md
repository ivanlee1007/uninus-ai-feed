# UNiNUS AI Feed — 開發進度與交接

> 快照日期：2026-12-31（晚間更新）。給新 session 接手用；隨開發進展更新本檔。
> 設計與決策見 [DESIGN.md](DESIGN.md)；安裝與選項見 [README](../README.md)。

## 一、目前狀態快照

| 項目 | 狀態 |
|---|---|
| 倉庫 | `ivanlee1007/uninus-ai-feed`、分支 `main` |
| 最新版本 | **v0.3.1**（commit `27ceb87`、tag `v0.3.1`） |
| 測試 | **69 passed**（測試 venv：HA 2025.12.0） |
| .222 已裝 | **v0.3.1 已部署並驗證運行中**（Marketplace 倉庫 id `1518131622`；核心重啟後 md_url／resource 皆 `?v=0.3.1`、entry `loaded`、6 服務註冊） |
| .222 E2E | **全數通過**（見下）；僅剩 `hermes_api_key` 待使用者填入 |

## 二、.222 部署與 E2E 驗證記錄（2026-12-31）

**部署**：Marketplace 檔案已為 v0.3.1，但核心程序仍是 v0.3.0（磁碟新、程序舊）→ 經頁內
`hass.callService('homeassistant','restart')` 重啟（已準許）→ 重啟後驗證：WS `uninus_ai_feed/list`
回傳 `md_url=…?v=0.3.1`、lovelace resource 收斂 `?v=0.3.1`、entry `loaded`、
`/api/services` 六服務（post_message／acknowledge／snooze／restore／clear／request_ai）齊全。

**選項設定**（經 REST options flow 提交，`create_entry` 成功）：
- `hermes_base_url` = `https://192.168.1.222:8443`、`hermes_verify_ssl` = false、`hermes_model` = local
- `farm_context` 已清空（**DIAGTEST 已清除**）
- **`hermes_api_key` 留空待使用者填**（add-on access password；秘密、助理不代輸入）
- 回帶驗證：重開選項對話框截圖確認 `hermes_base_url` 已回帶新值、`farm_context` 空（v0.3.1 修復生效）

**dashboard＋卡片**：預設儀表板（首頁）新增第 9 個 view「AI 農場診斷」（path `ai_feed`、
sections 格式、`custom:uninus-ai-feed-card` full-width）；存檔前快照、存檔後讀回比對——
原有 8 個 view 全部 byte-identical、僅尾部附加。卡片渲染驗證：空狀態「目前沒有未結訊息 🌱」、
頁腳 v0.3.1、⚡ 請 AI 立即診斷按鈕、篩選 chips 皆正常。

**E2E 驗證矩陣**（全部通過）：
1. **post_message**（agent 寫入路徑）：critical 訊息建立成功、計數正確。
2. **彈層層**：critical → 置中對話框（緊急徽章、標題、meta、內文、已知悉／延後按鈕、
   回覆 AI 區＋3 個建議 chips、交給 AI 處理／帶入 AI 對話、✕ 關閉）；關閉≠已知悉（項目仍 active）。
3. **提示條層**：warning → `.uaf-toast warning` 堆疊（DOM 驗證 2 條、正確文字與位置）。
4. **鈴鐺層**：critical／warning → persistent_notification 建立（DOM 見「[緊急] 【E2E測試】…」）；
   已知悉後 dismiss（通知面板不再顯示）。
5. **卡片層**：項目顯示（緊急橫幅＋列表＋chips 計數）、點擊展開、**已知悉按鈕實際點擊** →
   狀態 active→acknowledged。
6. **dedupe**：同 `dedupe_key` 再 post → 就地更新（update_count=2、標題更新、不洗版）。
7. **生命週期**：restore（acknowledged→active）、snooze（→snoozed＋snoozed_until）、
   clear（→cleared、計數歸零、感測器歸零：active=0／critical=off／any=off）。
8. **安全核心**：黑名單服務（homeassistant.restart）post 階段拒絕；白名單外（light.turn_on）
   post 階段拒絕；execute_action 幽靈實體 → 「實體不存在，已拒絕」；execute_action 非 actuate
   動作 → 「動作不存在或不可執行」。
9. **request_ai（文字指示）**：請求建立 → 送達 hermes → **add-on 可達**（回應
   `Invalid API key`——base_url 正確、TLS skip 生效、請求標記 failed 並記錄錯誤原因）。
   使用者填入 api_key 後即為完整送達路徑。
10. **start_chat（帶入 AI 對話）**：上下文包正確組裝（訊息／內文／設備快照／使用者指示區段）、
    session_id 產出、無 key 時優雅降級（seeded=false＋錯誤 detail）。
11. **清理**：所有測試訊息已 clear；feed 計數歸零、無殘留 active 項目。

**環境觀察**：通知面板出現「Login attempt failed from 192.168.1.254」且持續新增——LAN 內
某設備（.254）以無效憑證反覆嘗試登入 .222，與本整合無關，建議使用者留意。

## 三、.222 環境狀態（測試環境，由 .223 遷來）

- **.222**＝`192.168.1.222`（home.uninus.com.tw:8123）、HAOS 2026.12.4。**仍是正式站**
  （`irrigation-control` v0.7.6 在跑）——使用者已準開發期間修改／安裝／寫入／重啟，但仍須避開正式灌溉服務。
- **hermes add-on**：`0a6523c6_hermes_agent` v1.3.19、started。
  - `/v1/` 已上線：`https://192.168.1.222:8443`（無 Bearer → 401＝驗證有作用；E2E 實測送達路徑可達）。
  - Web Dashboard 停用（`hermes: error: unrecognized arguments: --skip-build --isolated`）——不擋 `/v1/` 也不擋 ai_feed。
  - LLM：`.220:8000`（Qwen4-35B-A3B-GGUF）——設在 hermes 自身組態（`~/.hermes/`）、不在 add-on 選項。
- **ai_feed**：v0.3.1 運行中；選項已設定（base_url／verify_ssl／model），**僅欠 `hermes_api_key`**。
- **.223**（`192.168.1.223`、HA 2026.12.3）：舊測試環境、**已棄用**。hermes add-on OOM 崩潰（gateway down）。

## 四、下一步（TODO）

1. **使用者填 `hermes_api_key`**：設定 → 裝置與服務 → UNiNUS AI Feed → 系統選項 →
   `hermes_api_key`（hermes add-on 的 access password）。填完後 request_ai／帶入 AI 對話即走完整送達路徑。
2. **（填 key 後）複驗送達**：卡片「⚡ 請 AI 立即診斷」或 request_ai → 請求應轉 processing、
   agent 回報後結案 done（v0.3.0 request_id 結案鏈）。
3.（選做）.223 除役清理。

## 五、關鍵約束與慣例

- **Feed 是純顯示通道**：agent 只有寫訊息權限、無設備控制；設備控制＝AI 提議＋後端驗證（allowlist＋denylist＋管理員限定＋按壓時重驗證＋動作歷史）；文字指示不得繞過 allowlist 邊界。
- **Agent 使用專用、可撤銷的 long-lived token**。
- 所有面向使用者的文字（含程式碼註釋、文件、chat 回覆）必須**繁體中文**，每次寫入後跑 zh-hant-writing 管線。
- 測試 venv：`C:/Users/ivanl/AppData/Local/hermes/cache/scratch/uaf-test-venv`（HA 2025.12.0）；跑 pytest 須清 `PYTHONPATH`、設 `TMPDIR`／`TEMP`／`TMP` 到 `scratch/uaf-tests-tmp`。
- 版本同步：`manifest.json` == `const.VERSION` == 卡片 `CARD_VERSION`（`test_version_contract` 強制）。
- 環境參照（vault handle 等）在 **agent memory**（本檔不寫值；handle 非密碼本身）。
- **.222 操作備忘**：瀏覽器經 vault handle 登入（origin 是 IP 非網域名）；OAuth session 過期會導向
  `/auth/authorize`，重新 vault fill＋submit 即可；儀表板存檔用 WS `lovelace/config/save`（先快照、
  存後讀回比對）；核心重啟經頁內 `hass.callService('homeassistant','restart')`（正式灌溉會中斷約 1–2 分鐘）。