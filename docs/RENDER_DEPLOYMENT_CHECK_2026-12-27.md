# taihakka2 線上部署檢查

檢查日期：2026-12-27。僅檢查與建立獨立測試訪客的第一站紀錄，沒有變更 GitHub、Render 環境變數、方案或部署，也沒有啟用 HakkaGPT。

## 結論

網站已成功上線，但 GoHakka 尚不能使用，學習進度目前只有同一執行環境中的短期保存，尚不具可靠的跨重啟／重新部署持久性。

## 儲存庫與部署版本

- GitHub：[nokosii/taihakka2](https://github.com/nokosii/taihakka2)，公開儲存庫，預設 main。
- 本次 head：`ac96c76c8378b8a7d2e28b481d4aa284dd93079a`。
- Render：[taihakka2](https://taihakka2.onrender.com/)，服務 `srv-dcob0mbtqb8s73f8q4ag`。
- Render 後台顯示 Live，Last successfully deployed commit 與上述 GitHub head 一致。
- 線上首頁 HTML、app.js 與 style.css 的 Git blob SHA 與 repo 完全相符。
- Build command：`pip install -r requirements.txt`。
- Start command：`uvicorn app.main:app --host 0.0.0.0 --port $PORT`。
- 實際方案 Free，區域 Oregon；與 repo render.yaml 的付費方案／Singapore 設定不同。不可把檔案中的設定當成實際已套用。
- 後台 Health Check Path 未填；但手動 GET `/healthz` 回 HTTP 200、`{"status":"ok"}`。

## 實測結果

| 項目 | 結果 |
|---|---|
| 首頁與靜態資源 | HTTP 200，內容與 GitHub 相符 |
| `/healthz` | HTTP 200、status ok，證明當時應用與目前資料庫可讀 |
| `/api/bootstrap` | HTTP 200、gohakka false、hakkagpt false |
| 四縣翻譯 | HTTP 503、尚未設定 GoHakka API 金鑰 |
| 海陸翻譯 | 同上 |
| 四縣標準 TTS | 同上 |
| 海陸標準 TTS | 同上 |
| ASR 設定檢查 | 送入人工建立的靜音 WAV，HTTP 503、相同缺少金鑰訊息；未測真人辨識品質 |
| HakkaGPT | 程式與線上 bootstrap 均為停用，本次沒有向 HakkaGPT 發請求 |
| 觀光景點 | HTTP 200、12 筆、非過期快取 |
| 本季活動 | HTTP 200、7 筆、非過期快取 |
| 美食 | HTTP 200、0 筆，頁面目前沒有可顯示內容，不能算內容完整 |
| 觀光行事曆 | HTTP 200、12 筆、非過期快取 |

GoHakka 503 在本站讀取金鑰階段即發生；不是已送往供應者後被判定金鑰錯誤。修好變數後仍須重新測試授權與回應。

## 已核實的 Render 設定缺漏

透過使用者已登入的 Render Dashboard 檢視本服務：

- Environment Variables 沒有任何項目。
- Secret Files 沒有任何項目。
- 沒有連結 Environment Group。
- Free compute 不支援 Persistent Disk，Disk 頁面顯示需升級才可使用。

因此不是只靠公開端點猜測：本服務尚未取得 GoHakka 金鑰、DATABASE_URL、APP_ENV、固定 SESSION_SECRET 或教師密碼。

## 學習紀錄實測與限制

使用獨立 HTTP client 測試訪客，不使用真實學生或既有使用者 Cookie：

1. 新訪客 bootstrap 為空進度、0 點。
2. 完成第一站後回傳 `[1]`、100 點。
3. 再次送出第一站完成仍為100點，未重複發點。
4. 關閉連線後，以同一 Cookie 建立另一個 client，仍讀回第一站與100點。
5. 不帶原 Cookie 的另一名訪客仍是空進度、0點，彼此隔離。

以上證明當前程序中的寫入、讀取與訪客隔離正常，**不等於跨重新部署持久保存正常**。

根據 repo 程式：沒有 DATABASE_URL 時使用 `sqlite:///./taihakka.db`；沒有 SESSION_SECRET 時每次程序啟動產生新隨機金鑰。本服務既沒有持久磁碟也沒有上述變數，因此重新部署可能重置資料檔，程序重啟也會使舊訪客 Cookie 無法通過原本的簽章驗證。

沒有重新啟動正式服務來實測資料遺失，以免影響目前的使用者。

## 應補設定

在**這個 Web Service** 的 Environment 設定，保留金鑰於私密環境，不貼到 GitHub：

| 名稱 | 值／用途 |
|---|---|
| GOHAKKA_TRANSLATE_URL | `https://gi.ouob.net` |
| GOHAKKA_TRANSLATE_TOKEN | 新版翻譯專用 JWT |
| GOHAKKA_BASE_URL | `https://api.gohakka.org` |
| GOHAKKA_TTS_TOKEN | Pro 語音合成金鑰 |
| GOHAKKA_ASR_TOKEN | 語音辨識金鑰；依供應者授權使用 |
| DATABASE_URL | 已建立且可持續保留的 PostgreSQL 連線字串 |
| SESSION_SECRET | 固定保存、至少32字元的隨機秘密，勿隨部署更換 |
| APP_ENV | `production` |
| TEACHER_PASSWORD | 先導教師登入用的強密碼 |

另外將 Render Health Check Path 設為 `/healthz`。先確保持久資料庫可用，再啟用 APP_ENV=production；目前程式會拒絕在 production 模式使用預設 SQLite，避免錯誤地宣稱正式資料已持久化。

若需新增付費 PostgreSQL 或升級方案，先依實際報價與資料存放需求決定。本次未建立或購買任何資源。正式六秒目標亦不宜以會休眠的 Free web service 作驗收基準。

HakkaGPT 不需要填入任何設定，本版繼續維持停用。

## GitHub 上傳差異

本次 repo tree 找不到 `.github/workflows/check.yml`、`.gitignore` 與 `.env.example`，GitHub Actions 的這個 head 也沒有 push workflow run。

repo 卻包含 `taihakka.db`、`__pycache__/*.pyc` 及 `test-results`。建議補回忽略檔與 CI，並將開發資料庫、編譯快取及測試結果移出版控；資料庫若已有需保存內容，先備份，再做移轉與清理，不可直接刪除唯一資料。

本次沒有讀取或公開資料庫內的任何學習內容，也未變更 repo。

## 下一輪確認

補正變數與持久資料庫後，再測兩腔翻譯、兩腔 TTS、真實測試音訊 ASR；確認 Secure Cookie／production 設定、第一站讀回、教師教材流程。經確認有備份及持久資料庫後，才安排可控重啟／重新部署，驗證同一測試訪客的進度仍存在。

參考：[Render Environment](https://dashboard.render.com/web/srv-dcob0mbtqb8s73f8q4ag/env)、[Settings](https://dashboard.render.com/web/srv-dcob0mbtqb8s73f8q4ag/settings)、[repo 資料庫設定](https://github.com/nokosii/taihakka2/blob/ac96c76c8378b8a7d2e28b481d4aa284dd93079a/app/db.py)、[repo Session 與健康檢查](https://github.com/nokosii/taihakka2/blob/ac96c76c8378b8a7d2e28b481d4aa284dd93079a/app/main.py)。
