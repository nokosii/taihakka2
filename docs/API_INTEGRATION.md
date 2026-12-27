# API 整合設計

## 本次狀態

| 服務 | 實作狀態 | 真實連線 |
|---|---|---|
| GoHakka 新版翻譯 | urlencoded form adapter、兩腔、raw JSON、短句多候選 | 兩腔各一次 HTTP 200、各取得 3 個候選 |
| GoHakka ASR | WAV 錄音、檔案限制、轉錄 mapping | 四縣一次 HTTP 200 |
| GoHakka TTS | 審校確認、數字檢核、audioBase64 解碼與容器檢查 | 四縣／海陸各一次 HTTP 200 |
| GoHakka 參考聲音 | refAudio／refText、WAV 三至十秒與一 MB 限制 | 已做契約與驗證測試，未用真人參考錄音實測 |
| HakkaGPT | 使用者指示暫停，完全停用 | 不連線、不作替代模型呼叫 |
| 桃園觀光 | 四類來源、正規化、來源／時間、15 分鐘快取 | 已成功取得 JSON |

## GoHakka 新版翻譯（本次主要路徑）

沿用使用者指定對話及其專案 `docs/infra-translation.md` 的設定：`GOHAKKA_TRANSLATE_URL=https://gi.ouob.net`，POST `/v1/translate`，`Authorization: Bearer <GOHAKKA_TRANSLATE_TOKEN>`；用 URL-encoded form 傳送 `text`、`source=mandarin`、`dialect_id=sixian/hailu`、`top_k`。

單行且不超過一百八十字時要求 `top_k=3`，其餘 `top_k=1`。回傳需為 `object=translation`、方向與腔調相符，並含主要 `text` 與實際 `candidates[].text/probability`。少於三個不補造，候選機率不是正確率。新版服務沒有拼音，不把其他譯文的讀音套上。

新版翻譯 JWT 與 Pro 語音金鑰分開；TTS 使用 `GOHAKKA_TTS_TOKEN`、ASR 使用 `GOHAKKA_ASR_TOKEN`。金鑰僅在私密 `.env` 或 Render secrets，沒有寫入本文件。HakkaGPT 保持停用。

## GoHakka Pro：已確認的外部介面

來源：[GoHakka Pro API 文件](https://api.gohakka.org/v3/pro/docs)，本機快照 `gohakka-openapi.json`。Pro adapter 使用 `Authorization: Bearer ...` 及 `multipart/form-data`，文字翻譯也一樣。此節 Pro 翻譯僅作保留 adapter，需另設 `GOHAKKA_TOKEN`；新版翻譯的 JWT 不傳給這個服務。

| 方法／路徑 | 參數 | 回應 |
|---|---|---|
| POST `/v3/pro/text/translations` | `text`、`dialectCode`、`targetCode`；選用 `engine` | `success`、`data.zhTW`、`data.hak[]`、`data.pinyin[]`、`error` |
| POST `/v3/pro/audio/transcriptions` | `dialectCode`、`audioFile` | `data.text` |
| POST `/v3/pro/audio/speech` | `text`、`dialectCode`、`sourceCode=hak`；選用 `refId` | `data.audioBase64` |
| 同一 speech 路徑，自訂聲音 | 前述參數及成對的 `refAudio`、`refText` | `data.audioBase64` |

目前介面聚焦 `sixian` 與 `hailu`；不因公開 schema 列出其他腔就視為已通過本系統教學驗證。本版未使用未確認的 natural／precise 參數；亦未把 `engine=model/dict` 擅自解釋為自然／精準模式。

前端不直接取得 token。後端固定呼叫設定主機，禁止讓前端任意指定上游 URL。Pro timeout 為連線八秒、整體四十五秒；新版翻譯為連線十秒、整體一百二十秒；這是故障處理上限，**不是六秒效能承諾**。本版不自動重試付費 POST，以免重複扣款。

機器翻譯預設 `reviewed=false`，原文與原始回傳在瀏覽器中保留供下載。TTS 必須勾選文字確認，且先拒絕未轉換的阿拉伯數字。這是人工作業入口，不代表系統已完成專家審校。正式版須將審校人、兩腔文本、音檔、版本與授權保存於教材記錄。

API 文件中的 3–10 秒限制是「參考音訊」規格，沒有承諾十秒建模完成、長期儲存 speaker、聲紋 ID 或音節級診斷。後續若需這些能力，需由實驗室提供不同的服務合約並另行驗證。

## 桃園觀光

來源：[一覽表](https://travel.tycg.gov.tw/open-api)／[Swagger V1](https://travel.tycg.gov.tw/open-api/swagger/docs/V1)。快照 `tourism-openapi.json`。

| 本站介面 | 官方來源 |
|---|---|
| GET `/api/tourism/attractions` | `/open-api/zh-tw/Travel/Attraction` |
| GET `/api/tourism/activities` | `/open-api/zh-tw/Event/Activity` |
| GET `/api/tourism/food` | `/open-api/zh-tw/Shop/Consume` |
| GET `/api/tourism/calendar` | `/open-api/zh-tw/Event/Calendar?year=當年&page=1` |

正式回應結構為 `Infos.Declaration` 與 `Infos.Info[]`。`Declaration.Updated` 是官方更新時間；本站另外記錄 `fetchedAt`。對外保留 `TYWebsite`／`Website`、`District`、`Address`、`Open-Time`、`Start`／`End` 等欄位。

本次觀察到部分官方美食記錄沒有名稱，直接略過，不從圖片或描述臆造。部分查詢組合會被上游 WAF 回傳 HTTP 200 的拒絕 HTML，本站以 JSON 格式檢核辨認，不把 HTML 當正常資料。目前採預設第一頁與本頁搜尋，畫面有標示；**尚未抓取所有分頁**，搜尋結果不代表官方完整資料庫。

快取命中十五分鐘內不重抓。失敗時如有舊快取回傳 `stale=true`，沒有則 503。僅擷取文字資訊，不下載或嵌入未確認授權的旅遊照片及語音素材。

活動頁不把舊活動稱為「今天推薦」，日期以原資料顯示；尚未完成跨年度活動整併、日期篩選及個人推薦。後續應加入排程同步、所有分頁、日期正規化、官方授權與版本持久化，再供季節車票及問答出題使用。

## 本站 API

可執行的自動文件位於本機／部署站 `/docs`。

| 功能 | 路徑 |
|---|---|
| 初始資料、服務狀態、個人進度 | GET `/api/bootstrap` |
| 兩腔翻譯 | POST `/api/translate` |
| 標準語音 | POST `/api/speech` |
| 語音轉錄 | POST `/api/transcribe` |
| 自訂聲音試聽 | POST `/api/voice-preview` |
| 單站完成、不重複發點 | POST `/api/stations/{id}/complete` |
| 取得可見教材 | GET `/api/materials` |
| 教師登入／登出 | POST `/api/teacher/login`、`/logout` |
| 教材新增、修改、狀態變更 | POST `/api/materials`、PUT `/api/materials/{id}`、POST `/api/materials/{id}/status` |

## 後續服務邊界

HakkaGPT 恢復串接時，先取得現行 API 文件、測試環境、來源引用格式、會話／角色授權與限額，再新增獨立 adapter。不可猜測 `/chat/completions`、model 名稱或 token 用途。

發音診斷需獨立 assessment provider：提交音訊、審定文字、腔調，回傳時間對齊、聲母／韻母／聲調、可信度、可理解的提示與模型版本。未提供這些資料前，UI 僅顯示辨識結果，不產生百分比分數。

永久自訂聲音需授權紀錄、非同步 job、品質檢查、speaker ID、狀態查詢、撤銷與刪除等完整服務。這些不是目前 GoHakka `refAudio` 試聽 API 的既有能力。
