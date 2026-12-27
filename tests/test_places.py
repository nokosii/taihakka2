import json
import asyncio
from pathlib import Path
from sqlalchemy import select, func
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import main, gemini_places
from app.db import Base, engine, Session, Completion
from app.places import TourismPlace, TourismSource, ensure_seed, get_place

@pytest.fixture(autouse=True)
def isolated_database():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    main.limits.clear()
    main.explanation_limits.clear()
    yield

@pytest.fixture
def client():
    with TestClient(main.app) as c:
        yield c

def test_catalog_import_total_districts_and_source(client):
    data = client.get('/api/places').json()
    assert data['total'] == 311 and len(data['districts']) == 13
    assert sum(d['count'] for d in data['districts']) == 311
    assert data['source']['filename'] == '桃園觀光景點(全).xlsx'
    assert data['items'][0]['source']['row'] >= 2
    assert all(p['reviewStatus'] == 'unverified' and p['address'] is None for p in data['items'])

def test_all_pages_have_unique_records_and_district_filter(client):
    seen = set()
    for page in [1, 2, 3, 4]:
        data = client.get('/api/places', params={'page': page, 'page_size': 100}).json()
        seen.update(p['id'] for p in data['items'])
    assert len(seen) == 311
    data = client.get('/api/places', params={'district':'大溪區'}).json()
    assert data['total'] == 56 and all(p['district'] == '大溪區' for p in data['items'])

def test_search_matches_full_catalog_and_reads_original_row(client):
    data = client.get('/api/places', params={'q':'觀新藻礁'}).json()
    assert data['total'] == 1
    place = data['items'][0]
    assert place['source']['row'] == 312 and place['district'] == '觀音區'
    detail = client.get('/api/places/' + place['id']).json()
    assert detail == place
    assert client.get('/api/places',params={'q':'%'}).json()['total'] == 0
    assert client.get('/api/places',params={'page':0}).status_code == 422

def test_seed_is_idempotent_and_preserves_learning_progress(client):
    client.get('/api/bootstrap')
    client.post('/api/stations/1/complete')
    ensure_seed()
    ensure_seed()
    with Session() as db:
        assert db.scalar(select(func.count()).select_from(TourismPlace)) == 311
        assert db.scalar(select(func.count()).select_from(TourismSource)) == 1
        assert db.scalar(select(func.count()).select_from(Completion)) == 1
    assert client.get('/api/bootstrap').json()['points'] == 100

def test_missing_gemini_key_keeps_raw_record_available(client, monkeypatch):
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    pid = client.get('/api/places').json()['items'][0]['id']
    response = client.post('/api/places/'+pid+'/explanation')
    assert response.status_code == 503 and 'GEMINI_API_KEY' in response.json()['detail']
    assert client.get('/api/places/'+pid).status_code == 200
    assert client.get('/api/bootstrap').json()['services']['hakkagpt'] is False

def test_explanation_cache_preserves_original_and_cites_source(client, monkeypatch):
    place = client.get('/api/places').json()['items'][0]
    calls = []
    async def fake(p, model):
        calls.append(p['id'])
        return {'intro':'依附件整理的特色介紹。','features':[{'title':'附件特色','description':'說明原始特色。','evidence':p['description'][:8]}],
            'practiceQuestions':['你想了解這個景點的哪一個特色？'],'verificationNotes':['開放時間請向官方確認。']}
    monkeypatch.setattr(gemini_places,'generate',fake)
    first = client.post('/api/places/'+place['id']+'/explanation').json()
    second = client.post('/api/places/'+place['id']+'/explanation').json()
    assert first['cached'] is False and second['cached'] is True and len(calls) == 1
    assert first['source']['row'] == place['source']['row'] and first['reviewStatus'] == 'ai_unreviewed'
    assert client.get('/api/places/'+place['id']).json()['description'] == place['description']

def test_gemini_contract_uses_fixed_google_host_and_checks_evidence(client, monkeypatch):
    place = client.get('/api/places').json()['items'][0]
    captured = {}
    content = {'intro':'附件特色。','features':[{'title':'特色','description':'從原文整理。','evidence':'不在原始資料的引用'}],
        'practiceQuestions':['想看什麼？'],'verificationNotes':['需查證。']}
    class Response:
        status_code=200
        def json(self):return {'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':json.dumps(content,ensure_ascii=False)}]}}]}
    class Client:
        def __init__(self,**kwargs):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def post(self,url,**kwargs):captured.update(url=url,**kwargs);return Response()
    monkeypatch.setenv('GEMINI_API_KEY','test-gemini-only')
    monkeypatch.setattr(gemini_places.httpx,'AsyncClient',Client)
    with pytest.raises(HTTPException) as error:
        asyncio.run(gemini_places.generate(place,'gemini-2.5-flash'))
    assert error.value.status_code == 502
    assert captured['url'] == 'https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent'
    assert captured['headers'] == {'x-goog-api-key':'test-gemini-only'}
    assert 'tools' not in captured['json']
    assert place['description'] in captured['json']['contents'][0]['parts'][0]['text']
