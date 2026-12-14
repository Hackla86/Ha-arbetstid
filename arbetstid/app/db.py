"""Lagring i SQLite (/data/arbetstid.db) – följer med i Home Assistants säkerhetskopior."""
from __future__ import annotations

import sqlite3
import threading
from datetime import date, datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT '#0a84ff',
    break_min INTEGER NOT NULL DEFAULT 0,
    counts_normal INTEGER NOT NULL DEFAULT 1,
    archived INTEGER NOT NULL DEFAULT 0,
    sort INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS entries(
    id INTEGER PRIMARY KEY,
    job_id INTEGER REFERENCES jobs(id),
    start TEXT NOT NULL,
    stop TEXT,
    break_min INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS entries_start ON entries(start);
CREATE TABLE IF NOT EXISTS days(
    day TEXT PRIMARY KEY,
    note TEXT NOT NULL DEFAULT '',
    absence TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""

COLORS = ["#0a84ff", "#30d158", "#ff9f0a", "#ff375f", "#bf5af2", "#64d2ff", "#ffd60a", "#ac8e68"]


class DBError(Exception):
    pass


class Store:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        with self._lock:
            self.conn.close()

    def _q(self, sql: str, args=()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def _x(self, sql: str, args=()) -> int:
        with self._lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur.lastrowid

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="seconds")

    # -------------------------------------------------------------- meta
    def meta(self, key: str, default: str | None = None) -> str | None:
        rows = self._q("SELECT value FROM meta WHERE key=?", (key,))
        return rows[0]["value"] if rows else default

    def set_meta(self, key: str, value: str | None) -> None:
        if value is None:
            self._x("DELETE FROM meta WHERE key=?", (key,))
        else:
            self._x("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value))

    # -------------------------------------------------------------- jobb
    def jobs(self, include_archived: bool = True) -> list[dict]:
        sql = "SELECT * FROM jobs" + ("" if include_archived else " WHERE archived=0") + " ORDER BY sort, id"
        return self._q(sql)

    def job(self, job_id) -> dict | None:
        rows = self._q("SELECT * FROM jobs WHERE id=?", (job_id,))
        return rows[0] if rows else None

    def job_by_name(self, name: str) -> dict | None:
        rows = self._q("SELECT * FROM jobs WHERE lower(name)=lower(?) ORDER BY archived, id", (name.strip(),))
        return rows[0] if rows else None

    def save_job(self, data: dict) -> dict:
        name = str(data.get("name") or "").strip()[:60]
        if not name:
            raise DBError("Jobbet måste ha ett namn")
        color = str(data.get("color") or "").strip()
        if not (len(color) == 7 and color.startswith("#")):
            color = COLORS[len(self.jobs()) % len(COLORS)]
        try:
            brk = max(0, min(600, int(data.get("break_min") or 0)))
        except (TypeError, ValueError):
            raise DBError("Ogiltig rast")
        counts = 1 if data.get("counts_normal", True) else 0
        archived = 1 if data.get("archived") else 0
        if data.get("id"):
            if not self.job(data["id"]):
                raise DBError("Jobbet finns inte")
            self._x("UPDATE jobs SET name=?, color=?, break_min=?, counts_normal=?, archived=? WHERE id=?",
                    (name, color, brk, counts, archived, int(data["id"])))
            return self.job(data["id"])
        sort = (max((j["sort"] for j in self.jobs()), default=0) + 1)
        new_id = self._x("INSERT INTO jobs(name,color,break_min,counts_normal,archived,sort) VALUES(?,?,?,?,?,?)",
                         (name, color, brk, counts, archived, sort))
        return self.job(new_id)

    def delete_job(self, job_id: int) -> None:
        used = self._q("SELECT COUNT(*) AS n FROM entries WHERE job_id=?", (job_id,))[0]["n"]
        if used:
            # Historiken ska finnas kvar – arkivera i stället för att ta bort
            self._x("UPDATE jobs SET archived=1 WHERE id=?", (job_id,))
        else:
            self._x("DELETE FROM jobs WHERE id=?", (job_id,))

    # -------------------------------------------------------------- pass
    def entry(self, entry_id: int) -> dict | None:
        rows = self._q("SELECT * FROM entries WHERE id=?", (entry_id,))
        return rows[0] if rows else None

    def running(self) -> dict | None:
        rows = self._q("SELECT * FROM entries WHERE stop IS NULL ORDER BY start DESC LIMIT 1")
        return rows[0] if rows else None

    def last_stopped(self) -> dict | None:
        rows = self._q("SELECT * FROM entries WHERE stop IS NOT NULL ORDER BY stop DESC LIMIT 1")
        return rows[0] if rows else None

    def entries_between(self, first: date, last: date) -> list[dict]:
        return self._q("SELECT * FROM entries WHERE start >= ? AND start < ? ORDER BY start",
                       (first.isoformat(), date.fromordinal(last.toordinal() + 1).isoformat()))

    def first_entry_day(self) -> date | None:
        rows = self._q("SELECT MIN(start) AS s FROM entries")
        return date.fromisoformat(rows[0]["s"][:10]) if rows and rows[0]["s"] else None

    def add_entry(self, job_id, start: str, stop: str | None, break_min: int = 0) -> dict:
        now = self._now()
        new_id = self._x("INSERT INTO entries(job_id,start,stop,break_min,created,updated) VALUES(?,?,?,?,?,?)",
                         (job_id, start, stop, int(break_min), now, now))
        return self.entry(new_id)

    def update_entry(self, entry_id: int, **fields) -> dict:
        allowed = {k: v for k, v in fields.items() if k in ("job_id", "start", "stop", "break_min")}
        if not allowed:
            return self.entry(entry_id)
        sets = ", ".join(f"{k}=?" for k in allowed) + ", updated=?"
        self._x(f"UPDATE entries SET {sets} WHERE id=?", (*allowed.values(), self._now(), entry_id))
        return self.entry(entry_id)

    def delete_entry(self, entry_id: int) -> None:
        self._x("DELETE FROM entries WHERE id=?", (entry_id,))

    # -------------------------------------------------------------- dagar
    def day_info(self, first: date, last: date) -> dict[str, dict]:
        rows = self._q("SELECT * FROM days WHERE day BETWEEN ? AND ?", (first.isoformat(), last.isoformat()))
        return {r["day"]: r for r in rows}

    def first_day_info(self) -> date | None:
        rows = self._q("SELECT MIN(day) AS d FROM days WHERE absence != ''")
        return date.fromisoformat(rows[0]["d"]) if rows and rows[0]["d"] else None

    def save_day(self, day: str, note: str | None = None, absence: str | None = None) -> dict:
        cur = self._q("SELECT * FROM days WHERE day=?", (day,))
        row = cur[0] if cur else {"note": "", "absence": ""}
        note = row["note"] if note is None else str(note)[:2000]
        absence = row["absence"] if absence is None else str(absence)
        if not note and not absence:
            self._x("DELETE FROM days WHERE day=?", (day,))
        else:
            self._x("INSERT INTO days(day,note,absence) VALUES(?,?,?) "
                    "ON CONFLICT(day) DO UPDATE SET note=excluded.note, absence=excluded.absence",
                    (day, note, absence))
        return {"day": day, "note": note, "absence": absence}

    # -------------------------------------------------------------- export
    def export_all(self) -> dict:
        return {"jobs": self._q("SELECT * FROM jobs ORDER BY id"),
                "entries": self._q("SELECT * FROM entries ORDER BY start"),
                "days": self._q("SELECT * FROM days ORDER BY day")}
