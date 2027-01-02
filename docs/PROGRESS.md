# UNiNUS AI Feed — 開發進度與交接















> 快照日期：2027-01-01。給新 session 接手用；隨開發進展更新本檔。







> 設計與決策見 [DESIGN.md](DESIGN.md)；安裝與選項見 [README](../README.md)。















## 一、目前狀態快照















| 項目 | 狀態 |







|---|---|







| 倉庫 | `ivanlee1007/uninus-ai-feed`、分支 `main` |







| 最新版本 | **v0.11.1**（commit `c433232`、tag `v0.11.1`；面板新對話農場選擇器——見§十補記七） |







| 測試 | **168 passed**（測試 venv：HA 2025.12.0／Python 3.13；venv 在 scratch、24h 閒置會清——重建須 `--no-deps`＋lru-dict 1.4.1 替代，見§十） |







| .224 已裝 | **v0.11.1 已部署並驗證運行中**（⚠ Marketplace 安裝通道故障→改由 File editor ingress 部署，見§十；資源收斂 `?v=0.11.1`、entry `01MB8B3SNCNNVB8QNT60JKY8AZ` loaded、六服務齊全、`supported_subentry_types={farm}`、面板選擇器 E2E 實測通過） |







| .224 add-on | Wolfram hermes v1.3.19 運行正常（8443 `/health` OK、`/v1/health` hermes 1.1.2）；**LLA 已設（`homeassistant_token` 183 字元）、agent 回報閉環實測通過**（見§九） |







| .222 | **正式站、已凍結**（使用者指示：不要再碰；AI-feed 測試堆疊已遷 .224） |







| .223 | 已棄用 |















## 二、v0.3.2：REST 回傳值暴露（2026-12-31 深夜）















**功能**（DESIGN.md §15 後續功課結清）：六支服務註冊時宣告







`supports_response=SupportsResponse.OPTIONAL`。REST `?return_response=true`（需 blocking）







回傳 handler 原有回傳的 dict——修復前回 400「Service does not support responses」。















**實作**：`async_setup_entry` 的六行註冊抽成 `_register_services(hass)`（可測試）；







選 OPTIONAL 而非 ONLY——未要求回傳的呼叫（automation／卡片／WS）維持 fire-and-forget、零影響。















**測試**：新增 `tests/test_service_response.py` 5 式（TDD：先紅後綠）；74 passed。















**發布**：tag `v0.3.2`、Release「v0.3.2 — REST 回傳值暴露」（純原始碼、無 assets——







本 repo 的 Marketplace 從 tag 解析原始碼，歷次 release 皆無附件）。















**.222 部署**：Marketplace `repository/refresh`（抓到 v0.3.2）→ `repository/install`







（ack null＝正常）→ `installed_version` 輪詢到 v0.3.2 → 磁碟 card JS `CARD_VERSION=0.3.2`







→ 核心重啟（已準許）→ 運行世代驗證：md_url `?v=0.3.2`、resource 收斂 `?v=0.3.2`、







entry `loaded`、卡片頁腳截圖 v0.3.2。















**行為探測矩陣**（REST `?return_response=true`，頁內通道；全數通過）：







- post_message → `{item_id, created: true, closed_request_id: null}`







- acknowledge → `{acknowledged: [item_id]}`







- clear → `{cleared: [item_id]}`







- 相容性：不帶 return_response 的一般呼叫正常（fire-and-forget 不變）







- 探測資料已清理（active 計數歸零）















**意義**：agent 經 REST 寫入後可直接拿到 `item_id`／`request_id` 結環（例如回報結案時







帶 `request_id`、或追蹤訊息 id 做去重確認），不再只能靠 WS 指令或輪詢。















## 三、.222 部署與 E2E 驗證記錄（2026-12-31，v0.3.1）















**部署**：Marketplace 檔案已為 v0.3.1，但核心程序仍是 v0.3.0（磁碟新、程序舊）→ 經頁內







`hass.callService('homeassistant','restart')` 重啟（已準許）→ 重啟後驗證：WS `uninus_ai_feed/list`







回傳 `md_url=…?v=0.3.1`、lovelace resource 收斂、entry `loaded`、六服務齊全。















**選項設定**（經 REST options flow 提交，`create_entry` 成功）：







- `hermes_base_url` = `https://192.168.1.222:8443`、`hermes_verify_ssl` = false、`hermes_model` = local







- `farm_context` 已清空（**DIAGTEST 已清除**）







- **`hermes_api_key` 留空待使用者填**（add-on access password；秘密、助理不代輸入）







- 回帶驗證：重開選項對話框截圖確認 `hermes_base_url` 已回帶新值、`farm_context` 空（v0.3.1 修復生效）















**dashboard＋卡片**：預設儀表板（首頁）新增第 9 個 view「AI 農場診斷」（path `ai_feed`、







sections 格式、`custom:uninus-ai-feed-card` full-width）；存檔前快照、存檔後讀回比對——







原有 8 個 view 全部 byte-identical、僅尾部附加。















**E2E 驗證矩陣**（全部通過）：







1. **post_message**（agent 寫入路徑）：critical 訊息建立成功、計數正確。







2. **彈層層**：critical → 置中對話框（緊急徽章、標題、meta、內文、已知悉／延後按鈕、







   回覆 AI 區＋3 個建議 chips、交給 AI 處理／帶入 AI 對話、✕ 關閉）；關閉≠已知悉（項目仍 active）。







3. **提示條層**：warning → `.uaf-toast warning` 堆疊（DOM 驗證 2 條、正確文字與位置）。







4. **鈴鐺層**：critical／warning → persistent_notification 建立；已知悉後 dismiss（通知面板不再顯示）。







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















**送達複驗（key 填入後，2026-12-31 深夜）**：







- **key 有效**：不再出現「Invalid API key」。







- **第一次請求**：`TimeoutError`（120s 送達逾時）→ failed。診斷：add-on agent runtime







  **冷啟動**初始化超過 120s（其後第二次請求僅 ~12s 即回 HTTP 200）。







- **重試請求**：HTTP 200 → `processing`（「已送達 agent」）——**送達鏈路驗證通過**。







- **但 add-on agent 未自動回報**：~7 分鐘、兩筆請求，feed 無任何 post_message。







  排查：add-on 健康（`/health` OK、`/v1/health` `{"status":"ok","platform":"hermes-agent"}`、







  執行中 CPU 2.4%／RAM 16.6%）；LLM 後端 `.220:8000` 正常且快（小 completion 0.23s）；







  面板「日誌」「設定」分頁在自動化 session 渲染空白（supervisor 資料路徑問題），無法直接讀







  add-on 日誌。**待使用者查 add-on 側**：webapp（`https://192.168.1.222:8443/webapp/`，







  需 password）或 add-on 日誌——確認 agent 對任務回了什麼、是否有 HA 工具權限／設定。







- **結案鏈實測通過**（v0.3.0 request_id 鏈首次 live 驗證）：手動扮演 agent 以







  post_message 帶 request_id 回報 → 請求 processing→`done`、history 完整、result_item_id 連結。







  驗證後測試訊息已 clear；失敗請求保留為稽核軌跡。







- **後續功課（待使用者決定）**：120s 送達逾時對冷啟動太緊——可考慮加大逾時、逾期重試、







  或把「逾時」改標 processing＋延後結案（add-on 收單後用戶端逾時不影響 server 繼續處理）。















**add-on 生態調研與「不回報」修復路徑（2026-12-31，GitHub 搜尋）**：







- 結論：**不必換 add-on**——現行 Wolfram「Hermes Agent」（`WolframRavenwolf/hermes-ha-addon`，







  115★、活躍）已是最適候選。「agent 收單不回報」的根因很可能是 **agent 沒有 HA 工具**：







  add-on 選項有 `hass_url`／`homeassistant_token`（run.sh 映射為 `HASS_URL`／`HASS_TOKEN`







  注入 agent 進程），而 Hermes 官方 `homeassistant` 外掛（NousResearch/hermes-official-plugins）







  提供四支工具：`ha_list_entities`／`ha_get_state`／`ha_list_services`／**`ha_call_service`**







  （可呼叫任何服務，含 post_message）；**HASS_TOKEN 一設、toolset 自動啟用**，外掛會延遲自動安裝







  （或終端機手動 `hermes plugins install homeassistant`）。







- 修復路徑（秘密操作須使用者）：① .222 建專屬 LLA（Profile → Long-Lived Access Tokens，







  命名「Hermes Agent」——符合設計約束「專用、可撤銷 token」）；② add-on 選項填







  `homeassistant_token`（`hass_url` 建議明示 `http://192.168.1.222:8123`）；③ 重啟 add-on







  （agent 延遲安裝外掛）；④ 複驗 request_ai → agent 經 ha_call_service 回報結案閉環。







- 其他候選（評估）：`nuttaruj/hermes-homeassistant`（v1.6.8，MCP 路徑







  `auto_configure_mcp` → `/api/mcp`，agent 有 HA 工具但**無推送 API**——換了會斷







  request_ai／start_chat 送達，需改拉取模式＋新增 `list_requests` 服務）；







  `FaserF/ha-hermes-agent`（HA 整合接既有 Hermes 實例：監控／jobs／PWA，非 agent 執行器，可互補）；







  `alexandrevilain/ha-hermes-addon`（4★，官方 dashboard＋Telegram）；`Geky25/ha-hermes-addon`







  （0★，包官方 Docker image）；其餘小／舊（savez、sunboss）或用途不同（voice-proxy、







  hermes-home 記憶層）。







- 附帶：HASS_TOKEN 設定後，HA 同時成為 agent 的訊息平臺之一（WebSocket 狀態訂閱、notify







  路由）——與 feed 有協同效果但無直接依賴。















## 四、.222 環境狀態（測試環境，由 .223 遷來）















- **.222**＝`192.168.1.222`（home.uninus.com.tw:8123）、HAOS 2026.12.4。**仍是正式站**







  （`irrigation-control` v0.7.6 在跑）——使用者已準開發期間修改／安裝／寫入／重啟，但仍須避開正式灌溉服務。







- **hermes add-on**：`0a6523c6_hermes_agent` v1.3.19、started。







  - `/v1/` 已上線：`https://192.168.1.222:8443`（無 Bearer → 401＝驗證有作用；E2E 實測送達路徑可達）。







  - Web Dashboard 停用（`hermes: error: unrecognized arguments: --skip-build --isolated`）——不擋 `/v1/` 也不擋 ai_feed。







  - LLM：`.220:8000`（Qwen4-35B-A3B-GGUF）——設在 hermes 自身組態（`~/.hermes/`）、不在 add-on 選項。







- **ai_feed**：**v0.3.2 運行中**；選項已設定（base_url／verify_ssl／model），**僅欠 `hermes_api_key`**。







- **.223**（`192.168.1.223`、HA 2026.12.3）：舊測試環境、**已棄用**。hermes add-on OOM 崩潰（gateway down）。















## 五、下一步（TODO）















1. ~~使用者填 `hermes_api_key`~~ **已填**——送達複驗確認 key 有效（HTTP 200 送達成功）。







2. ~~複驗送達~~ **送達鏈路通過**（request→processing）；**結案鏈實測通過**（processing→done，







   v0.3.0 request_id 鏈首次 live 驗證）。**殘留阻塞在 add-on 本身**：agent 收單不回報的修復路徑







   （LLA 填入 `homeassistant_token`）已被§七的「容器服務全死」卡住——add-on 修復前無法定案。







3. **（待決定）送達逾時策略**：120s 對 add-on 冷啟動太緊（首次 TimeoutError→failed）——







   選項：加大逾時、逾時重試、或逾時改標 processing＋延後結案（server 端繼續處理不受影響）。







4. **（§七待定）add-on 修復路線**：A 使用者貼日誌→精準修復；B 重啟主機；C 換 nuttaruj add-on







   （換 C 需先開發 ai_feed 拉取模式：list_requests 服務＋agent 輪詢＋start_chat 重設計）。







5. **（v0.3.3 課題）reload bug**：options flow 觸發 entry reload 後六支服務消失（§七 bugs-1）——







   防禦性重註冊＋static paths 容錯＋受控重現根因。







6. **add-on 恢復後**：ai_feed 選項從診斷 URL（`http://172.30.33.2:8080`）改回







   `https://192.168.1.222:8443`（注意 reload bug：改選項後需核心重啟恢復服務）；確認







   `hermes_api_key` 與 add-on `access_password` 一致（兩邊目前同值、已持久化在各自選項裡）。







7.（選做）.223 除役清理。















## 六、關鍵約束與慣例















- **Feed 是純顯示通道**：agent 只有寫訊息權限、無設備控制；設備控制＝AI 提議＋後端驗證（allowlist＋denylist＋管理員限定＋按壓時重驗證＋動作歷史）；文字指示不得繞過 allowlist 邊界。







- **Agent 使用專用、可撤銷的 long-lived token**。







- 所有面向使用者的文字（含程式碼註釋、文件、chat 回覆）必須**繁體中文**，每次寫入後跑 zh-hant-writing 管線。







- 測試 venv：`C:/Users/ivanl/AppData/Local/hermes/cache/scratch/uaf-test-venv`（HA 2025.12.0）；跑 pytest 須清 `PYTHONPATH`、設 `TMPDIR`／`TEMP`／`TMP` 到 `scratch/uaf-tests-tmp`。







- 版本同步：`manifest.json` == `const.VERSION` == 卡片 `CARD_VERSION`（`test_version_contract` 強制）。







- 環境參照（vault handle 等）在 **agent memory**（本檔不寫值；handle 非密碼本身）。







- **.222 操作備忘**：瀏覽器經 vault handle 登入（origin 是 IP 非網域名）；OAuth session 過期會導向







  `/auth/authorize`，重新 vault fill＋submit 即可；儀表板存檔用 WS `lovelace/config/save`（先快照、







  存後讀回比對）；核心重啟經頁內 `hass.callService('homeassistant','restart')`（正式灌溉會中斷約 1–2 分鐘）；







  Marketplace 更新經頁內 WS `marketplace/repository/refresh` → `install`（ack null＝正常、輪詢







  `installed_version` 確認）；REST 探測經頁內 `hass.callApi('post', 'services/…?return_response=true', …)`







  （回傳包在 `service_response` envelope）。















## 七、.222 Wolfram add-on「無法使用」修復記錄（2026-12-31 深夜，進行中—待使用者決定）















**初始發現**：「無法使用」的第一層根因是 add-on **已被解除安裝**（8443 埠無服務＋supervisor







顯示 installed:false）——不是設定問題。















**修復動作**（全部經 supervisor/api WS 通道——直接 REST `/api/hassio/*` 回 401；範式：







`hass.callWS({type:'supervisor/api', endpoint, method, timeout})`）：







- 重裝 v1.3.19。`build:true` 的 add-on：install POST 是長時同步任務——用 fire-and-forget＋







  localStorage 持久化＋**supervisor 端在客戶端斷線後會繼續處理**（頁面死了安裝照樣完成）；







  空訊息 `unknown_error`＝客戶端 timeout 中斷等待（`send_command` 對 TimeoutError 拋裸







  HassioAPIError），不是 supervisor 拒絕。







- 選項已設：`enable_api=true`、`access_password=<新產生 35 字元>`、`hass_url=http://192.168.1.222:8123`；







  `homeassistant_token` 空（LLA 建立 API 壞了，見 bugs-2）。選項 POST 的 body 需 `{options:{...}}`







  包裹（平鋪 body 回 extra keys not allowed）。







- supervisor 重啟（`POST /supervisor/restart`）清作業佇列；stop→uninstall→install→start 完整







  循環重建容器（uninstall 在容器存在時才成功——先前對「幽靈狀態」的 uninstall 回 unknown_error）。















**當前阻塞**：容器 state=started（docker 作業正常、`docker_interface_stop` 事件可見）、有 IP







（172.30.33.2），但**內部服務全死**——8080／8443 從 LAN 與核心容器（同 docker 網段直連）皆







拒絕連線，8 次輪詢（00:17–00:32）＋更長前置監聽共 70+ 分鐘無起色。Ingress 路徑回 401







（HA 層 token 過期，無法判容器端）。















**根因分析（高信心、待日誌確認）**：run.sh 最初只綁 ingress 埠（49169、loading page），







8080／8443 要等漫長 setup（git clone hermes-agent＋uv venv＋`pip install -e ".[all,dev]"`）







完成、寫入完整 nginx config 後才綁。倉庫 2026-12-30T22:02Z（臺北 12-31 清晨 6 點）merge







PR #82＋2 個 fix——改原始碼更新邏輯（restore 失敗→`exit 0`、stash 校驗失敗→`exit 1`，都在







nginx 完整 config 之前）。使用者舊 image 早於該推送（今早正常運行）；重裝的新 image 吃到







改動→setup 中段死亡→容器活、服務死。add-on 日誌在 agent session 讀不到（supervisor `/logs`







端點回 unknown_error、面板分頁渲染空白、舊 `/hassio/*` 面板 404、Samba guest 不可達）。







上游 issue #81／#83／#85 佐證 gateway／s6 機制近期脆弱。















**順帶發現的 bugs**：







1. **ai_feed reload bug**：options flow `create_entry` 觸發 entry reload 後，六支服務消失







   （WS 指令存活——unload 永不註銷 WS；狀態仍顯示 loaded）。兩次重現（第一次 reload 後服務







   存活、第二次死亡——非決定性）。`homeassistant.reload_config_entry` 服務也救不回。







   搶救路徑：核心重啟（fresh startup 註冊正常）。根因未明（核心日誌讀不到）；v0.3.3 計畫：







   `_register_services` 防禦性重註冊＋static paths 容錯＋受控重現。







2. **LLA 建立 API 壞**：WS `auth/long_lived_access_token`（client_name 必填、lifespan 必填 int）







   在 2026.12.4 一律伺服器端 unknown_error（schema 通過、handler 拋例外；多組 payload 皆然）。







   替代：Profile UI 建立（使用者瀏覽器）或上游修復。







3. **options flow REST 提交 body 是裸欄位**（不是 `{user_input:...}` 包裹——view 把整個 body







   傳給 `async_configure`；包裹會 400 空 body）。















**待使用者決定**（已請求）：







- **A**. 使用者開 `http://192.168.1.222:8123/config/app/0a6523c6_hermes_agent/logs` 貼日誌尾部







  （`[run]`／FATAL／Warning 行）→精準定位 run.sh 死點。







- **B**. 重啟主機（`POST /supervisor/reboot` 可觸發；全站停 3–5 分鐘含灌溉；中等信心——若為







  12-30 程式碼＋殘留狀態則無效）。







- **C**. 換 nuttaruj add-on（`19006e5f` 倉庫已註冊；預建 image 無執行期漫長安裝、watchdog、







  MCP 接 HA 工具）；代價：ai_feed 改拉取模式開發（§五-4）。















**ai_feed 當前狀態**：服務已恢復（核心重啟）；選項暫指診斷 URL（`http://172.30.33.2:8080`）；







`hermes_api_key` 與 add-on `access_password` 同值（新產生密碼、兩邊都已持久化——值不在本檔與







chat 裡）。add-on 恢復後照§五-6 收尾。















## 八、.224 測試環境（2027-01-01 凌晨指定）















- `http://192.168.1.224:8123` — HAOS 2026.12.4、**aarch64**；登入 vault handle







  `vault_66311f10ef8c`（admin；使用者當場建立，帳密同 .223）。







- 使用者指定 .224 為新測試環境——AI-feed／hermes 堆疊不再與 .222 正式站互搏。







- **現況清點**：Wolfram hermes add-on v1.3.19 已裝且**運行正常**（8443：`/health` OK、







  `/v1/health` 回 hermes 1.1.2、root 200；options：enable_api=true、access_password 17 字元







  使用者已設、homeassistant_token 空）；ai_feed **v0.3.2** 已裝（Marketplace repo id







  `1518131622`、entry `01MB6M7W01GPQ8E9FDHDCFH37G` loaded）；選項已接好——







  **送達鏈實測通過**：request_ai → queued → 約 90 秒 → processing（「已送達 agent（HTTP 200），







  等待結果回報」）。







- **與 .222 對照**：.224 的 add-on image 建於 12-30 倉庫推送之前（image 內 hermes 1.1.2），







  佐證§七根因分析（重建（rebuild）吃到破壞性改動）。







- **待補**：① LLA——使用者 Profile UI 建立 → 貼 add-on 設定頁 `homeassistant_token` → 重啟







  add-on → 驗證 agent 回報閉環；② 儀表板：.224 只有「地圖」「UNiNUS」兩個 storage dashboard







  （後者 view 近空），無 AI 農場診斷 view；③ LLM provider 組態未確認（90 秒處理時長暗示 agent







  有在做事，待閉環驗證）。







- **注意**：.224 同為 2026.12.4——§七 bugs-1（reload 後服務消失）與 bugs-2（LLA API 壞）同樣







  適用；測試機核心重啟無正式站顧忌。















## 九、v0.4.0→v0.5.1：AI 對話面板、確認模式與指令常數事故（2027-01-01）















**開發脈絡**（接§八，本區補記 v0.3.3 之後的版本演進）：







- v0.3.3–v0.3.6：送達競態修復、agent 回報修正（system prompt 點名 ha_call_service）、







  reload bug 修復（§七 bugs-1）、送達逾時策略 C（逾時改標 processing 延後結案）。







- v0.4.0–v0.4.1：AI 對話面板（方案 2）——chat session 儲存、`hermes_chat`（解析 OpenAI







  回應、`X-Hermes-Session-Id` 複用）、chat WS 指令、`uninus-ai-chat-panel` 卡片、資源







  自動註冊泛化為多路徑（`CARD_RESOURCE_PATHS`）。







- v0.5.0：chat 內確認卡片（確認模式實作）——`uaf-proposal` 代碼塊解析







  （`extract_proposals`）、提議儲存（綁 session、上限 50）、`chat_resolve_proposal`







  WS 指令（確認走 execute_action 同款安全驗證：管理員＋allowlist＋實體存在＋按執行時







  重驗證；拒絕則記錄）。















**v0.5.1 事故與修復**（commit `94470e0`）：







- **缺陷**：`const.py` 的 `WS_CHAT_SEND` 與 `WS_CHAT_RESOLVE_PROPOSAL` 值自 v0.4.0 起







  遭編輯管線遮罩殘留破壞成佔位字串（hex `756e2a2a2a`，存在於 v0.4.0/v0.4.1/v0.5.0







  全部 tag 物件）——後端把這兩支 chat 指令註冊在錯誤名稱下，前端呼叫正確名稱必然







  `unknown_command`。**對話面板的送出與「確認執行／拒絕」按鈕自 v0.4.0 起實際無法使用**；







  當時 110 式測試全過，因為沒有任何測試釘住常數值。







- **修復**：還原兩個常數值（與前端字面值交叉驗證、hex 逐字節核對）；新增







  `tests/test_ws_contract.py` 契約測試 3 式（WS_* 常數形狀、前端 `www/*.js` 字面值







  ⊆ 後端常數集合、套件原始碼無遮罩殘留標記）——TDD 先紅後綠；113 式通過、CI 全綠。







  另修復 README 使用例的 token 佔位符殘留。







- **教訓**：寫入原始碼後必須以 hex/codepoint 層級讀回驗證關鍵常數值（遮罩殘留對







  scan/shortlist/s2tw 三道閘門不可見——它們只掃 CJK）；契約測試是這類事故的最後防線。















**.224 現況**（2027-01-01 驗證）：







- 上個 session 在「移除→重裝」中途斷線，config entry 未重建（整合未載入、服務與資源







  全空、卡片 JS 404）。本 session 已重建：REST config flow 建立 entry







  `01MB8B3SNCNNVB8QNT60JKY8AZ`（loaded），選項 hermes_base_url=`https://192.168.1.224:8443`、







  verify_ssl=false、model=local；`hermes_api_key` 其後由使用者經 options 表單填入並實測正確







  （秘密、助理不代輸入）。







- Marketplace 更新至 v0.5.1 → 核心重啟（.224 為 VM、開機快，停機數秒屬正常）→ 運行世代







  驗證全過：`chat_send`／`chat_resolve_proposal` 幽靈探測回 `not_found`（指令已註冊）、







  資源收斂 `?v=0.5.1`、靜檔 0.5.1、六服務齊全、chat session 與 feed 資料跨重啟持久。







- 儀表板「UNiNUS」dashboard 已有「AI 農場診斷」view（path `ai_feed`）：feed 卡＋對話面板







  兩卡渲染正常（截圖驗證：頁腳 v0.5.1、篩選 pills、診斷條目、「⚡ 請 AI 立即診斷」與







  「+ 新對話」按鈕在場、無錯誤卡）。







- **端到端實測全數通過（2027-01-01 傍晚，api_key 填入後）**：







  ① options 提交觸發 entry reload → 六支服務全存活（v0.3.5 回歸點通過）；







  ② `chat_send` 送測試訊息 → agent 12 秒內回應（key 正確、送達鏈通）；







  ③ 確認模式 E2E：agent 輸出 `uaf-proposal` 塊→後端解析存提議（pending）→面板渲染







  提議卡（管理員可見「確認執行／拒絕」按鈕）→UI 點「拒絕」→狀態 rejected；confirm







  幽靈實體→`no_entity` 拒絕＋提議標 failed＋原因記錄（安全重驗證生效）；







  ④ agent 回報閉環：請 agent 經 `ha_call_service` 呼叫 post_message 寫入







  「閉環驗證 v0.5.1」→feed 收到（source=agent）→驗證後已 clear。







  add-on 端 LLA（`homeassistant_token`，183 字元）已設、`hass_url` 指向本機。







- **測試殘留**：chat session「__probe__」（含本輪實測對話與三筆已結提議；無刪除指令可清







  ——storage 有 `delete_chat` 但未經 WS/服務暴露；無害，CHAT_MAX_SESSIONS 修剪會自然







  淘汰）。feed 有 1 則 active 警告條目「全場診斷：HA 上未發現任何農場感測實體」







  （上個 session 的實測產物，留著當渲染驗證素材；要清可用 clear 服務）。















## 十、v0.6.0→v0.6.1：對話面板捲動修復、側欄拖曳與 .224 手動部署通道（2027-01-01）















**使用者回饋**：對話面板太陽春；訊息不能捲動、一直加長累積造成畫面無限拉長；







左右兩側寬度要可拖曳調整。















**根因診斷**：







1. 無限拉長：`:host{height:100%}` 在 sections 檢視下父層高度為 auto → 約束失效 →







   `.aichat-messages` 的 `overflow-y:auto` 永不觸發 → 卡片隨訊息無限長高。







2. 捲動被偷走：每次 HA 狀態變化（農場環境每數秒）整棵重建 DOM 且強制捲到底、







   打字中焦點丟失。















**v0.6.0（commit `49518e2`）**：host 改固定高度 `clamp(480px,72vh,860px)`＋訊息區







`min-height:0`／`overscroll-behavior:contain`；重渲染保留捲動／焦點／caret（僅黏底







或使用者動作才跟底）；hass 更新去抖 400ms；側欄拖曳分隔（180–520px、localStorage







持久、雙擊重設、方向鍵微調、拖曳中阻止重建保 pointer capture、≤640px 自動隱藏）；







細版主題化捲軸。















**v0.6.1（commit `6960c67`）**：部署後行為測試抓到真 bug——v0.6.0 只記錄「黏底」







布林、未記錄像素位置，非黏底時重渲染後捲動歸零。補 `msgsTop` 記錄＋else 分支恢復。







**行為測試五項全過**：捲動保留（500→500）、黏底跟底（gap 0）、拖曳（+81px 並持久）、







方向鍵（+16px）、雙擊重設（261px、storage 清除）。















**.224 Marketplace 安裝故障（發現、未解）**：`marketplace/repository/install` 報







「missing the hacs.json file required for installation」，但 hacs.json 確在 tag 中







（git ls-tree、GitHub API 200、zip 內容、rate limit 55/60 皆排除）。屬上游已知問題：







core#191838——容器內抓取 hacs.json 失敗（DNS／限流／網路）一律誤報「檔案缺失」；







社群根因指向容器 DNS（hassio_dns）；PR #198352（2026-12-21 合併）才區分 404 與其他







失敗，.224 的 2026.12.4 未含。補傳 top-level 結構 ZIP asset＋refresh 無效。







**結論：Marketplace 通道在 .224 不可用，待上游修正或修容器網路。**















**手動部署通道（實測可行，取代 Marketplace）**：File editor add-on







（core_configurator 6.3.1，僅 ingress）：







1. WS 建 ingress session：`supervisor/api POST /ingress/session` → token；







2. `document.cookie='ingress_session=<token>; path=/api/hassio_ingress/; SameSite=Lax'`







   （純 HTTP 不加 Secure）；







3. API：`GET api/listdir?path=`、`GET api/file?filename=<絕對路徑>`、







   `POST api/save`（form：filename＋text，可覆寫）、`POST api/delete`







   （**參數是 path 不是 filename**）；check_config 用 Core REST







   `config/core/check_config`（configurator 自己的端點 POST 回 Invalid method）；







4. 預檢全流程照 api-first-live-deployment-safety 執行：唯讀目錄確認掛載點







   `/homeassistant/`；下載磁盤現行 4 檔與 git v0.5.1 blob 比 sha256（全符→回滾基線







   ＝tag）；一次性探測檔建／讀／覆寫／刪（測後清除）；逐檔寫入＋讀回 sha256 比對；







   check_config valid；重啟（fire-and-forget＋輪詢恢復證據）；重啟後驗證（靜檔版本







   標記、資源收斂 ?v=、entry loaded、六服務）。















**測試 venv 重建備忘**：scratch venv 24h 閒置會被清。重建：HA 2025.12.0 需要







Python≥3.13.2；Windows 無 lru-dict==1.3.0 的 cp313 預編譯輪（源碼建需 MSVC）→







`uv venv --python 3.13`＋`uv pip install --no-deps homeassistant==2025.12.0`＋從







`importlib.metadata.requires` 列出 dependency（剔 lru-dict 1.3.0、代以 1.4.1，釘







aiodns==3.5.0／pycares==4.11.0，加 pytest）。113 式全過。















**前端探查備忘（2026.12.4）**：







- dashboard 根路徑為 `/dashboard-uninus/<view>`（舊 `/lovelace/dashboard-uninus/...`







  會導向預設總覽）。







- sections 檢視 lazy rendering：首屏外卡片不進 DOM——先滾內部容器進視野才 walk 得到。







- `document.body.innerText` 不穿 shadow DOM——DOM 探查必須自訂 walk（深度≥30）。







- 核心重啟後瀏覽器 session cookie 可能失效→REST 401／前端空白：清 localStorage







  重新登入即恢復（WS 通道通常不受影響）。















**待批准（設計預覽閘門）**：`docs/mockups/ai-chat-panel-v0.2.html` 視覺升級提案







（頁首狀態列、訊息頭像＋時間戳、動態思考指示、提議卡狀態膠囊＋≥44px 按鈕、







session 相對時間）——核准前不動 production code；v0.6.x 結構修復與此無關、已部署。















**現況**：.224＝v0.7.0 部署並驗證運行中；GitHub releases v0.6.0／v0.6.1／v0.7.0 已發布；







Marketplace 通道故障（見上），後續部署走 File editor ingress 通道。















### 補記（v0.7.0，2027-01-01 晚）















**視覺升級部署與驗證**：使用者核准 mockup v0.2 → commit `8ececf4`、tag/release







`v0.7.0` → File editor ingress 四檔部署（逐檔讀回 sha256 比對）→ check_config valid →







重啟 → 資源收斂 `?v=0.7.0`、靜檔標記 0.7.0、entry loaded、六服務。實數據驗證：







狀態副標「已連線・2 個對話」、session 相對時間（1 小時前／4 小時前）、10 頭像＋10 時間戳、







提議卡狀態膠囊（✗ 執行失敗／✗ 已拒絕）、處理人列「由 admin 於 18:55 拒絕」（後端







`actor`／`resolved_at` 如實呈現）、失敗原因列（`result`）、等寬碼框 ×6、固定高度







684px@950 viewport（clamp 生效）。資料面查證：訊息 `ts`、提議 `actor`／`resolved_at`／







`result` 皆為 storage.py 既有欄位，前端無捏造。















**探查發現 1——瀏覽器 profile HTTP 快取可在核心重啟期間損壞**：舊 browser session







profile 在 v0.7.0 重啟後所有 dashboard 內容區空白、零 console 錯誤、chunk 全數







200＋content-type 正常、dashboard 設定完整、自訂元素已註冊——reload 與同 session







新分頁皆復現；**全新 browser session（乾淨 profile）立即正常**。教訓：此簽名







（全空白＋零錯誤＋chunk 正常）先開新 session 驗證，不要追server端根因。















**探查發現 2——深度限制遞迴 walk 在 sections 檢視會漏元素**：`hui-sections-view`







層級深，遞迴 walk（d>30）找不到已掛載的卡片；改用**無限深 BFS**（shadow root







隊列）正確找到全部元素。教訓：DOM 探查一律用 BFS，不用深度限制遞迴。















**已知小項（下版處理）**：面板首次 `_refresh` 若遇瞬態失敗（視圖切換期間 WS 短暫







中斷），會顯示「離線／空狀態」直到 60s 輪詢自癒（實測會自癒）。計劃：catch 分支加







3s 一次性重試（generation guard＋disconnectedCallback 清理）。















### 補記二（v0.7.1，2027-01-01）















**首刷重試＋中性初始狀態上線**：commit `d73e144`、tag/release `v0.7.1`。上述小項已







處理——catch 分支加 3s 一次性重試（`_retryT`，disconnectedCallback 清理）；hass 到達







前副標顯示「載入中…」而非「離線」。部署：ingress 四檔（雜湊核對）→check_config







valid→重啟→資源收斂 `?v=0.7.1`、靜檔含 retry/載入中標記、entry loaded、六服務。







實機見證「載入中…」→「已連線・2 個對話」自癒全程（10 頭像、3 膠囊、resizer 在）。















**探查發現 3——session 回收後 js() 會指到 stale/internal tab**：browser session 被







回收（分頁變 about:blank）再登入後，JS .evaluate 的文件與截圖像素可為不同文檔：







截圖顯示面板完整渲染，BFS 卻找不到任何卡片元素（只看到半渲染的 hui-view-container）。







**解法：`ensure_real_tab()` 後再探查**——呼叫後立即看到完整 DOM（sections-view、







cards、panel 全部在）。教訓：「元素找不到」先用 ensure_real_tab() 排除 tab 目標錯位，







再懷疑渲染問題；截圖（像素）與 DOM 探查（JS 文件）結論衝突時，以 ensure_real_tab()







後的探查為準。註：§十補記一的「profile 快取損壞」事件（像素全空白＋新 profile 正常）







與此為兩種不同現象，前者記錄照舊、此為新發現。















### 補記三（v0.8.0，2027-01-01）















**chat session 刪除**：§九測試殘留缺口（「storage 有 `delete_chat` 但未經 WS/服務暴露」）







補上。







- 後端：`uninus_ai_feed/chat_delete` WS 指令——管理員限定（與 execute_action 同款安全







  模式）、找不到回 `not_found`、刪除立即持久化（`delete_chat`＋`async_save`）。







- 前端：session 項目管理員刪除鍵（✕）——兩段式內聯確認（「刪除這個對話？」＋確認刪除／







  取消），破壞性操作留在情境內、不用阻斷對話框；刪除當前 session 後由 `_refresh` 重選。







- 測試：契約測試 `WS_CHAT_DELETE` 釘值（v0.5.1 遮罩事故回歸防止）；114 式通過。







- README：補齊 v0.6.0／v0.6.1／v0.7.0／v0.7.1 條目＋v0.8.0。















**部署事故——部署清單漏 api.py**：第一次部署只寫 const.py／manifest／兩支 JS，漏了帶新







handler 的 api.py → 重啟後 E2E 幽靈探測回 `unknown_command`（常數在、handler 未註冊）。







教訓：**部署檔案清單＝commit 改動的所有套件檔案**（對照 `git show --stat`）；E2E 幽靈







探測是這類漏裝的最後防線——這次它第一時間抓到。補部署 api.py 後全過。















**.224 驗證（全過）**：資源收斂 `?v=0.8.0`、四靜檔 200（含 notify／md）、entry loaded、







六服務；E2E：幽靈探測→not_found ✓、拋棄式 session 建立→刪除→消失 ✓、再刪→not_found ✓







（冪等）、第一輪孤兒 session 以新指令自身清除；UI：兩支 ✕ 鍵（admin）→點 ✕ 出







「刪除這個對話？」＋確認刪除／取消→取消還原 ✕ ✓（截圖 v080_del_confirm.png）。















**探查發現 4——lazy rendering 窗口**：fresh 導航後卡片掛載可延遲 1–2 分鐘（實測：導航後







短時間 BFS 找不到卡＋截圖空白，1–2 分鐘後全部在、資源全 200）。「剛導航沒有 panel」







不是失敗證據——等待／重試再下結論。















### 補記四（v0.9.0／v0.9.1，2027-01-01）















**SSE 串流對話（v0.9.0，commit 7fb77b6）**：設計文件最後一個重大延期項完成——對話面板







的 agent 回應從「等全文一次跳出」改為串流增量渲染。







- 後端 `hermes_chat_stream`：`stream:true` 送 `/v1/chat/completions`、SSE 增量純函數解析







  （`sse_delta`／`sse_is_done`，單元測試 11 式）、節流 ~8 次/秒、經







  `uninus_ai_feed_chat_chunk` 事件回報**累計**文字（前端取代式渲染、遺漏事件免疫）；







  端點回非 event-stream 時自動後備為完整讀取（呼叫端邏輯不變）。`chat_done` 常數化







  （`EVENT_CHAT_DONE`）並仍為權威結案（持久化＋整棵刷新）。







- 前端：訂閱 `chat_chunk`——串流氣泡以累計值取代渲染、思考氣泡由首塊取代、跟底僅在







  已黏底或使用者動作時（不拉走歷史閱讀）。







- **實機串流證據（.224、真實 agent 回合）**：40 個 chunk 事件、累計文字單調遞增







  14→54→84→…→293 字元（~120ms 間隔＝節流精確命中）、agent 思考期 ~5.3 秒、結案







  291 字元（strip 後）一致——端點支援 stream:true，非後備路徑。















**遮罩事故二回（契約測試攔下）**：事件名字串 `uninus_ai_feed_chat_chunk` 在 const.py 與







面板 JS 兩處落盤被遮罩成 `***`（patch diff 顯示正常、磁碟是遮罩——與 v0.5.1 同型事故；







為何「chat_done」沒事而「chat_chunk」被遮，機制不明）。遮罩殘留掃描測試第一時間攔下；







修復：chr() codepoint 構造（無字面量、遮罩無所施）＋位元組級讀回驗證＋pytest 直接讀盤







仲裁。**教訓沉澱：關鍵常數／事件名寫入一律用 codepoint 構造，寫後契約測試驗證。**















**Webapp deep link 調查結案（原始碼級）**：hermes_cli/web_routers/webapp.py——launch







ticket 僅程序內簽發（`mint_launch_ticket` 給 CLI 開瀏覽器經 argv 帶入）、無外部 HTTP







簽發端點；window-ticket 簽發（Bearer 可呼叫）但兌現（/webapp/window-session）要求同源







Origin、launch ticket 另限「server 使用者擁有之連線」；credentials 只經 sessionStorage







進瀏覽器（註解明示 never into a URL）。**結論：整合端無從構成可分享之 session deep







link**——§8 方案 1 後備已實作（feed 卡「帶入 AI 對話／繼續對話（session-xxxx）」＋複製







上下文＋開啟 Webapp）。DESIGN §12／§15 已更新結案。















**v0.9.1（串流思考期修正，commit dda6a68）**：實機證據發現 agent 思考期（5s＋）的空累積







事件會提前把思考氣泡換成空氣泡（看起來像凍結）。修正：後端節流器跳過空累積（不發事件）







＋前端 `_onChatChunk` 忽略空文字（雙重防護）。重測：0 空事件、1→7 字元單調、結案一致、







拋棄式 session 以 chat_delete 清除（該指令第三輪實戰）。















**.224 現況**：v0.9.1 部署並驗證（資源 ?v=0.9.1、靜檔含空值防護標記、entry loaded、







六服務）；串流 E2E 兩輪通過；拋棄式測試 session 全數清除（僅剩 __probe__ 與對話後端實測







兩筆歷史測試資料）。**注意**：重啟後舊分頁經 WS 重連存活（非整頁重載）時，舊訂閱







會存活——測試收集器可能收到雙份事件（實測 artifact、非產品缺陷）；乾淨驗證用新 session。















### 補記五（v0.10.0／v0.10.1／v0.10.2，2027-01-01）















**確認模式細化（v0.10.0，commit 3139eca）**——P2 清單中最後一項不需使用者決定的項目完成：







- **(a) 待確認提議鈴鐺通知**：提議產生（chat_send／chat_create 前置寫入）時立即發







  persistent_notification（每 session 一條、可覆寫）；`sync_proposal_notify` 在每次







  chat_list 冪等同步（有 pending 更新、無即撤除——涵蓋確認／拒絕／過期／session 刪除







  路徑）；session 刪除另立即撤除。







- **(b) 提議過期**：`proposal_ttl_hours`（預設 24、0＝不過期）；chat_list 掃描







  `expire_stale_proposals` 標記 expired（actor=system、result 留存稽核）；expired 自動







  失去確認資格（resolve 本就拒非 pending）；面板「已過期」膠囊、無按鈕。







- **(c) 只提議模式**：`propose_only_mode`（預設關）；開啟時 start_chat 帶入與







  request_ai 送達的 agent system prompt 附加嚴格指示（對話面板提示詞本來就要求只提議）；







  面板副標「・只提議」。







- 測試＋10（過期 7＋指示 2＋通知 id 1）。















**遮罩事故三回（契約測試攔下）**：PROP_NOTIFY_PREFIX 值落盤被遮罩成 ***——這次是







heredoc 腳本內寫字面量所致；教訓升級：**所有**敏感字串寫入（含 heredoc 腳本內、含







patch new_string）一律 chr() codepoint 構造＋寫後契約測試／位元組讀回驗證。















**v0.10.1 熱修（commit 59c6ab7）——實機崩潰**：v0.10.0 通知用







`hass.components.persistent_notification` API——在目標 HA 版本（2026.12.4）拋例外，







chat_list 整支崩潰（WS unknown_error）。定位：chat_create／chat_send 正常但唯







chat_list 崩→縮到 sync 內的 components 存取→比對既有驗證路徑







（`ensure_persistent_notification` 用 `hass.services.async_call`）。修正：通知全路徑







改服務呼叫模式＋try/except 降級（通知失敗不影響主流程）。回歸測試＋3（FakeHass







故意無 components 屬性——程式碰它就紅）。**教訓：HA 通知操作必走服務呼叫路徑







（v0.4.0 已驗證）；components API 在本版本不可靠。**















**v0.10.2 熱修（commit fc6272a）——稽核用字**：提議卡結案動詞硬編碼







（executed→「確認」、其餘一律「拒絕」）——expired 顯示「由 system 於…拒絕」誤導。







改狀態對應（確認／拒絕／失敗／自動過期）。E2E B 視覺驗證時發現。















**通知 E2E（實機）**：提議產生→sync create（call_service 事件記錄為證）→側欄







徽章＋1；拒絕→sync dismiss→徽章歸零。**驗證注意**：同 id create 是**更新**非累加







（徽章不變——別誤判為未建立）；REST `/api/notifications` 端點在本版本 404——通知







驗證走側欄徽章差分＋call_service 事件記錄；日誌檔不存在（HAOS journald）——







server 端例外只能靠程式碼比對定位。















**過期 E2E（實機）**：經 File editor 注入合成提議到 `.storage/uninus_ai_feed_feed`







（created_at＝25 小時前）→重啟重載 storage→chat_list 掃描標記 expired（actor







system、result「超過未確認期限，自動過期」）→面板「已過期」灰膠囊、無按鈕







（截圖＋DOM 雙驗證）。















**.224 現況**：v0.10.2 部署並驗證（資源 ?v=0.10.2、動詞修正標記、entry loaded、







六服務）；拋棄式測試 session 全數清除（chat_delete 第四輪實戰）；僅剩 __probe__ 與







對話後端實測兩筆歷史測試資料（使用者可用 ✕ 鍵自清或請助理代清）。























### 補記六（v0.11.0 多農場綁定，2027-01-01）















**選項 B 實作**——使用者反轉先前「取消多農場」的決定、指示實作選項 B（config subentries）。







一個 config entry 重新定位為共用 AI 後端＋全域設定；每個農場＝一條 `farm` subentry（HA 原生







模式，跟隨 OpenCWB 多作物架構：stable ID 不依名稱／索引、允許同名）。















- **subentry 流程**：`UninusAiFeedConfigFlow.async_get_supported_subentry_types` →







  `{"farm": FarmSubentryFlowHandler}`；handler 繼承 `ConfigSubentryFlow`（create＋reconfigure，







  anthropic 模式：`_is_new`＋`async_step_user`／`async_step_reconfigure`→共享 `async_step_farm`）。







  欄位：name（title）、context、allowlist。stable ID `farm-<10hex>` 建立時產生、編輯不變。







- **標記／路由**：`post_message` 新增 `farm` 參數（farm_id 或名稱、無效即報錯、寫入前驗證）→







  項目 `farm_id`；`request_ai` 跟隨連結項目；chat session 帶 `farm_id`。storage `list_items`／







  `list_chats` 加 farm 過濾（嚴格：未綁定項目只在「全部」）。







- **安全邊界**：農場級白名單 ∩ 全域（`farm_allowlist_for`）——農場只能收縮、不能擴張；提議







  確認用交集後白名單。







- **上下文注入**：`chat_system_prompt`（對話面板）、`build_context_bundle`（帶入對話，農場優先、







  回退全域 `farm_context`）、請求送達——各農場 `context` 注入該農場 agent 提示詞。







- **UI**：卡片農場過濾 chip 列＋項目 🌾標籤；面板 session 列 🌾標籤；通知前綴農場名。農場透過







  HA 原生 subentry 流程管理。







- **向後相容**：無 subentry＝單農場 legacy 模式，一切如舊。







- **翻譯**：`config.step.farm.*`＋`config.error.name_required`＋abort（en＋zh-Hant）。







- **測試**：新增 28 式（get_farms／resolve_farm／farm_context_for／farm_allowlist_for 交集／







  chat_system_prompt／_new_farm_id／_farm_schema／supported_subentry_types／storage 過濾）；







  168 passed。







- **HA API 研究**：subentry 是 HA 原生（`ConfigSubentry`／`ConfigSubentryFlow`／







  `async_get_supported_subentry_types`，都在 `homeassistant.config_entries`——`homeassistant.







  config_flow` 在 2025.12+ 已移除，故專案本來就從 config_entries import）；參考整合 anthropic／







  google_weather／google_generative_ai_conversation。前端經 config 元件的 subentry flow manager







  觸發——整合只需宣告支援類型＋實作 handler。















**.224 現況**：v0.11.0 部署並驗證（資源 ?v=0.11.0、entry loaded、六服務、







`supported_subentry_types={farm:{supports_reconfigure:true}}`）。多農場 E2E 實測通過：經







subentry flow API 建兩條農場 subentry（提交用 top-level 欄位、非 user_input 包裝）→







get_farms 讀 farm_id/context/allowlist → post_message 按農場名稱標記項目 → ws_list farm







過濾（3→2 項）→ 卡片農場 chip 列＋點擊過濾＋項目 🌾標籤（截圖＋DOM 雙驗證）→ 向後相容







（17 筆舊項目未綁定、只在「全部」）。測試產物已清理（農場 subentry 刪除、測試 item







cleared）。注意：`config_entries/subentries/list` WS 回應省略 data 欄位（server 端







get_farms 讀真實資料）；REST 服務呼叫回 `[]`（不回 handler dict）。























### 補記七（v0.11.1 面板新對話農場選擇器，2027-01-01）















**選項 B 殘項續**——AI 對話面板加農場選擇器，補齊面板 UI：















- **選擇器**：面板頁首於 `this._farms.length` 時顯示下拉——「🌾 未綁定（全域上下文）」







  （預設）＋各農場；選取更新 `this._newChatFarm`。







- **綁定**：`_newChat()` 於有選農場時帶 `farm_id` 給 `chat_create` → session 帶 `farm_id` →







  agent 經 `chat_system_prompt` 取得該農場上下文。







- **CSS**：`.aichat-farm-sel`（圓角下拉、跟隨面板色盤）。







- **後端零變更**：`chat_create` 的 `farm_id` 參數 v0.11.0 已實作。







- **測試**：168 passed（面板為 JS、node --check OK；chat_create farm_id 路徑由 v0.11.0







  resolve_farm／create_chat 單元測試覆蓋）。















**.224 現況**：v0.11.1 部署並驗證（資源 ?v=0.11.1、entry loaded、面板提供 selector marker）。面板







選擇器 E2E 實測通過：建測試農場後面板頁首選擇器渲染（options：未綁定＋農場）；選農場→







`_newChatFarm`→點「＋ 新對話」→新 session 綁定 `farm_id`（chat_list 實測）；legacy 對話未綁定







（預期）。測試產物已清理（測試對話刪除、農場 subentry 刪除）。注意：卡片深嵌套 7 層 shadow







root（home-assistant→…→hui-grid-section），BFS 須穿透最底層；重啟後 initially「載入中...」為







正常載入狀態。























### 補記八（v0.11.2 面板 session 農場過濾，2027-01-01）















**選項 B 殘項續**——AI 對話面板側欄加農場過濾 chip 列，補齊面板農場體驗：















- **chip 列**：側欄頂部於 `this._farms.length` 時渲染「全部」＋各農場（🌾名稱）chip；







  點擊設 `this._sessionFarm` 並重渲染。







- **過濾**：session 清單渲染 `shownSessions`（`_sessionFarm` 非 null 時按 `farm_id` 過濾）；







  結果空顯示「這個農場還沒有對話」。







- **重置**：`_refresh` 時 `_sessionFarm` 指向已刪農場→自動回全部。







- **CSS**：`.aichat-farm-chips`／`.aichat-farm-chip`（小圓角 chip、active 態用主色）。







- **後端零變更**：session 已帶 `farm_id`（v0.11.0 實作），面板純前端過濾。







- **測試**：168 passed（面板為 JS、node --check OK）。















**.224 現況**：v0.11.2 部署（4 檔 sha256 match、check_config valid、重啟完成；卡片頁尾確認 v0.11.2）。E2E：agent 瀏覽器無法渲染 Lovelace 視圖（環境限制、與 .223 教訓同源——hui-sections-view 缺失、根總覽亦空白，與卡片程式碼無關）→ 視覺驗證交使用者瀏覽器：使用者確認側欄農場 chip 列渲染（全部／🌾驗證農場A／🌾驗證農場B）、點擊收窄 session 清單至該農場、點全部還原。驗證資料（2 農場、2 綁定 session）已清理（sub_after=0、僅剩原有 session）。















### 補記九（v0.11.3「帶入 AI 對話」按鈕修復，2027-01-01）















**Bug**：按「帶入 AI 對話」完全沒反應。實測診斷三問題疊加：







- start_chat 前置寫入送完整 chat completion 給本地 LLM（實測 18.2 秒、seeded=true），期間按鈕無停用、無變字、無 toast——卡片完全靜默。







- hermes_webapp_url 未設定（實測空）→ 完成後 window.open 不執行→ Webapp 不開。







- 儀表板為 http（非安全上下文，實測 isSecureContext=false、navigator.clipboard=undefined）→ 剪貼簿複製失敗（toast 顯示「已備妥」非「已複製」）。















**修復**（feed_card.js，後端零變更）：







- **即時回饋**：`_chatPending` Set 追蹤 in-flight 項目；按下即停用按鈕＋文字變「⏳ 帶入中…」＋立刻 toast「正在帶入 AI 對話…（前置寫入需十餘秒）」；60s 輪詢重渲染時維持 pending 態；失敗時移除 pending＋還原按鈕。







- **剪貼簿 http 備援**：新增 `_legacyCopy()`（document.execCommand('copy')＋暫時 textarea）；navigator.clipboard 不可用時自動備援，http 下仍複製得到上下文。







- **版本**：0.11.3（const/manifest/兩支 JS 同步）。















**測試**：168 passed；node --check OK；繁中閘門 CLEAN。















**.224 現況**：v0.11.3 已透過 Marketplace 部署（installed_version=v0.11.3；服務中的 feed_card.js 繞過快取 fetch 確認含 _chatPending／_legacyCopy 標記）。Marketplace 在 .224 可用——使用者先透過 Marketplace 面板成功更新到 v0.11.2，再本版改由 Marketplace WS 安裝（refresh → releases 確認 v0.11.3 → install → installed_version 立即收斂），先前 core#191838「hacs.json missing」的顧慮未再現；File editor ingress 401 是死路、已棄。待使用者硬重新整理瀏覽器驗證按鈕回饋。Webapp 直開（hermes_webapp_url）待使用者提供網址後另行設定。























### 補記十（v0.12.0 帶入 AI 對話目標使用者可選，2027-01-02）















**背景**：使用者問——「如果沒有設定好 webapp，那可否將『帶入 AI 對話』帶入我們自己的『AI 對話』（面板）中？帶入 webapp 和帶入 AI 對話有何本質上的不同嗎？」評估結論：後端 `chat_create(item_id)` 早就能從 feed 項目建面板對話（v0.4.0 已實作）、但前端從未用 item_id 呼叫它——缺的是純前端路由。使用者選做法 (c)「使用者選」。















**實作**（Options 全域目標＋前端路由）：







- **新選項** `ai_chat_target`（panel｜webapp，預設 **panel**）：runtime.py DEFAULTS＋config_flow.py 選項 schema 加 SelectSelector；ws_list 與 ws_snapshot 皆暴露（卡片與通知模組都讀得到）。







- **卡片路由**（feed_card.js）：`_chatTarget` 自 list 回應讀取；「帶入 AI 對話」按鈕依目標分流——panel → `chat_create(item_id)`（建立後 toast「已帶入 AI 對話面板…請至 AI 對話面板查看」、按鈕變「繼續對話（面板）」、重壓只指引不重複建）；webapp → 原有 `start_chat` 行為。







- **通知路由**（uninus_ai_feed_notify.js）：`S.chatTarget` 自 snapshot 讀取；startChat 同分流。







- **版本**：0.12.0（const／manifest／兩支 JS 同步）。















**本質差異**（webapp vs 面板，已記入 DESIGN 決策 L）：底層 AI 相同（hermes-ha-addon `/v1/chat/completions`＋X-Hermes-Session-Id）；差異在 session 歸屬（Hermes 後端 vs 整合 store.chats）、可用性（Web UI 在 aarch64 易 OOM＋需設 URL vs 面板內建永遠可用）、功能層（原始 agent vs 整合管理＋提議／確認／農場／串流）。兩套 session 不互通。















**部署**：v0.12.0 已透過 Marketplace 安裝（installed_version=v0.12.0、status=pending-restart；服務中的 feed_card.js 繞過快取 fetch 確認含 _chatTarget／ai_chat_target／chat_create 路由標記、len 39111）。本版含後端變更（config_flow／api／runtime）——Options 選項與 list／snapshot 暴露要 HA 重啟才生效；但面板目標本身不依賴新後端（`chat_create(item_id)` 是既有的）、前端讀不到 `ai_chat_target` 時預設 panel，故硬重新整理後「帶入 AI 對話」即先以面板預設運作、無需重啟。Options 目標切換（panel／webapp）待 HA 重啟後可在選項表單設定。















**測試**：170 passed（新增選項契約測試 2 式：schema 含 ai_chat_target＋DEFAULTS 預設為 panel）；node --check OK ×3；繁中閘門 CLEAN ×3。























### 補記十一（v0.12.1「帶入 AI 對話」面板立即刷新熱修，2027-01-02）















**問題**：v0.12.0 後「帶入 AI 對話」（chat_create）能建面板對話（實測 21.8 秒、seeded=true、對話標題取自項目），但卡片與面板之間沒有溝通——面板靠 60 秒輪詢更新對話清單，對話建好後最長要等 1 分鐘才顯示，使用者感知為「沒作用」。















**修復**：ws_chat_create 在 async_save 後發 `EVENT_CHAT_CREATED`（uninus_ai_feed_chat_created，帶 chat_id／farm_id）；面板訂閱該事件→`_onChatCreated` 立即把 `_activeId` 設為新對話＋清草稿＋捲到底＋`_refresh` 重載（不再等 60 秒輪詢）。版本 0.12.1。















**測試**：170 passed；node --check OK ×2；繁中閘門 CLEAN ×4。















**部署**：透過 Marketplace。本版含後端變更（api.py 發事件）——要 HA 重啟才生效；面板變更（chat_panel.js）要硬重新整理才生效。















### 補記十二（v0.12.2「帶入 AI 對話」按鈕 `_toast` 崩潰熱修，2027-01-02）















**問題**：使用者反覆回報按「帶入 AI 對話」按鈕會卡在「帶入中…」、等 60 秒以上也沒建立對話。這次直接在瀏覽器操作真實按鈕重現（不是只 WS 直測 chat_create）：點擊處理常式設 `_chatPending`、把按鈕改成「帶入中…」後呼叫 `_toast` 提示——但 `_toast` 呼叫 `this.shadowRoot.body.appendChild(t)`，ShadowRoot 是 DocumentFragment、沒有 `.body` 屬性（值是 undefined），`undefined.appendChild` 丟出 `TypeError: Cannot read properties of undefined (reading 'appendChild')`。這行在 `try` 區塊與 `chat_create` 之前，例外直接中斷處理常式→`chat_create` 從未發送→沒建立對話→`_chatPending` 沒清除→按鈕永久卡死（`_chatPending` 守衛也擋住重壓）。Git 追溯：這個 `_toast` 寫法自卡片首個實作（83de65e）就存在——toast 從未成功顯示、按鈕流程被它攔在 `chat_create` 之前。前幾輪判定的「本地 LLM 時好時壞」只是 WS 直測 chat_create 看到的現象；真正的斷點於這個前端例外。















**修復**：`_toast` 改用 `this.shadowRoot.appendChild(t)`；`:host` 加 `position:relative`，讓 absolute 定位的 toast 錨定卡片（彈層 mask 是 `position:fixed`、不受影響）。















**驗證**：在瀏覽器把 `_toast` 換成修復版後按按鈕——chat_create 正確發送（chat_list 2→3、對話建立）、toast 無例外、元素正確渲染。170 passed。版本 0.12.2。















**部署**：純前端（feed_card.js）。透過 Marketplace 部署＋使用者硬重新整理（取 ?v=0.12.2 新 JS）即生效、不用重啟 HA。















### 補記十三（v0.12.3 鏈結實測收尾——封閉鏈驗證＋兩懸案結案＋就地更新留史，2027-01-02）















**背景**：前次 session（02:15）實測 request_ai→agent→post_message 得出「鏈沒結案」結論並記錄兩異常（sim-probe 探測循環來源不明、sim_pump_p01 消失）。本 session 接續驗證。















**封閉鏈驗證（server 端讀回，非 agent 自述）**：







- 請求 `1a2d26d27dc-5702cea4c0`（請 AI 診斷土壤濕度問題）status=**done**；history：02:04 建立→02:06 送達逾時（TimeoutError，v0.3.6 選項 C 保持可結案）→02:15「結果已回報」。







- `sim_soil_z1` 項目就地更新成功：update_count=2、body_md 669 字元完整入庫（agent 自述「body_md 無法從 HA 讀回」是它自己的讀取路徑問題——REST 呼叫回 200 但 response 不解讀，內容實際已寫入）。







- requests_queued=0、active=4，與 agent 儀表板回報一致。







- **前次「沒結案」是 2 秒誤判**：前次 session 02:15:39 寫下結論、agent 02:15:41 回報落地。教訓：驗證鏈結要等完整 agent 回合（本地 LLM 可達 10 分鐘以上），且以 server 端讀回為準、不以單次檢查為準。















**兩懸案結案**：







- 異常①「sim-probe 探測循環」＝**agent 自身的 transport 測試**（02:02 建立→02:09「transport probe」→02:12「probe A long ascii」→02:16 admin ack＋全部清除）。agent 在 ha_call_service 長中文 payload 損壞後自行改用 REST 直呼，過程中用 post_message 做通道探測。非外來程序、非整合 bug。







- 異常②「sim_pump_p01 消失」＝**被 probe 就地覆蓋後清除**，非刪除。item id `1a2d26ac704`（02:02:22 建立）即 P-01 項目的 id，內容現為 probe、update_count=5、status=cleared。程式碼查證：store 從無刪除 active 項目的路徑（唯一移除是歸檔上限 500 的驅逐，遠未觸及）。**無從追溯原內容的根因＝v0.12.3 之前 dedupe upsert 不留任何歷史**。















**修補（v0.12.3）**：







1. `storage.upsert_message`：就地更新時若標題或嚴重性改變，留一筆歷史「就地更新 #N（原為 severity「標題」）」＋actor＝來源；內容相同的例行重貼不記（避免洗掉有意義歷史）。測試 `tests/test_upsert_history.py` 4 式。







2. `runtime.AGENT_TASK_SYSTEM_PROMPT`：加入 REST 後援指示——長中文 payload 經 ha_call_service 參數傳輸損壞（JSON 解析錯誤）時，改用終端機直呼 `$HASS_URL/api/services/uninus_ai_feed/post_message`＋Bearer `$HASS_TOKEN`，payload 先寫暫存檔避免 shell 跳脫。測試 `tests/test_agent_prompt.py` 3 式。















**測試**：177 passed（170 既有＋7 新）；node --check ×3 OK；繁中閘門 CLEAN（抓出一處簡體殘留並修正）；版本契約 0.12.3 四檔同步。



### 補記十四（v0.12.4——滑鼠無法選取訊息文字修復：sections 檢視 user-select:none＋click 重建清選取，2027-01-02）







**使用者回報**：網頁上無法用滑鼠拖曳選取卡片／對話面板的訊息文字（無法 copy）。







**根因（兩層，皆實證）**：



1. **檢視層（主因）**：HA core 新檢視型別 `hui-sections-view`（.224 dashboard-uninus 與同家族儀表板使用）對整個檢視設 `user-select:none`——實測卡片內容文字的祖先鏈全為 none（span→hui-card→ha-sortable→hui-grid-section→hui-section→hui-sections-view→hui-view→hui-root）。檢視內所有文字在瀏覽器層級即無法滑鼠選取。先前的離屏 harness 測不到這層（測試容器不在 sections view 內、程式化選取亦繞過滑鼠路徑）。



2. **卡片層（次因）**：列／橫幅／過濾 chip／已收悉標題的 click 處理程序都呼叫 `_render()`——滑鼠拖曳選取後 mouseup 觸發 click→整棵重建清掉選取（實測 selCollapsedAfterRender=true），且列會意外展開。另外 `set hass` 在每次 HA 狀態變化時觸發 `_refresh()`→無條件重建→選取隨時被清（不只 60 秒輪詢一次）。







**修復（v0.12.4）**：



1. `:host` 明示 `user-select:text`（卡片＋面板）——覆寫繼承而來的 none；「不可選頁面中的可選島嶼」標準模式，先行實證 Chrome 有效（none 宿主下 text 子元素 computed=user-select:text 且可程式化選取）。通知彈窗（body 層級）同時補同一規則（防禦性）。



2. 拖曳 click filter（卡片＋面板）：capture 階段記 mousedown 座標；click（capture）位移 >6px 視為選取拖曳→stopPropagation＋preventDefault——選取拖曳不再誤觸展開/POPUP/切換 session、選取不被重建清掉；一般點擊（≤6px）照常通過（實證：60px 拖曳 handler 0 次、2px 點擊 1 次）。



3. `_refresh` 變更檢測（卡片＋面板）：server 回應 JSON 指紋相同即跳過 `_render()`——hass 更新／輪詢／事件去抖不再不斷重建，選取得以持續。







**驗證**：node --check ×4 OK；繁中閘門 CLEAN；177 passed（版本契約 0.12.4 四檔同步）；部署後 harness 重測通過（none 宿主下選取恢復、拖曳 filter、變更檢測跳過重建）。

### 補記十五（v0.12.5——變更檢測指數紋排除 server_time，2027-01-02）



**問題**：v0.12.4 部署後 harness 實測 `_refresh` 變更檢測永不命中——WS `uninus_ai_feed/list` 回應含 `server_time`（每次呼叫都變的時間戳，實測 08:21:42.194 vs 08:21:43.012），JSON 指數每次不同，選取仍會被輪詢清掉（selSurvived=false）。



**修復**：`JSON.stringify` replacer 將 `server_time` 排除在指數外（卡片＋面板兩處）。



**教訓**：對 server 回應做變更檢測前，先實測連續兩次回應的位元組穩定性——混入時鐘欄位會讓偵測失效。

