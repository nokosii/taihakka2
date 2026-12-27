# GitHub 與 Render 部署

## 1. 先確認本機版本

此專案使用 FastAPI 同時提供前端靜態檔與後端 API，因此 Render 應選 **Web Service**，不可只部署為 Static Site。正式服務使用 PostgreSQL；Render 暫存檔案系統不作為學習紀錄的長期資料庫。

```powershell
.venv/Scripts/python -m pytest -q
node --check static/app.js
```

## 2. 準備 GitHub 儲存庫

建議先建立 private repo `taihakka-phase2`，以本目錄作為 repo root。不要在上層研究案目錄執行 `git add .`。

```powershell
# 確認目前位於 taihakka-phase2 資料夾
git init -b main
git add .gitignore .env.example requirements.txt render.yaml README.md app static tests docs .github
git diff --cached --stat
# 確認 staged 檔案沒有 .env、金鑰、錄音、資料庫或上層研究文件，再提交
git commit -m "Build TAiHakka phase two pilot"
# 將下列 remote 替換成實際建立的 repository URL
git remote add origin https://github.com/YOUR_ORG/taihakka-phase2.git
git push -u origin main
```

目前未建立 remote，也未執行上述提交／推送。GitHub Actions 會跑後端測試與 JavaScript 語法檢查。

## 3. Render Blueprint

1. 在 Render 連接這個 GitHub 儲存庫，選擇 New → Blueprint。
2. 指定 repo 中的 `render.yaml`，檢查 Web Service 與 PostgreSQL 的當期費用後建立。設定採新加坡區域，實際資料處理與政策核定需另確認。
3. 於提示處設定 `TEACHER_PASSWORD`、`GOHAKKA_TRANSLATE_TOKEN`、`GOHAKKA_TTS_TOKEN` 與 `GOHAKKA_ASR_TOKEN`。金鑰只放 Render secrets，不要貼到 repo 或前端程式。
4. `SESSION_SECRET` 自動產生；`DATABASE_URL` 由 Blueprint 連結 PostgreSQL。
5. Build：`pip install -r requirements.txt`。
6. Start：`uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1`。
7. Health check：`/healthz`，同時測試應用程式與資料庫連線。
8. 部署完成後使用 Render 分配的 `https://...onrender.com`。只有實際部署成功後才能填寫正式網址。

目前 Blueprint 設定 `autoDeployTrigger: checksPass`，因此要保留 repo 的 CI workflow。若部署工作流與 CI 改名，重新確認 Render 的檢查條件。

`render.yaml` 的方案 ID 依本次查閱的官方 Blueprint 文件填寫：Web `0.5c-512mb`，DB `0.1c-256mb`。這些是付費資源的設定範例；本次沒有建立、購買或發布。正式開站的費用、容量及地點應先依專案核定。

若將本目錄保留為大型 repo 的子目錄，需另設 `rootDir: taihakka-phase2`，並調整 GitHub Actions 的 working-directory 與 cache-dependency-path。現有檔案預設專用 repo root。

## 4. 環境變數

| 名稱 | 用途 | 正式環境 |
|---|---|---|
| `APP_ENV` | production 啟用 Secure Cookie、HSTS 與持久資料庫檢查 | `production` |
| `SESSION_SECRET` | 簽章 session，至少 32 字元 | 必填、自動產生 |
| `TEACHER_PASSWORD` | 先導版教師登入密碼 | 必填 |
| `GOHAKKA_TRANSLATE_URL` | 新版翻譯主機，程式附加 `/v1/translate` | `https://gi.ouob.net` |
| `GOHAKKA_TRANSLATE_TOKEN` | 新版翻譯 JWT，不能當作語音金鑰 | 必填 |
| `GOHAKKA_TTS_TOKEN` | Pro TTS／自訂聲音的金鑰 | 必填 |
| `GOHAKKA_ASR_TOKEN` | Pro ASR 金鑰，依服務授權設定 | 必填 |
| `GOHAKKA_BASE_URL` | GoHakka HTTPS 主機，不含 `/v3/pro` | `https://api.gohakka.org` |
| `DATABASE_URL` | PostgreSQL 連線字串 | 由 Blueprint 提供 |
| `PORT` | Render 指定的監聽 port | 平台自動提供 |

本版不讀取 HakkaGPT 設定，也不建立 HakkaGPT 請求。

## 5. 部署後實測

- `/healthz` 回應 `{"status":"ok"}`；首頁、SVG 與前端 JS 正常載入。
- 不同瀏覽器的訪客進度各自保存；重新部署後資料庫內容仍在。
- 四縣／海陸各測一句翻譯，檢查原始 JSON 與畫面欄位。
- 經教師確認的兩腔客語各測標準 TTS；以本人授權聲音驗證自訂合成。
- Chrome Android、Safari iOS 真機檢查錄音授權、停止與 WAV 格式，並確認 3–10 秒參考音。
- 觀光四類資料可取得，官方 URL 指向正確項目；上游失敗時顯示快取或錯誤。
- 草稿不公開；教材編輯後回到草稿；教師登出後不能存取管理寫入 API。

## 6. 正式維運前

目前僅完成資料表初建，尚未導入版本化資料庫遷移。未來變更欄位前先備份，再使用 Alembic 等遷移工具管理，不能靠 `create_all` 修改既有資料表。

正式導入學校前須補獨立帳號、班級與審核權限、審核日誌、帳號復原、跨裝置學習紀錄、資料匯出及保存／刪除政策。將節流與快取改為共用服務，再進行壓力測試及安全檢測。

部署流程依 [Render Blueprint](https://render.com/docs/blueprint-spec) 及 [自動部署說明](https://render.com/docs/deploys) 建立；平台方案與欄位變更時需重新確認。
