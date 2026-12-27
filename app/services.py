import os
import re
import time
import asyncio
import html
import math
from datetime import datetime, timezone
import httpx
from fastapi import HTTPException

GOHAKKA_BASE = os.getenv("GOHAKKA_BASE_URL", "https://api.gohakka.org").rstrip("/")
if not GOHAKKA_BASE.startswith("https://"):
    raise RuntimeError("GOHAKKA_BASE_URL must use HTTPS")

async def gohakka(path, data, files=None):
    if path.endswith("/audio/speech"):
        token = os.getenv("GOHAKKA_TTS_TOKEN") or os.getenv("GOHAKKA_TOKEN", "")
    elif path.endswith("/audio/transcriptions"):
        token = os.getenv("GOHAKKA_ASR_TOKEN") or os.getenv("GOHAKKA_TOKEN", "")
    else:
        token = os.getenv("GOHAKKA_TOKEN", "")
    if not token:
        raise HTTPException(503, "尚未設定 GoHakka API 金鑰；可先體驗車票與教材流程。")
    # GoHakka's documented API uses multipart/form-data, including text-only requests.
    parts = {key: (None, str(value)) for key, value in data.items() if value is not None}
    parts.update(files or {})
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(45, connect=8), follow_redirects=False) as client:
            r = await client.post(GOHAKKA_BASE + path, headers={"Authorization": f"Bearer {token}"}, files=parts)
        if r.status_code == 429:
            raise HTTPException(429, "語音服務忙碌，請稍後再試。")
        if r.status_code >= 400:
            raise HTTPException(502, "GoHakka 服務暫時無法完成請求，請稍後再試。")
        raw = r.json()
        if not raw.get("success") or not isinstance(raw.get("data"), dict):
            raise HTTPException(502, "GoHakka 未回傳有效結果。")
        return raw
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "GoHakka 連線逾時或回傳格式異常。") from None

async def translate_text(text, dialect, target="hak"):
    token = os.getenv("GOHAKKA_TRANSLATE_TOKEN", "")
    if token and target in {"hak", "zh-TW"}:
        base = os.getenv("GOHAKKA_TRANSLATE_URL", "https://gi.ouob.net").rstrip("/")
        if not base.startswith("https://"):
            raise HTTPException(503, "翻譯服務需設定 HTTPS 網址。")
        direction = "mandarin" if target == "hak" else "hakka"
        top_k = 3 if len(text) <= 180 and "\n" not in text and "\r" not in text else 1
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10), follow_redirects=False) as client:
                response = await client.post(base + "/v1/translate", headers={"Authorization": f"Bearer {token}"},
                    data={"text": text, "source": direction, "dialect_id": dialect, "top_k": str(top_k)})
            if response.status_code == 429:
                raise HTTPException(429, "翻譯服務忙碌，請稍後再試。")
            if response.status_code >= 400:
                raise HTTPException(502, "新版 GoHakka 翻譯服務暫時無法完成請求。")
            raw = response.json()
            rows = raw.get("candidates")
            if raw.get("object") != "translation" or raw.get("source") != direction or raw.get("target") != ("hakka" if target == "hak" else "mandarin"):
                raise ValueError("metadata mismatch")
            if target == "hak" and raw.get("dialect_id") != dialect:
                raise ValueError("dialect mismatch")
            if not isinstance(rows, list) or not 1 <= len(rows) <= top_k:
                raise ValueError("invalid candidate count")
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get("text"), str) or not row["text"].strip():
                    raise ValueError("empty candidate")
                probability = row.get("probability")
                if type(probability) not in {int, float} or not math.isfinite(probability) or not 0 <= probability <= 1:
                    raise ValueError("invalid probability")
            if raw.get("text") != rows[0]["text"]:
                raise ValueError("first candidate mismatch")
            return {"source": text, "dialect": dialect, "hakka": [rows[0]["text"]] if target == "hak" else [],
                "mandarin": text if target == "hak" else rows[0]["text"], "pinyin": [], "reviewed": False,
                "provider": "gohakka_infra", "candidates": rows, "raw": raw,
                "notice": "機器翻譯未經覆核；候選相對機率不是正確率。新版服務未附拼音。"}
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            raise HTTPException(502, "新版 GoHakka 翻譯連線或回傳格式異常。") from None
    raw = await gohakka("/v3/pro/text/translations", {"text": text, "dialectCode": dialect, "targetCode": target})
    data = raw["data"]
    return {"source": text, "dialect": dialect, "hakka": data.get("hak", []), "pinyin": data.get("pinyin", []),
        "mandarin": data.get("zhTW", ""), "reviewed": False, "provider": "gohakka_pro", "candidates": [], "raw": raw}

cache = {}
tourism_lock = asyncio.Lock()

def plain(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))).strip()

def normalize_tourism_row(row, index):
    name = plain(row.get("Name") or row.get("name") or row.get("Title"))
    if not name:
        return None  # Some official food rows have a missing name; don't invent one.
    url = row.get("TYWebsite") or row.get("Website") or row.get("WebsiteUrl") or "https://travel.tycg.gov.tw/"
    if url.startswith("travel.tycg.gov.tw/"):
        url = "https://" + url
    return {"id": str(row.get("Id", row.get("id", index))), "name": name,
        "description": plain(row.get("Description") or row.get("Toldescribe") or row.get("description"))[:1200],
        "address": plain(row.get("District", "")) + plain(row.get("Add") or row.get("Address") or row.get("address")),
        "openTime": plain(row.get("Open-Time") or row.get("Opentime") or row.get("OpenTime")),
        "start": plain(row.get("Start") or row.get("StartTime")), "end": plain(row.get("End") or row.get("EndTime")),
        "url": url}

async def tourism(kind):
    from .tourism_config import ENDPOINTS
    if kind not in ENDPOINTS:
        raise HTTPException(400, "不支援的觀光資料類型。")
    async with tourism_lock:
        old = cache.get(kind)
        if old and time.monotonic() - old[0] < 900:
            return old[1]
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=8)) as client:
                r = await client.get(ENDPOINTS[kind], headers={"Accept": "application/json"})
                r.raise_for_status()
                raw = r.json()
            rows = raw if isinstance(raw, list) else raw.get("Infos", raw.get("data", []))
            if isinstance(rows, dict):
                rows = rows.get("Info", [])
            if not isinstance(rows, list):
                raise ValueError("unknown tourism schema")
            items = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                item = normalize_tourism_row(row, len(items))
                if item:
                    items.append(item)
            declaration = raw.get("Infos", {}).get("Declaration", {}) if isinstance(raw, dict) else {}
            result = {"items": items, "source": "桃園市政府觀光旅遊局 Open API", "sourceUrl": ENDPOINTS[kind],
                "fetchedAt": datetime.now(timezone.utc).isoformat(), "sourceUpdatedAt": declaration.get("Updated", ""), "stale": False}
            cache[kind] = (time.monotonic(), result)
            return result
        except (httpx.HTTPError, ValueError, TypeError):
            if old:
                return {**old[1], "stale": True}
            raise HTTPException(503, "官方觀光資料暫時無法同步，請稍後再試或前往桃園觀光導覽網。") from None
