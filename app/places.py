"""Versioned attachment catalog; independent from live tourism API responses."""
import hashlib
import json
from pathlib import Path
from fastapi import HTTPException
from sqlalchemy import String, Text, Integer, Boolean, ForeignKey, UniqueConstraint, select, func, or_
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base, Session

SEED_PATH = Path(__file__).parent.parent / "data/tourism_seed.json"

class TourismSource(Base):
    __tablename__ = "tourism_sources"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    filename: Mapped[str] = mapped_column(String(200))
    sheet_name: Mapped[str] = mapped_column(String(100))
    file_modified_at: Mapped[str] = mapped_column(String(50))
    imported_at: Mapped[str] = mapped_column(String(50))
    headers_json: Mapped[str] = mapped_column(Text)
    expected_count: Mapped[int] = mapped_column(Integer)
    records_sha256: Mapped[str] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean)

class TourismPlace(Base):
    __tablename__ = "tourism_places"
    __table_args__ = (UniqueConstraint("source_id", "source_row", name="uq_tourism_source_row"),)
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("tourism_sources.id"), index=True)
    source_row: Mapped[int] = mapped_column(Integer)
    district: Mapped[str] = mapped_column(String(20), index=True)
    raw_district: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(200), index=True)
    description: Mapped[str] = mapped_column(Text)
    raw_json: Mapped[str] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(20), default="unverified")

class PlaceExplanation(Base):
    __tablename__ = "tourism_explanations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    place_id: Mapped[str] = mapped_column(ForeignKey("tourism_places.id"), index=True)
    model: Mapped[str] = mapped_column(String(100))
    prompt_version: Mapped[str] = mapped_column(String(30))
    content_json: Mapped[str] = mapped_column(Text)
    generated_at: Mapped[str] = mapped_column(String(50))

def source_dict(source):
    return {"id": source.id, "filename": source.filename, "sheet": source.sheet_name,
        "fileModifiedAt": source.file_modified_at, "importedAt": source.imported_at,
        "recordCount": source.expected_count, "reviewStatus": "unverified"}

def place_dict(place, source):
    return {"id": place.id, "name": place.name, "district": place.district, "description": place.description,
        "reviewStatus": place.review_status, "source": {**source_dict(source), "row": place.source_row},
        "address": None, "openTime": None, "coordinates": None, "officialUrl": None}

def ensure_seed(path=SEED_PATH):
    seed = json.loads(Path(path).read_text(encoding="utf-8"))
    source = seed["source"]
    rows = seed["records"]
    encoded = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if seed.get("schema_version") != 1 or len(rows) != source["record_count"] or hashlib.sha256(encoded).hexdigest() != source["records_sha256"]:
        raise RuntimeError("Tourism seed integrity check failed")
    if len({r["id"] for r in rows}) != len(rows) or any(not r["name"].strip() or not r["description"].strip() for r in rows):
        raise RuntimeError("Invalid tourism source records")
    with Session.begin() as db:
        existing = db.get(TourismSource, source["id"])
        if existing:
            count = db.scalar(select(func.count()).select_from(TourismPlace).where(TourismPlace.source_id == existing.id))
            if count != source["record_count"] or existing.records_sha256 != source["records_sha256"]:
                raise RuntimeError("Imported tourism dataset differs from its verified source")
            return
        # Keep historical rows; switch the active source atomically without touching learning progress.
        for old in db.scalars(select(TourismSource).where(TourismSource.active.is_(True))):
            old.active = False
        db.add(TourismSource(id=source["id"], filename=source["filename"], sheet_name=source["sheet_name"],
            file_modified_at=source["file_modified_at"], imported_at=source["imported_at"],
            headers_json=json.dumps(source["headers"], ensure_ascii=False), expected_count=source["record_count"],
            records_sha256=source["records_sha256"], active=True))
        db.flush()
        db.add_all([TourismPlace(id=r["id"], source_id=source["id"], source_row=r["source_row"],
            district=r["district"], raw_district=r["raw_district"], name=r["name"], description=r["description"],
            raw_json=json.dumps(r["raw_values"], ensure_ascii=False), review_status=r["review_status"]) for r in rows])

def get_place(place_id):
    with Session() as db:
        record = db.get(TourismPlace, place_id)
        if not record:
            raise HTTPException(404, "找不到這筆景點資料。")
        return place_dict(record, db.get(TourismSource, record.source_id))

def list_places(q="", district="", page=1, page_size=18):
    with Session() as db:
        source = db.scalar(select(TourismSource).where(TourismSource.active.is_(True)))
        if not source:
            raise HTTPException(503, "景點資料庫尚未完成匯入。")
        base = select(TourismPlace).where(TourismPlace.source_id == source.id)
        if district:
            base = base.where(TourismPlace.district == district)
        if q.strip():
            # Escape SQL LIKE metacharacters: a user's % or _ is a literal search character.
            term = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            base = base.where(or_(*(col.ilike("%" + term + "%", escape="\\") for col in [TourismPlace.name, TourismPlace.description, TourismPlace.district])))
        count = db.scalar(select(func.count()).select_from(base.subquery()))
        rows = db.scalars(base.order_by(TourismPlace.district, TourismPlace.name, TourismPlace.id).offset((page-1)*page_size).limit(page_size)).all()
        districts = db.execute(select(TourismPlace.district, func.count()).where(TourismPlace.source_id == source.id).group_by(TourismPlace.district).order_by(TourismPlace.district)).all()
        return {"items": [place_dict(r, source) for r in rows], "total": count, "page": page, "pageSize": page_size,
            "pages": max(1, (count + page_size - 1) // page_size), "source": source_dict(source),
            "districts": [{"name": name, "count": n} for name, n in districts],
            "notice": "附件原始內容尚未獨立查證；營業時間、票價與交通請另查官方公告。"}
