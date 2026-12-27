# 探索桃園：附件景點資料庫與 Gemini 介紹

## 已交付內容

附件《桃園觀光景點(全).xlsx》工作表1，A1:C312；資料列2–312，共311筆、13個行政區。三欄為「所在鄉鎮市區」「景點名稱」「景點說明」。沒有必填空值、公式或重複的行政區／名稱組合。

原始檔 SHA-256：`4529e47dbed2d866a89ae6d57f4199e843f2ba1bfe716027f7a7b5781e43cfe9`。不修改原附件。行政區統一加「區」，原始三欄值、列號與工作表另行保留。

| 行政區 | 筆數 |
|---|---:|
| 中壢區 | 42 |
| 八德區 | 17 |
| 大園區 | 16 |
| 大溪區 | 56 |
| 平鎮區 | 12 |
| 復興區 | 31 |
| 新屋區 | 14 |
| 桃園區 | 29 |
| 楊梅區 | 12 |
| 蘆竹區 | 20 |
| 觀音區 | 16 |
| 龍潭區 | 25 |
| 龜山區 | 21 |
| 合計 | 311 |

附件未提供地址、座標、開放時間、官方 ID／URL 或票價。這些欄位不臆造、不自動套用同名景點的官方資料，API 明確以 null 回傳。附件內容尚未獨立查證，不能稱為官方即時資料；全部初始狀態為 `unverified`。

## 探索桃園頁

`/#explore` 預設顯示「景點資料庫」，新增：

- 全庫搜尋名稱、介紹與行政區；行政區可搭配關鍵字篩選。
- 每頁18筆，前後分頁與總筆數；不再只搜尋官方第一頁的十二筆。
- 景點詳細視窗顯示完整附件原文、檔名、工作表與列號。
- 「Gemini 特色介紹」整理該景點重點，與原始文字分開呈現。
- 原文與 AI 介紹都可帶到生活客語練習；兩腔翻譯／語音仍由 GoHakka 處理。

原官方 API 景點、活動、美食與行事曆保留在其他分頁，不混成同一來源；這次不更動原官方 API 同步規則。

## 資料庫與可移轉成果

`data/tourism_seed.json` 是311筆資料的版控種子，包含來源雜湊、記錄雜湊、品質摘要與原始列值。程式啟動時檢查完整性，首次將來源與景點匯入目前 DATABASE_URL 指定的資料庫；相同版本再次啟動不重複匯入，也不清除學習進度。

SQLite 開發與 PostgreSQL 正式環境使用相同 SQLAlchemy 模型。新增資料表由 `create_all` 建立，不變更既有學習／教材欄位；未來改表結構仍須版本化 migration。

| 資料表 | 用途 |
|---|---|
| tourism_sources | 附件來源、SHA-256、工作表、匯入時間與啟用版本 |
| tourism_places | 景點名稱、行政區、介紹、原始三欄、來源列號與待審狀態 |
| tourism_explanations | Gemini 結果、模型、prompt版本、生成時間與景點關聯 |

另交付本機可下載的 `data/taoyuan-tourism.sqlite3`，內含附件來源及311筆景點，可用 DB Browser for SQLite 等工具開啟。此檔案是原始景點資料的可攜快照，不包含使用者、學習紀錄、金鑰或本機生成的 Gemini 結果，且不提交 Git；部署使用 JSON 種子重新匯入。

可查詢：

```sql
SELECT district, COUNT(*) FROM tourism_places GROUP BY district ORDER BY district;
SELECT name, description, source_row FROM tourism_places WHERE district = '大溪區';
```

## Gemini

後端使用 Google Gemini `generateContent`。環境變數：

```dotenv
GEMINI_API_KEY=填入Render私密環境變數
GEMINI_MODEL=gemini-2.5-flash
```

本次已確認該模型在測試專案可用並成功生成，後續可依帳號授權與模型生命週期變更 GEMINI_MODEL。只傳單筆景點名稱、行政區及附件介紹，不送錄音、會員資料、學習紀錄或其他金鑰；按鈕旁揭露資料傳送用途。

不啟用 Google Search 或其他工具、不連接 HakkaGPT。產出為繁體華語，包含簡介、特色、逐字原文依據、華語練習提問與待查證事項。使用結構化輸出與後端驗證；每個特色的 evidence 必須是附件介紹的連續原文，格式或引用檢查失敗不保存。

原文引用能協助核對，但不能保證模型描述或附件本身完全正確，因此畫面持續標示「Gemini 整理・未經人工審校」。沒有聲稱已核實營業時間、票價、交通、歷史或今日活動。

同一景點來源版本＋模型＋prompt版本會讀回保存結果，避免每次點擊重複生成；每個 IP 每小時最多20次介紹請求。單一程序序列化生成；正式多實例上線前須改用共用配額與跨程序工作鎖。未設定金鑰時回503，原文、搜尋與官方 API 分頁仍可使用。

## API

| 方法 | 路徑 | 用途 |
|---|---|---|
| GET | `/api/places?q=老街&district=大溪區&page=1&page_size=18` | 全庫搜尋、篩選與分頁 |
| GET | `/api/places/{id}` | 單筆景點與完整來源 |
| POST | `/api/places/{id}/explanation` | 產生或讀回 Gemini 介紹 |

API 範例景點 ID：`xlsx-4529e47dbed2d866-49`，對應附件第49列大溪老街。

## 驗證

- 完整自動測試：18 passed，JavaScript語法檢查通過。
- 資料快照：311筆、SQLite integrity_check=ok；行政區合計311。
- 搜尋附件末列「觀新藻礁」可找到第312列，證明搜尋範圍涵蓋全資料。
- 所有分頁合計311個唯一 ID；大溪區篩選56筆。
- 重複啟動／匯入不增加資料，學習進度仍可讀回。
- 真實 Gemini：大溪老街一次約2.92秒、兩項特色、三個練習問題；各項原文引用皆存在，再次開啟命中保存結果。單次延遲不代表SLO。
- 瀏覽器：手機版景點列表、行政區、搜尋、原文／Gemini視窗、將AI文字帶入客語練習均通過。

## 部署前

合併後需要 Render 重新部署，線上才會顯示新頁面；本機測試成功不代表正式站已更新。先處理目前正式站的持久 PostgreSQL、固定 SESSION_SECRET 與 APP_ENV，再部署，以免現有學習紀錄在服務重建時丟失。新增 GEMINI_API_KEY 與 GEMINI_MODEL 也要設定在實際 Web Service，GitHub 程式碼不含金鑰。

種子能在重新部署時恢復附件內容；新增的審校、AI快取與學習紀錄仍需持久資料庫。種子檔不是備份制度。

重新處理新版附件時，安裝 `requirements-import.txt`，將輸出放到新的審查資料夾：

```powershell
python scripts/import_tourism_workbook.py '新版附件.xlsx' --seed review-v2/tourism_seed.json --database review-v2/tourism.sqlite3
```

程式會拒絕覆寫既有輸出、空白必填欄位、不明行政區、重複名稱與未審查公式；確認新版內容後再替換種子檔。歷史來源資料保留，不直接刪除。

Google API 依據：[Generating content](https://ai.google.dev/api/generate-content)、[Structured outputs](https://ai.google.dev/gemini-api/docs/structured-output)。
