import os
import tempfile
import io
import wave
import base64
from pathlib import Path

# Test data is isolated from the development and production databases.
test_db = Path(tempfile.gettempdir()) / f"taihakka-tests-{os.getpid()}.db"
os.environ["DATABASE_URL"] = f"sqlite:///{test_db.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["TEACHER_PASSWORD"] = "test-teacher-only"
os.environ["SESSION_SECRET"] = "isolated-test-session-secret-over-32-chars"
os.environ.pop("GOHAKKA_TOKEN", None)
for env_key in ["GOHAKKA_TRANSLATE_TOKEN", "GOHAKKA_TTS_TOKEN", "GOHAKKA_ASR_TOKEN", "GEMINI_API_KEY"]:
    os.environ.pop(env_key, None)

import pytest
from fastapi.testclient import TestClient
import app.main as main
from app.db import Base, engine
from app import services

@pytest.fixture(autouse=True)
def clean_state():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    main.limits.clear()
    main.explanation_limits.clear()
    services.cache.clear()
    yield

@pytest.fixture
def client():
    with TestClient(main.app) as c:
        yield c

def wav(seconds=4):
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * (16000 * seconds))
    return f.getvalue()

def test_home_bootstrap_and_disabled_hakkagpt(client):
    assert client.get("/").status_code == 200
    r = client.get("/api/bootstrap")
    assert len(r.json()["stations"]) == 9
    assert r.json()["services"] == {"gohakka": False, "hakkagpt": False, "tourism": True, "gemini": False}
    assert "httponly" in r.headers["set-cookie"].lower()
    assert client.get("/healthz").json() == {"status": "ok"}

def test_progress_is_sequential_idempotent_and_private(client):
    client.get("/api/bootstrap")
    assert client.post("/api/stations/2/complete").status_code == 409
    for _ in range(2):
        assert client.post("/api/stations/1/complete").json()["points"] == 100
    assert client.get("/api/bootstrap").json()["completed"] == [1]
    with TestClient(main.app) as other:
        assert other.get("/api/bootstrap").json()["completed"] == []
    assert client.post("/api/stations/99/complete").status_code == 404

def test_missing_gohakka_key_is_explicit(client):
    r = client.post("/api/translate", json={"text": "你好", "dialect": "sixian"})
    assert r.status_code == 503
    assert "金鑰" in r.json()["detail"]

def test_translation_keeps_raw_and_dialect(client, monkeypatch):
    calls = []
    async def fake(path, data, files=None):
        calls.append((path, data))
        return {"success": True, "data": {"hak": ["test-hakka"], "pinyin": ["test-pinyin"], "zhTW": "你好"}, "error": None}
    monkeypatch.setattr(services, "gohakka", fake)
    r = client.post("/api/translate", json={"text": "你好", "dialect": "hailu"}).json()
    assert calls[0][1]["dialectCode"] == "hailu"
    assert r["reviewed"] is False and r["raw"]["data"]["hak"] == r["hakka"]
    assert client.post("/api/translate", json={"text": "你好", "dialect": "invalid"}).status_code == 422

def test_speech_review_gate_and_binary_audio(client, monkeypatch):
    async def fake(*args, **kwargs):
        return {"data": {"audioBase64": base64.b64encode(wav()).decode()}}
    monkeypatch.setattr(main, "gohakka", fake)
    assert client.post("/api/speech", json={"text": "test"}).status_code == 400
    assert client.post("/api/speech", json={"text": "2027年", "reviewed": True}).status_code == 400
    r = client.post("/api/speech", json={"text": "已確認文字", "reviewed": True})
    assert r.status_code == 200 and r.content[:4] == b"RIFF"
    assert r.headers["content-type"] == "audio/wav"

def test_voice_requires_consent_duration_and_transcript(client, monkeypatch):
    calls = []
    async def fake(path, data, files=None):
        calls.append((data, files))
        return {"data": {"audioBase64": base64.b64encode(wav()).decode()}}
    monkeypatch.setattr(main, "gohakka", fake)
    data = {"text": "已確認文字", "refText": "錄音逐字稿", "reviewed": "true", "consent": "false"}
    assert client.post("/api/voice-preview", data=data, files={"audio": ("ref.wav", wav(), "audio/wav")}).status_code == 400
    data["consent"] = "true"
    assert client.post("/api/voice-preview", data=data, files={"audio": ("ref.wav", wav(2), "audio/wav")}).status_code == 400
    assert client.post("/api/voice-preview", data=data, files={"audio": ("ref.wav", wav(), "audio/wav")}).status_code == 200
    assert calls[0][0]["refText"] == "錄音逐字稿" and "refAudio" in calls[0][1]

def test_teacher_review_lifecycle_and_public_visibility(client):
    body = {"title": "老師的文章", "source_text": "來源內容", "hakka_text": "已審客語", "dialect": "hailu"}
    assert client.post("/api/materials", json=body).status_code == 401
    assert client.post("/api/teacher/login", json={"password": "wrong"}).status_code == 401
    assert client.post("/api/teacher/login", json={"password": "test-teacher-only"}).status_code == 200
    mid = client.post("/api/materials", json=body).json()["id"]
    assert client.post(f"/api/materials/{mid}/status", json={"status": "published"}).status_code == 409
    with TestClient(main.app) as student:
        assert student.get("/api/materials").json() == []
        for status in ["review", "published"]:
            assert client.post(f"/api/materials/{mid}/status", json={"status": status}).status_code == 200
        assert student.get("/api/materials").json()[0]["dialect"] == "hailu"
        assert client.put(f"/api/materials/{mid}", json=body).json()["status"] == "draft"
        assert student.get("/api/materials").json() == []

def test_same_origin_write_and_no_key_in_html(client):
    assert client.post("/api/stations/1/complete", headers={"Origin": "https://other.example"}).status_code == 403
    assert "test-teacher-only" not in client.get("/").text
    assert "frame-ancestors 'none'" in client.get("/").headers["content-security-policy"]

def test_upstream_multipart_and_auth(monkeypatch):
    import asyncio
    captured = {}
    class FakeResponse:
        status_code = 200
        def json(self): return {"success": True, "data": {"hak": ["x"]}}
    class FakeClient:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, url, **kwargs):
            captured.update(kwargs)
            captured["url"] = url
            return FakeResponse()
    monkeypatch.setenv("GOHAKKA_TOKEN", "test-provider-token")
    monkeypatch.setattr(services.httpx, "AsyncClient", FakeClient)
    asyncio.run(services.gohakka("/v3/pro/text/translations", {"text": "你好", "dialectCode": "hailu"}))
    assert captured["files"]["text"] == (None, "你好")
    assert captured["headers"]["Authorization"] == "Bearer test-provider-token"
    assert captured["url"].endswith("/v3/pro/text/translations")

def test_new_translation_uses_distinct_token_and_keeps_real_candidates(monkeypatch):
    import asyncio
    captured = {}
    class FakeResponse:
        status_code = 200
        def json(self):
            return {"object": "translation", "source": "mandarin", "target": "hakka", "dialect_id": "hailu",
                "text": "first", "candidates": [{"text": "first", "probability": .7}, {"text": "second", "probability": .3}]}
    class FakeClient:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, url, **kwargs):
            captured.update(kwargs)
            captured["url"] = url
            return FakeResponse()
    monkeypatch.setenv("GOHAKKA_TRANSLATE_TOKEN", "translation-test-only")
    monkeypatch.setenv("GOHAKKA_TTS_TOKEN", "speech-test-only")
    monkeypatch.setattr(services.httpx, "AsyncClient", FakeClient)
    r = asyncio.run(services.translate_text("你好", "hailu"))
    assert r["hakka"] == ["first"] and len(r["candidates"]) == 2  # Never invent a third.
    assert r["pinyin"] == [] and r["reviewed"] is False
    assert captured["headers"]["Authorization"] == "Bearer translation-test-only"
    assert captured["data"] == {"text": "你好", "source": "mandarin", "dialect_id": "hailu", "top_k": "3"}
    assert captured["url"].endswith("/v1/translate")

def test_tourism_official_fields_are_preserved():
    row = {"Id": "414", "Name": "示範景點", "District": "大溪區", "Address": "示範路", "Description": "<p>示範&amp;說明</p>",
        "Open-Time": "週一休息", "TYWebsite": "travel.tycg.gov.tw/zh-tw/travel/attraction/414"}
    data = services.normalize_tourism_row(row, 0)
    assert data["address"] == "大溪區示範路" and data["openTime"] == "週一休息"
    assert data["description"] == "示範&說明"
    assert data["url"] == "https://travel.tycg.gov.tw/zh-tw/travel/attraction/414"
    assert services.normalize_tourism_row({"Name": ""}, 0) is None
