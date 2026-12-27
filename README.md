# TAiHakka 桃園大客家第二期

以現行 taihakka.org 的品牌、角色陪伴及四縣／海陸雙腔體驗為起點，建立「客庄車票旅程」RWD Web App。本目錄是一個可獨立執行、上傳 GitHub 及部署 Render 的**先導實作**，不是整個十個月採購案的驗收成品。

服務決策：使用 GoHakka；**HakkaGPT 暫不連接**；保留桃園官方觀光 Open API。使用者已將原先導版部署至 nokosii/taihakka2 與 Render；本次新增功能須經合併與部署後才會出現在正式站，本次沒有建立或購買新的 Render 資源。

新增整合：探索桃園頁預設使用附件建置的311筆、13區景點資料庫，提供全庫搜尋、行政區篩選、分頁與原文溯源。點選景點可請 Gemini 整理特色並帶到客語練習；設定 `GEMINI_API_KEY` 與 `GEMINI_MODEL` 即可啟用。HakkaGPT 仍停用。詳見 [景點資料庫與 Gemini 說明](docs/TOURISM_DATABASE.md)。

## 已實作

- 七個響應式頁面：旅程、生活練習、文章、聲音、桃園探索、學習護照、教師工作台。
- 九站任務：領票、收華語詞意卡、組句、蓋章、逐站解鎖；伺服器保存進度，每站只發一次點數。
- GoHakka 新版翻譯：四縣／海陸腔，短句比較實際翻譯候選，可修訂並下載原始回傳 JSON。新版服務未附拼音，畫面如實標示；保留 Pro adapter 供具備獨立授權時使用。
- GoHakka ASR：瀏覽器錄音轉單聲道 WAV，回傳辨識文字。**不將辨識結果冒充音節評分**。
- GoHakka TTS：文字確認後合成標準音；含阿拉伯數字的輸入先提示修改。
- 自訂聲音試聽：錄音／WAV 上傳、逐字稿、授權確認、3–10 秒及 1 MB 檢核；不保存聲紋。
- 桃園觀光：景點、本季活動、美食、當年行事曆；伺服器代理、15 分鐘快取、來源／同步時間、失敗提示；可帶到翻譯練習。
- 教師：密碼登入、教材新增／修改、草稿→待審→發布→下架；一般訪客只能取得已發布教材。
- SQLite 本機開發、PostgreSQL 正式環境；Render Blueprint、健康檢查與 GitHub Actions。

## 執行

需要 Python 3.12。

```powershell
cd 'C:\AAA研究\2025研究案\桃客局_Ai桃園客語學習網\taihakka-phase2'
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
# 以編輯器設定 .env 的 SESSION_SECRET、TEACHER_PASSWORD、GOHAKKA_TRANSLATE_TOKEN、GOHAKKA_TTS_TOKEN 及 GOHAKKA_ASR_TOKEN
.venv/Scripts/python -m uvicorn app.main:app --env-file .env --reload --host 127.0.0.1 --port 8765
```

開啟 http://127.0.0.1:8765 。互動 API 文件在 `/docs`，健康檢查在 `/healthz`。

未填 GoHakka 金鑰仍可操作旅程與教材流程；翻譯、辨識及合成會明確回傳 503，不會產生假的客語或錄音。教師密碼未設定時不可登入。

本次已依使用者指定的「建立新版 HakkaGPT 介面」對話，在本機私密環境沿用 GoHakka 的分流設定。真實串接結果：兩腔短句翻譯各 3 個候選、兩腔標準 TTS、四縣 ASR 均 HTTP 200；桃園觀光四類也已實際讀取。參考聲音合成尚未使用真人錄音做實測。測試報告見 docs/VERIFICATION.md。

## GitHub → Render

詳細步驟見 [部署說明](docs/DEPLOYMENT.md)。上傳時以**此資料夾內容**作為儲存庫根目錄，避免把工作區研究文件一併上傳。`render.yaml` 已設定 Web Service、PostgreSQL、環境變數及健康檢查。

```powershell
.venv/Scripts/python -m pytest -q
node --check static/app.js
```

## 範圍與限制

正式客語教材、兩腔人工審校、2.5D 六位角色及九套完整場景、既有會員與紀錄移轉、班級／獨立教師帳號、認證題庫、音節與聲調模型、長期聲紋建模、名人授權、連續登入／扭蛋／證書、新聞內容供應、效能及資安驗收尚未完成。本版使用原創 SVG 示意場景，並未將它充作 coreplay 的正式美術交付。

闖關目前示範華語詞意與組句流程，標示為流程體驗；尚不能視為完成客語教學課程。新增教材必須由教師自行校訂。教師送審與發布目前由同一先導角色操作，不具正式雙人審核。

目前訪客以簽章 Cookie 辨識，資料存在伺服器資料庫，清除 Cookie 後無法找回；尚未與第一期會員整合。本版亦未連接原站資料庫或取得原站程式碼，屬於可供整合的獨立應用。

錄音留在瀏覽器記憶體，按下辨識／合成時經本站伺服器轉送 GoHakka，本站不落地保存原始錄音。不代表供應者也不保存：正式上線前須確認 GoHakka 的保存、處理地點及資料使用條款。

單一執行個體採記憶體節流／觀光快取；擴展為多實例前須改用共用快取與流量配額。未完成 6 秒 SLO、20 萬月互動或校園同時使用驗證。本版不提供離線 AI／PWA 背景同步。

## 設計與技術依據

- [第二期系統設計與分工](docs/SYSTEM_DESIGN.md)
- [API 整合與後續擴充](docs/API_INTEGRATION.md)
- [GoHakka 公開 API 文件](https://api.gohakka.org/v3/pro/docs)
- [桃園觀光 API 一覽](https://travel.tycg.gov.tw/open-api) / [Swagger](https://travel.tycg.gov.tw/open-api/swagger/ui/index)
- [Render Blueprint](https://render.com/docs/blueprint-spec)

本機 `docs/*-openapi.json` 為開發時取得的規格快照。API 可能更新，正式串接應再次比對。
