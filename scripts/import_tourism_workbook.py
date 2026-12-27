"""Read the supplied XLSX without changing it; produce a versioned seed and SQLite catalog."""
import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import openpyxl

HEADERS = ["所在鄉鎮市區", "景點名稱", "景點說明"]
DISTRICTS = {name: name + "區" for name in ["八德", "大園", "大溪", "中壢", "平鎮", "桃園", "復興", "新屋", "楊梅", "龍潭", "龜山", "蘆竹", "觀音"]}

def extract(path):
    path = Path(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    if len(workbook.sheetnames) != 1:
        raise ValueError("Please explicitly review additional worksheets before importing")
    sheet = workbook.active
    header = [c.value for c in next(sheet.iter_rows())]
    if header != HEADERS:
        raise ValueError("Source columns do not match the reviewed workbook")
    rows = []
    seen = set()
    blanks = 0
    for row_number, cells in enumerate(sheet.iter_rows(min_row=2), start=2):
        raw = [c.value for c in cells]
        if all(v is None or str(v).strip() == "" for v in raw):
            blanks += 1
            continue
        if any(c.data_type == "f" for c in cells):
            raise ValueError(f"Formula requires explicit review at row {row_number}")
        if len(raw) != 3 or any(not isinstance(v, str) or not v.strip() for v in raw):
            raise ValueError(f"Missing or non-text source value at row {row_number}")
        district, name, description = [v.strip() for v in raw]
        normalized = DISTRICTS.get(district, district)
        if normalized not in DISTRICTS.values():
            raise ValueError(f"Unknown district at row {row_number}")
        if (normalized, name) in seen:
            raise ValueError(f"Duplicate district/name requires review at row {row_number}")
        seen.add((normalized, name))
        rows.append({"id": f"xlsx-{digest[:16]}-{row_number}", "source_row": row_number,
            "district": normalized, "raw_district": raw[0], "name": name, "description": description,
            "raw_values": raw, "review_status": "unverified"})
    workbook.close()
    encoded = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return {"schema_version": 1, "source": {"id": digest, "filename": path.name, "sheet_name": sheet.title,
        "file_modified_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
        "imported_at": datetime.now(timezone.utc).isoformat(), "headers": HEADERS,
        "record_count": len(rows), "records_sha256": hashlib.sha256(encoded).hexdigest()},
        "district_counts": dict(sorted(Counter(row["district"] for row in rows).items())),
        "quality": {"blank_rows_skipped": blanks, "missing_required": 0, "duplicate_district_names": 0,
            "note": "附件原始內容；未獨立查證，不含地址、座標與開放時間。"}, "records": rows}

def export_sqlite(seed, path):
    path = Path(path)
    if path.exists():
        raise FileExistsError("Refusing to overwrite an existing database; choose a new output path")
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("""
        CREATE TABLE tourism_sources (
            id VARCHAR(64) PRIMARY KEY, filename VARCHAR(200) NOT NULL, sheet_name VARCHAR(100) NOT NULL,
            file_modified_at VARCHAR(50) NOT NULL, imported_at VARCHAR(50) NOT NULL,
            headers_json TEXT NOT NULL, expected_count INTEGER NOT NULL, records_sha256 VARCHAR(64) NOT NULL,
            active BOOLEAN NOT NULL
        );
        CREATE TABLE tourism_places (
            id VARCHAR(100) PRIMARY KEY, source_id VARCHAR(64) NOT NULL REFERENCES tourism_sources(id),
            source_row INTEGER NOT NULL, district VARCHAR(20) NOT NULL, raw_district VARCHAR(50) NOT NULL,
            name VARCHAR(200) NOT NULL, description TEXT NOT NULL, raw_json TEXT NOT NULL,
            review_status VARCHAR(20) NOT NULL, UNIQUE(source_id,source_row)
        );
        CREATE INDEX ix_tourism_places_district ON tourism_places(district);
        CREATE INDEX ix_tourism_places_name ON tourism_places(name);
        """)
        s = seed["source"]
        db.execute("INSERT INTO tourism_sources VALUES (?,?,?,?,?,?,?,?,?)", (s["id"], s["filename"], s["sheet_name"],
            s["file_modified_at"], s["imported_at"], json.dumps(s["headers"], ensure_ascii=False), s["record_count"], s["records_sha256"], True))
        db.executemany("INSERT INTO tourism_places VALUES (?,?,?,?,?,?,?,?,?)", [
            (r["id"], s["id"], r["source_row"], r["district"], r["raw_district"], r["name"], r["description"],
                json.dumps(r["raw_values"], ensure_ascii=False), r["review_status"]) for r in seed["records"]])
        assert db.execute("SELECT COUNT(*) FROM tourism_places").fetchone()[0] == s["record_count"]
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    seed = extract(args.workbook)
    args.seed.parent.mkdir(parents=True, exist_ok=True)
    if args.seed.exists():
        raise FileExistsError("Refusing to overwrite an existing seed without an explicit version review")
    export_sqlite(seed, args.database)
    args.seed.write_text(json.dumps(seed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"records": seed["source"]["record_count"], "districts": seed["district_counts"],
        "source_sha256": seed["source"]["id"], "database": str(args.database)}, ensure_ascii=False))

if __name__ == "__main__":
    main()
