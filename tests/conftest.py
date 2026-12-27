"""Isolate every test invocation, including a single test module, from real data."""
import os
import tempfile
from pathlib import Path

test_db = Path(tempfile.gettempdir()) / f"taihakka-tests-{os.getpid()}.db"
os.environ['DATABASE_URL'] = f"sqlite:///{test_db.as_posix()}"
os.environ['APP_ENV'] = 'test'
os.environ['TEACHER_PASSWORD'] = 'test-teacher-only'
os.environ['SESSION_SECRET'] = 'isolated-test-session-secret-over-32-chars'
for key in ['GOHAKKA_TOKEN','GOHAKKA_TRANSLATE_TOKEN','GOHAKKA_TTS_TOKEN','GOHAKKA_ASR_TOKEN','GEMINI_API_KEY']:
    os.environ.pop(key, None)
