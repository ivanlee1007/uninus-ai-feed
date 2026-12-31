# UNiNUS AI Feed — 開發進度與交接

> 快照日期：2026-12-31。給新 session 接手用；隨開發進展更新本檔。
> 設計與決策見 [DESIGN.md](DESIGN.md)；安裝與選項見 [README](../README.md)。

## 一、目前狀態快照

| 項目 | 狀態 |
|---|---|
| 倉庫 | `ivanlee1007/uninus-ai-feed`、分支 `main` |
| 最新版本 | **v0.3.1**（commit `27ceb87`、tag `v0.3.1`） |
| 測試 | **69 passed**（測試 venv：HA 2025.12.0） |
| .222 已裝 | v0.3.0（經 Marketplace、倉庫 id `1518131622`）——**v0.3.1 尚未部署** |

## 二、近期完成（v0.3.1）

**修復：選項流程重開時不回帶已存值（使用者感知為「設定不會記得」）。**

- 根因：`async_step_init` 用靜態 `_options_schema()`、缺 `add_suggested_values_to_schema`。選項本身**有存進去**（`get_options` 讀 `entry.options`、`_on_options_update` 會套用），只是表單沒回帶。
- 修法：改用 `self.add_suggested_values_to_schema(_options_schema(), self.config_entry.options)`。
- 測試：新增 `tests/test_options_prefill.py`（全回填／空 options 不回填／部分回填 3 式）。
- 版本同步：`manifest.json` == `const.VERSION` == 卡片 `CARD_VERSION`（0.3.1）。

## 三、.222 環境狀態（測試環境，由 .223 遷來）

- **.222**＝`192.168.1.222`（home.uninus.com.tw:8123）、HAOS 2026.12.4。**仍是正式站**（`irrigation-control` v0.7.6 在跑）——使用者已準開發期間修改／安裝／寫入／重啟，但仍須避開正式灌溉服務。
- **hermes add-on**：`0a6523c6_hermes_agent` v1.3.19、started。
  - `/v1/` 已上線：`https://192.168.1.222:8443`（無 Bearer → 401＝驗證有作用）。Enable API Server＝ON；Access Password 由使用者設。
  - Web Dashboard 停用（`hermes: error: unrecognized arguments: --skip-build --isolated`）——不擋 `/v1/` 也不擋 ai_feed。
  - LLM：`.220:8000`（Qwen4-35B-A3B-GGUF）——設在 hermes 自身組態（`~/.hermes/`）、不在 add-on 選項。
- **ai_feed**：經 Marketplace 安裝、v0.3.0、`local_path /config/custom_components/uninus_ai_feed`。
  - **Marketplace 快取過期**：`available_version` 仍 v0.3.0（`last_updated` 2026-12-30）、還沒抓到你剛發布的 v0.3.1 → 不提供更新（`pending_upgrade: false`）。
  - 選項裡有除錯時寫入的測試值 `farm_context=DIAGTEST`（已存）——**待清除**。
- **.223**（`192.168.1.223`、HA 2026.12.3）：舊測試環境、**已棄用**。hermes add-on OOM 崩潰（gateway down）。ai_feed entry 已載入（v0.3.0）。

## 四、下一步（TODO）

1. **部署 v0.3.1 到 .222**——兩條路：
   - a. 使用者從 Marketplace 介面重新整理 ai_feed 倉庫 → 更新到 0.3.1（先例：hermes 快取過期是靠重加倉庫解決）。
   - b. 給檔案路徑（Samba／SSH／File editor 任一種）→ 直接把 0.3.1 檔案寫進 `/config/custom_components/uninus_ai_feed/`＋重啟。
2. **.222 驗證選項表單回帶**：開選項 → 已存值應顯示。
3. **清除 DIAGTEST**（`farm_context`）。
4. **組態 ai_feed**（.222）：
   - `hermes_base_url` ＝ `https://192.168.1.222:8443`（不帶 `/v1` 後綴；`hermes_post` 自動補 `/v1/chat/completions`）
   - `hermes_verify_ssl` ＝ `false`（自簽憑證）
   - `hermes_model` ＝ `local`（預設）
   - `hermes_api_key` ＝ *** password）——**使用者填**（秘密、助理不代輸入／不知道值）
5. **dashboard＋卡片**（.222）。
6. **端到端驗證**：agent 寫訊息進 feed、三層 UX、設備控制按鈕、文字指示、帶入 AI 對話。
7.（選做）.223 除役清理。

## 五、關鍵約束與慣例

- **Feed 是純顯示通道**：agent 只有寫訊息權限、無設備控制；設備控制＝AI 提議＋後端驗證（allowlist＋denylist＋管理員限定＋按壓時重驗證＋動作歷史）；文字指示不得繞過 allowlist 邊界。
- **Agent 使用專用、可撤銷的 long-lived token**。
- 所有面向使用者的文字（含程式碼註釋、文件、chat 回覆）必須**繁體中文**，每次寫入後跑 zh-hant-writing 管線。
- 測試 venv：`C:/Users/ivanl/AppData/Local/hermes/cache/scratch/uaf-test-venv`（HA 2025.12.0）；跑 pytest 須清 `PYTHONPATH`、設 `TMPDIR`／`TEMP`／`TMP` 到 `scratch/uaf-tests-tmp`。
- 版本同步：`manifest.json` == `const.VERSION` == 卡片 `CARD_VERSION`（`test_version_contract` 強制）。
- 環境參照（vault handle 等）在 **agent memory**（本檔不寫值；handle 非密碼本身）。