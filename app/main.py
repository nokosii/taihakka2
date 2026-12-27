import os
import io
import wave
import base64
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, HTTPException, UploadFile, File, Form, Depends, Query
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from starlette.middleware.sessions import SessionMiddleware
from .db import Base, engine, Session, Completion, Material
from .catalog import STATIONS, READINGS
from .services import gohakka, tourism, translate_text
from .places import ensure_seed, list_places, get_place
from .gemini_places import explain as explain_place

ROOT = Path(__file__).parent.parent
PRODUCTION = os.getenv("APP_ENV") == "production"
SECRET = os.getenv("SESSION_SECRET") or secrets.token_urlsafe(48)
if PRODUCTION and len(os.getenv("SESSION_SECRET", "")) < 32:
    raise RuntimeError("Set a SESSION_SECRET with at least 32 characters")

@asynccontextmanager
async def lifespan(app):
    Base.metadata.create_all(engine)
    ensure_seed()
    yield

app = FastAPI(title="TAiHakka 第二期", version="0.1.0", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=SECRET, session_cookie="taihakka", same_site="lax", https_only=PRODUCTION, max_age=86400 * 30)
limits = defaultdict(deque)

@app.middleware("http")
async def security(request: Request, call_next):
    if request.method in {"POST", "PUT", "DELETE", "PATCH"}:
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "請從本站送出操作。"}, status_code=403)
        length = request.headers.get("content-length")
        if length and (not length.isdigit() or int(length) > 6_000_000):
            return JSONResponse({"detail": "上傳內容過大。"}, status_code=413)
    if request.url.path.startswith("/api/"):
        ip = request.client.host if request.client else "local"
        now = time.monotonic()
        # Bounded in-memory limiter for the single-instance pilot; use Redis before scaling out.
        if len(limits) > 10000:
            for key in list(limits):
                if not limits[key] or now - limits[key][-1] > 60:
                    del limits[key]
        bucket = limits[ip]
        while bucket and now - bucket[0] > 60:
            bucket.popleft()
        if len(bucket) >= 45:
            return JSONResponse({"detail": "操作較頻繁，請稍後再試。"}, status_code=429, headers={"Retry-After": "60"})
        bucket.append(now)
    r = await call_next(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    r.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob: data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    r.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    if request.url.path.startswith("/api/"):
        r.headers["Cache-Control"] = "no-store"
    if PRODUCTION:
        r.headers["Strict-Transport-Security"] = "max-age=31536000"
    return r

def learner(request: Request):
    if "learner" not in request.session:
        request.session["learner"] = secrets.token_hex(24)
    return request.session["learner"]

def teacher(request: Request):
    if not request.session.get("teacher"):
        raise HTTPException(401, "請先登入教師工作台。")

Dialect = Literal["sixian", "hailu"]

class Translation(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    dialect: Dialect = "sixian"
    target: Literal["hak", "zh-TW", "pinyin"] = "hak"

class Speech(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    dialect: Dialect = "sixian"
    reviewed: bool = False
    voice: Literal["standard", "huffy", "teddy"] = "standard"

class Login(BaseModel):
    password: str = Field(min_length=1, max_length=200)

class MaterialInput(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    dialect: Dialect = "sixian"
    source_text: str = Field(min_length=1, max_length=5000)
    hakka_text: str = Field(default="", max_length=5000)

class StatusInput(BaseModel):
    status: Literal["draft", "review", "published", "archived"]

@app.get("/healthz")
def health():
    with Session() as db:
        db.execute(select(1))
    return {"status": "ok"}

@app.get("/api/bootstrap")
def bootstrap(request: Request):
    uid = learner(request)
    with Session() as db:
        done = list(db.scalars(select(Completion.station).where(Completion.learner == uid)))
    return {"stations": STATIONS, "readings": READINGS, "completed": sorted(done), "points": len(done) * 100,
        "teacher": bool(request.session.get("teacher")),
        "services": {"gohakka": bool(os.getenv("GOHAKKA_TOKEN") or os.getenv("GOHAKKA_TRANSLATE_TOKEN")), "hakkagpt": False, "tourism": True,
            "gemini": bool(os.getenv("GEMINI_API_KEY"))},
        "mode": "pilot", "notice": "先導開發版：客語教材待審校；HakkaGPT 依指示停用。"}

@app.post("/api/translate")
async def translate(body: Translation):
    return await translate_text(body.text, body.dialect, body.target)

def checked_speech(text, reviewed):
    if not reviewed:
        raise HTTPException(400, "請先確認客語文字，再產生示範語音。")
    if any(c.isascii() and c.isdigit() for c in text):
        raise HTTPException(400, "請先將阿拉伯數字改為中文數字，再合成語音。")

def audio_response(raw):
    try:
        data = base64.b64decode(raw["data"]["audioBase64"], validate=True)
    except (ValueError, KeyError, TypeError):
        raise HTTPException(502, "語音服務回傳的音檔格式異常。") from None
    # Return only a known audio container, never arbitrary provider content as executable data.
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        mime = "audio/wav"
    elif data[:3] == b"ID3" or (len(data) > 1 and data[0] == 255 and data[1] & 224 == 224):
        mime = "audio/mpeg"
    elif data[:4] == b"OggS":
        mime = "audio/ogg"
    else:
        raise HTTPException(502, "服務回傳了不支援的音訊格式。")
    return Response(data, media_type=mime, headers={"Cache-Control": "no-store"})

@app.post("/api/speech")
async def speech(body: Speech):
    checked_speech(body.text, body.reviewed)
    voices = {"standard": None, "huffy": "ov-default-selaie-kiwi", "teddy": "ov-default-semoie-kiwi"}
    raw = await gohakka("/v3/pro/audio/speech", {"text": body.text, "dialectCode": body.dialect, "sourceCode": "hak", "refId": voices[body.voice]})
    return audio_response(raw)

@app.post("/api/transcribe")
async def transcribe(dialect: Dialect = Form("sixian"), audio: UploadFile = File(...)):
    data = await audio.read(5_000_001)
    if not data or len(data) > 5_000_000:
        raise HTTPException(413, "請上傳五 MB 以內的音檔。")
    if audio.content_type not in {"audio/wav", "audio/x-wav", "audio/webm", "audio/ogg", "audio/mpeg", "audio/mp4"}:
        raise HTTPException(400, "不支援的錄音格式。")
    raw = await gohakka("/v3/pro/audio/transcriptions", {"dialectCode": dialect}, {"audioFile": ("speech", data, audio.content_type)})
    return {"text": raw["data"].get("text", ""), "raw": raw,
        "diagnosis": None, "notice": "辨識文字不等於音節發音評分；本 API 未提供音節級診斷。"}

@app.post("/api/voice-preview")
async def voice_preview(text: str = Form(..., min_length=1, max_length=300), refText: str = Form(..., min_length=1, max_length=300),
    dialect: Dialect = Form("sixian"), consent: bool = Form(False), reviewed: bool = Form(False), audio: UploadFile = File(...)):
    if not consent:
        raise HTTPException(400, "需確認聲音授權與服務傳送範圍。")
    checked_speech(text, reviewed)
    data = await audio.read(1_000_001)
    if len(data) > 1_000_000:
        raise HTTPException(413, "參考音檔需小於一 MB。")
    try:
        with wave.open(io.BytesIO(data)) as wav:
            duration = wav.getnframes() / wav.getframerate()
            if wav.getnchannels() != 1 or not 3 <= duration <= 10:
                raise ValueError()
    except (wave.Error, EOFError, ValueError):
        raise HTTPException(400, "請提供三至十秒的單聲道 WAV 參考音檔。") from None
    raw = await gohakka("/v3/pro/audio/speech", {"text": text, "refText": refText, "dialectCode": dialect, "sourceCode": "hak"},
        {"refAudio": ("reference.wav", data, "audio/wav")})
    return audio_response(raw)

@app.get("/api/tourism/{kind}")
async def get_tourism(kind: Literal["attractions", "activities", "food", "calendar"]):
    return await tourism(kind)

@app.get("/api/places")
def places(q: str = Query("", max_length=100), district: str = Query("", max_length=20),
    page: int = Query(1, ge=1, le=10000), page_size: int = Query(18, ge=1, le=100)):
    return list_places(q, district, page, page_size)

@app.get("/api/places/{place_id}")
def place_detail(place_id: str):
    return get_place(place_id)

explanation_limits = defaultdict(deque)

@app.post("/api/places/{place_id}/explanation")
async def place_explanation(place_id: str, request: Request):
    place = get_place(place_id)
    ip = request.client.host if request.client else "local"
    now = time.monotonic()
    if len(explanation_limits) > 10000:
        for old_ip in list(explanation_limits):
            if not explanation_limits[old_ip] or now - explanation_limits[old_ip][-1] > 3600:
                del explanation_limits[old_ip]
    bucket = explanation_limits[ip]
    while bucket and now - bucket[0] > 3600:
        bucket.popleft()
    if len(bucket) >= 20:
        raise HTTPException(429, "本小時景點介紹請求已達上限，請稍後再試。")
    bucket.append(now)
    return await explain_place(place)

@app.post("/api/stations/{station}/complete")
def complete(station: int, request: Request):
    uid = learner(request)
    if station < 1 or station > len(STATIONS):
        raise HTTPException(404, "找不到車站。")
    with Session() as db:
        done = set(db.scalars(select(Completion.station).where(Completion.learner == uid)))
        if station > 1 and station - 1 not in done:
            raise HTTPException(409, "請先完成上一站。")
        if station not in done:
            db.add(Completion(learner=uid, station=station))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
        return {"completed": sorted(done | {station}), "points": len(done | {station}) * 100,
            "notice": "先導版蓋章記錄完成體驗，不作為客語能力認證。"}

@app.post("/api/teacher/login")
def login(body: Login, request: Request):
    password = os.getenv("TEACHER_PASSWORD", "")
    if not password:
        raise HTTPException(503, "管理員尚未設定教師登入密碼。")
    if not secrets.compare_digest(password.encode(), body.password.encode()):
        raise HTTPException(401, "登入資料不正確。")
    request.session["teacher"] = True
    return {"ok": True}

@app.post("/api/teacher/logout")
def logout(request: Request):
    request.session.pop("teacher", None)
    return {"ok": True}

def material_dict(m):
    return {"id": m.id, "title": m.title, "dialect": m.dialect, "source_text": m.source_text, "hakka_text": m.hakka_text, "status": m.status}

@app.get("/api/materials")
def materials(request: Request):
    with Session() as db:
        q = select(Material).order_by(Material.id.desc())
        if not request.session.get("teacher"):
            q = q.where(Material.status == "published")
        return [material_dict(m) for m in db.scalars(q)]

@app.post("/api/materials", dependencies=[Depends(teacher)])
def add_material(body: MaterialInput):
    with Session() as db:
        m = Material(**body.model_dump(), status="draft")
        db.add(m)
        db.commit()
        db.refresh(m)
        return material_dict(m)

@app.put("/api/materials/{mid}", dependencies=[Depends(teacher)])
def edit_material(mid: int, body: MaterialInput):
    with Session() as db:
        m = db.get(Material, mid)
        if not m:
            raise HTTPException(404, "找不到教材。")
        for key, value in body.model_dump().items():
            setattr(m, key, value)
        m.status = "draft"  # Any edit invalidates publication approval.
        db.commit()
        return material_dict(m)

@app.post("/api/materials/{mid}/status", dependencies=[Depends(teacher)])
def material_status(mid: int, body: StatusInput):
    with Session() as db:
        m = db.get(Material, mid)
        if not m:
            raise HTTPException(404, "找不到教材。")
        transitions = {"draft": {"review"}, "review": {"draft", "published"}, "published": {"archived"}, "archived": {"draft"}}
        if body.status not in transitions[m.status]:
            raise HTTPException(409, "請依草稿、待審、發布的順序操作。")
        if body.status in {"review", "published"} and not m.hakka_text.strip():
            raise HTTPException(400, "請先填入客語教材文字。")
        m.status = body.status
        db.commit()
        return material_dict(m)

app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

@app.get("/")
def index():
    return FileResponse(ROOT / "static/index.html")
