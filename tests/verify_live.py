"""Opt-in paid provider verification. Run manually against a configured local server."""
import asyncio
import json
import time
from pathlib import Path
from datetime import datetime, timezone
import httpx

OUT = Path("test-results")
OUT.mkdir(exist_ok=True)

async def main():
    report = {"checkedAt": datetime.now(timezone.utc).isoformat(), "hakkagpt": "disabled", "cases": []}
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8765", timeout=150) as client:
        async def translate(dialect):
            start = time.monotonic()
            r = await client.post("/api/translate", json={"text": "請給我一杯熱茶。", "dialect": dialect})
            row = {"case": "translate-" + dialect, "status": r.status_code, "seconds": round(time.monotonic()-start, 2)}
            if r.status_code == 200:
                data = r.json()
                row.update(provider=data.get("provider"), candidates=len(data.get("candidates", [])), textPresent=bool(data.get("hakka")))
                (OUT / f"{dialect}_gohakka_raw_translations.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                row["detail"] = r.json().get("detail")
            return row
        report["cases"].extend(await asyncio.gather(*(translate(d) for d in ["sixian", "hailu"])))
        # This short Hakka sentence was checked against the shared wording rules.
        # It is not an unchecked translation response, contains no Arabic numerals,
        # and uses the established provider voice, not a reference person's recording.
        for dialect in ["sixian", "hailu"]:
            start = time.monotonic()
            r = await client.post("/api/speech", json={"text": "𠊎聽阿婆講話。", "dialect": dialect, "reviewed": True, "voice": "huffy"})
            row = {"case": "tts-" + dialect, "status": r.status_code, "seconds": round(time.monotonic()-start, 2), "refId": "ov-default-selaie-kiwi"}
            if r.status_code == 200:
                row.update(bytes=len(r.content), contentType=r.headers.get("content-type"))
                if dialect == "sixian":
                    asr_start = time.monotonic()
                    ext = "wav" if r.content[:4] == b"RIFF" else "mp3"
                    asr = await client.post("/api/transcribe", data={"dialect": dialect}, files={"audio": ("provider-test."+ext, r.content, r.headers["content-type"])})
                    asr_row = {"case": "asr-sixian", "status": asr.status_code, "seconds": round(time.monotonic()-asr_start, 2)}
                    if asr.status_code == 200:
                        asr_row["textPresent"] = bool(asr.json().get("text"))
                    else:
                        asr_row["detail"] = asr.json().get("detail")
                    report["cases"].append(asr_row)
            else:
                row["detail"] = r.json().get("detail")
            report["cases"].append(row)
    (OUT / "live-verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
