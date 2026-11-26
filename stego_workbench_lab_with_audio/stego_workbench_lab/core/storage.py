"""SQLite persistence, run/report logging and deterministic sample image generation."""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from werkzeug.security import generate_password_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  display_name TEXT NOT NULL,
  email TEXT DEFAULT '',
  plan TEXT DEFAULT 'Free',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  user_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
  PRIMARY KEY (user_id, key)
);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  module TEXT NOT NULL,
  operation TEXT NOT NULL,
  filename TEXT DEFAULT '',
  metric_label TEXT DEFAULT '',
  metric_value REAL,
  details TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  run_id INTEGER,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  payload TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_user ON runs(user_id, id);
CREATE INDEX IF NOT EXISTS idx_reports_user ON reports(user_id, created_at);
"""

DEFAULT_SETTINGS = {
    "theme": "light", "default_method": "sequential", "autosave": "1", "warn_threshold": "50",
}
SAMPLES = {
    "gradient": {"file": "smooth_gradient.png", "label": "Smooth Gradient", "size": (800, 600)},
    "texture": {"file": "high_texture_photo.png", "label": "High-Texture Photo", "size": (1024, 768)},
    "geometric": {"file": "geometric_pattern.png", "label": "Geometric Pattern", "size": (800, 600)},
}


def now_iso() -> str:
    """Current UTC time as ISO-8601 with Z suffix."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _gradient(w: int, h: int) -> np.ndarray:
    y, x = np.mgrid[0:h, 0:w].astype(np.float64)
    r = 40 + 170 * x / w
    g = 70 + 130 * y / h
    b = 190 - 110 * (x + y) / (w + h)
    return np.clip(np.stack([r, g, b], axis=2), 0, 255).astype(np.uint8)


def _texture(w: int, h: int) -> np.ndarray:
    rng = np.random.default_rng(2026)
    acc = np.zeros((h, w, 3))
    for cells, amp in ((6, 70), (14, 40), (36, 22)):
        small = rng.random((cells, int(cells * w / h) + 2, 3)) * 255
        up = Image.fromarray(small.astype(np.uint8)).resize((w, h), Image.BICUBIC)
        acc += (np.asarray(up, dtype=np.float64) - 128) * amp / 128
    y, x = np.mgrid[0:h, 0:w]
    acc += 12 * np.sin(x / 9.0 + y / 23.0)[:, :, None]
    return np.clip(128 + acc, 0, 255).astype(np.uint8)


def _geometric(w: int, h: int) -> np.ndarray:
    img = Image.fromarray(_gradient(w, h)[:, ::-1].copy())
    d = ImageDraw.Draw(img)
    palette = [(20, 184, 166), (99, 102, 241), (245, 158, 11), (239, 68, 68), (15, 23, 42)]
    for i in range(14):
        c = palette[i % len(palette)]
        x0, y0 = 40 + (i * 97) % (w - 200), 30 + (i * 61) % (h - 180)
        if i % 3 == 0:
            d.ellipse([x0, y0, x0 + 120, y0 + 120], fill=c)
        elif i % 3 == 1:
            d.rectangle([x0, y0, x0 + 150, y0 + 90], fill=c)
        else:
            d.polygon([(x0, y0 + 110), (x0 + 70, y0), (x0 + 140, y0 + 110)], fill=c)
    for i in range(0, w, 50):
        d.line([(i, 0), (w - i, h)], fill=(255, 255, 255), width=2)
    return np.asarray(img)


def ensure_samples(sample_dir: Path) -> bool:
    """Create the 3 deterministic sample PNGs if missing. Returns True when all exist."""
    sample_dir.mkdir(parents=True, exist_ok=True)
    makers = {"gradient": _gradient, "texture": _texture, "geometric": _geometric}
    for key, meta in SAMPLES.items():
        path = sample_dir / meta["file"]
        if not path.exists():
            w, h = meta["size"]
            Image.fromarray(makers[key](w, h), "RGB").save(path, "PNG")
    return all((sample_dir / m["file"]).exists() for m in SAMPLES.values())


class Storage:
    """Thin wrapper around the SQLite database. A new connection is opened per call."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db_path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def init(self) -> float:
        """Create tables and seed the demo account. Returns connection time in ms."""
        t0 = time.perf_counter()
        with self.conn() as c:
            c.executescript(SCHEMA)
            c.execute("SELECT 1").fetchone()
        ms = (time.perf_counter() - t0) * 1000
        self.seed_demo()
        return ms

    def seed_demo(self) -> None:
        """Insert the demo / demo123 account (display name Maya Lin) when absent."""
        with self.conn() as c:
            if not c.execute("SELECT 1 FROM users WHERE username='demo'").fetchone():
                c.execute(
                    "INSERT INTO users(username,password_hash,display_name,email,plan,created_at) VALUES (?,?,?,?,?,?)",
                    ("demo", generate_password_hash("demo123"), "Maya Lin", "maya.lin@university.edu", "Free", now_iso()),
                )

    # ---- users -----------------------------------------------------------------
    def create_user(self, username: str, password: str, display_name: str = "") -> int:
        with self.conn() as c:
            cur = c.execute(
                "INSERT INTO users(username,password_hash,display_name,plan,created_at) VALUES (?,?,?,?,?)",
                (username, generate_password_hash(password), display_name or username, "Free", now_iso()),
            )
            return int(cur.lastrowid)

    def user_by_name(self, username: str):
        with self.conn() as c:
            return c.execute("SELECT * FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone()

    def user_by_id(self, uid: int):
        with self.conn() as c:
            return c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

    def update_user(self, uid: int, **fields) -> None:
        allowed = {"display_name", "email", "plan", "password_hash"}
        items = [(k, v) for k, v in fields.items() if k in allowed]
        if not items:
            return
        sql = "UPDATE users SET " + ",".join(f"{k}=?" for k, _ in items) + " WHERE id=?"
        with self.conn() as c:
            c.execute(sql, [v for _, v in items] + [uid])

    def delete_user(self, uid: int) -> None:
        with self.conn() as c:
            for t in ("settings", "runs", "reports"):
                c.execute(f"DELETE FROM {t} WHERE user_id=?", (uid,))
            c.execute("DELETE FROM users WHERE id=?", (uid,))

    # ---- settings --------------------------------------------------------------
    def get_settings(self, uid: int) -> dict:
        with self.conn() as c:
            rows = c.execute("SELECT key,value FROM settings WHERE user_id=?", (uid,)).fetchall()
        out = dict(DEFAULT_SETTINGS)
        out.update({r["key"]: r["value"] for r in rows})
        return out

    def set_setting(self, uid: int, key: str, value: str) -> None:
        with self.conn() as c:
            c.execute("INSERT OR REPLACE INTO settings(user_id,key,value) VALUES (?,?,?)", (uid, key, str(value)))

    # ---- runs and reports ------------------------------------------------------
    def log_run(self, uid: int, module: str, operation: str, filename: str, metric_label: str,
                metric_value: float | None, details: dict, report_kind: str, report_title: str,
                make_report: bool = True) -> tuple[int, str | None]:
        """Insert a run and (optionally) its report. Returns (run_id, report_id)."""
        created = now_iso()
        with self.conn() as c:
            cur = c.execute(
                "INSERT INTO runs(user_id,module,operation,filename,metric_label,metric_value,details,created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (uid, module, operation, filename, metric_label, metric_value, json.dumps(details), created),
            )
            run_id = int(cur.lastrowid)
            report_id = None
            if make_report:
                report_id = f"RPT-{datetime.now(timezone.utc):%Y-%m%d}-{uuid.uuid4().hex[:4].upper()}"
                payload = {"report_id": report_id, "run_id": run_id, "kind": report_kind, "title": report_title,
                           "module": module, "operation": operation, "filename": filename,
                           "created_at": created, "details": details}
                c.execute("INSERT INTO reports(id,user_id,run_id,kind,title,payload,created_at) VALUES (?,?,?,?,?,?,?)",
                          (report_id, uid, run_id, report_kind, report_title, json.dumps(payload), created))
        return run_id, report_id

    def list_runs(self, uid: int, module: str = "", q: str = "", limit: int = 500) -> list[dict]:
        sql, args = "SELECT r.*, (SELECT id FROM reports WHERE run_id=r.id LIMIT 1) AS report_id FROM runs r WHERE user_id=?", [uid]
        if module:
            sql += " AND module=?"
            args.append(module)
        if q:
            sql += " AND (operation LIKE ? OR filename LIKE ?)"
            args += [f"%{q}%", f"%{q}%"]
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self.conn() as c:
            rows = c.execute(sql, args).fetchall()
        return [{**dict(r), "details": json.loads(r["details"])} for r in rows]

    def get_run(self, uid: int, run_id: int):
        with self.conn() as c:
            r = c.execute("SELECT * FROM runs WHERE id=? AND user_id=?", (run_id, uid)).fetchone()
        return None if r is None else {**dict(r), "details": json.loads(r["details"])}

    def list_reports(self, uid: int) -> list[dict]:
        with self.conn() as c:
            rows = c.execute("SELECT id,run_id,kind,title,created_at FROM reports WHERE user_id=? ORDER BY created_at DESC, rowid DESC", (uid,)).fetchall()
        return [dict(r) for r in rows]

    def get_report(self, uid: int, rid: str):
        with self.conn() as c:
            r = c.execute("SELECT * FROM reports WHERE id=? AND user_id=?", (rid, uid)).fetchone()
        return None if r is None else {**dict(r), "payload": json.loads(r["payload"])}

    def clear_history(self, uid: int) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM runs WHERE user_id=?", (uid,))
            c.execute("DELETE FROM reports WHERE user_id=?", (uid,))

    def stats(self, uid: int) -> dict:
        """KPI numbers, per-day series and module split, all computed from the runs table."""
        with self.conn() as c:
            total = c.execute("SELECT COUNT(*) n FROM runs WHERE user_id=?", (uid,)).fetchone()["n"]
            ops = {r["operation"]: r["n"] for r in c.execute(
                "SELECT operation, COUNT(*) n FROM runs WHERE user_id=? GROUP BY operation", (uid,))}
            mods = {r["module"]: r["n"] for r in c.execute(
                "SELECT module, COUNT(*) n FROM runs WHERE user_id=? GROUP BY module", (uid,))}
            avg_psnr = c.execute("SELECT AVG(metric_value) v FROM runs WHERE user_id=? AND operation='Embed' AND metric_label='PSNR dB'", (uid,)).fetchone()["v"]
            avg_det = c.execute("SELECT AVG(metric_value) v FROM runs WHERE user_id=? AND module='Lab' AND metric_label='Score %'", (uid,)).fetchone()["v"]
            daily = {r["d"]: r["n"] for r in c.execute(
                "SELECT substr(created_at,1,10) d, COUNT(*) n FROM runs WHERE user_id=? GROUP BY d", (uid,))}
            last = c.execute("SELECT operation, filename, created_at FROM runs WHERE user_id=? ORDER BY id DESC LIMIT 1", (uid,)).fetchone()
        series, today = [], datetime.now(timezone.utc).date()
        for i in range(13, -1, -1):
            d = (today.fromordinal(today.toordinal() - i)).isoformat()
            series.append({"date": d, "runs": daily.get(d, 0)})
        return {
            "total": total, "embeds": ops.get("Embed", 0), "extractions": ops.get("Extract", 0),
            "stress": ops.get("Stress-Test", 0), "scans": mods.get("Lab", 0),
            "avg_psnr": None if avg_psnr is None else round(avg_psnr, 2),
            "avg_detection": None if avg_det is None else round(avg_det, 1),
            "series": series, "modules": {"Workbench": mods.get("Workbench", 0), "Lab": mods.get("Lab", 0)},
            "last": None if last is None else dict(last),
        }


def clear_dir(path: Path, keep: tuple[str, ...] = ()) -> int:
    """Delete regular files in a folder (not subfolders). Returns the number removed."""
    n = 0
    for p in Path(path).glob("*"):
        if p.is_file() and p.name not in keep:
            try:
                os.remove(p)
                n += 1
            except OSError:
                pass
    return n
