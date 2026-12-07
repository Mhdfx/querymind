"""CSV/XLSX upload -> new SQLite database file -> new datasource (S)."""

from __future__ import annotations

import io
import re
import sqlite3
import unicodedata
import uuid
from pathlib import Path

import pandas as pd

from app.config import DATA_DIR

UPLOADS_DIR = DATA_DIR / "uploads"  # tests monkeypatch this
MAX_UPLOAD_BYTES = 25 * 1024 * 1024


class UploadError(ValueError):
    pass


def safe_identifier(name: str, fallback: str = "col") -> str:
    text = unicodedata.normalize("NFKD", str(name))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    if not text:
        text = fallback
    if text[0].isdigit():
        text = f"{fallback}_{text}"
    return text[:60]


def _dedupe(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in names:
        if n in seen:
            seen[n] += 1
            out.append(f"{n}_{seen[n]}")
        else:
            seen[n] = 0
            out.append(n)
    return out


def read_tables(filename: str, content: bytes) -> dict[str, pd.DataFrame]:
    if len(content) > MAX_UPLOAD_BYTES:
        raise UploadError("File too large (max 25 MB)")
    if not content:
        raise UploadError("Empty file")
    suffix = Path(filename or "").suffix.lower()
    stem = safe_identifier(Path(filename or "data").stem, "t")
    try:
        if suffix == ".csv":
            text = None
            for enc in ("utf-8-sig", "latin-1"):
                try:
                    text = content.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            frames = {stem: pd.read_csv(io.StringIO(text or ""), sep=None, engine="python")}
        elif suffix in (".xlsx", ".xlsm"):
            sheets = pd.read_excel(io.BytesIO(content), sheet_name=None, engine="openpyxl")
            frames = {safe_identifier(name, "t"): df for name, df in sheets.items()}
        else:
            raise UploadError("Unsupported file type: upload a .csv or .xlsx file")
    except UploadError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise UploadError(f"Could not read file: {exc}") from exc
    frames = {name: df for name, df in frames.items() if not df.empty}
    if not frames:
        raise UploadError("No data found in file")
    for df in frames.values():
        df.columns = _dedupe([safe_identifier(c) for c in df.columns])
    return frames


def write_sqlite(frames: dict[str, pd.DataFrame]) -> Path:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOADS_DIR / f"upload_{uuid.uuid4().hex[:12]}.sqlite"
    conn = sqlite3.connect(path)
    try:
        for name, df in frames.items():
            df.to_sql(name, conn, index=False, if_exists="replace")
        conn.commit()
    finally:
        conn.close()
    return path
