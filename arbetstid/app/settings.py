"""Inställningar (JSON i /data/settings.json) med standardvärden och kontroll."""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from datetime import date

from .calc import HOLIDAY

DEFAULTS: dict = {
    "normal_hours": [8, 8, 8, 8, 8, 0, 0],
    "holidays": True,
    "flex_start": "",
    "flex_initial_h": 0,
    "ob_rules": [
        {"name": "OB helg", "days": [5, 6, HOLIDAY], "start": "00:00", "end": "24:00"},
        {"name": "OB kväll", "days": [0, 1, 2, 3, 4], "start": "18:00", "end": "24:00"},
        {"name": "OB natt", "days": [0, 1, 2, 3, 4], "start": "00:00", "end": "06:00"},
    ],
    "long_shift_warn_h": 12,
    "round_min": 15,
    "smtp_host": "",
    "smtp_port": 587,
    "smtp_security": "starttls",
    "smtp_user": "",
    "smtp_password": "",
    "mail_from": "",
    "mail_to": "",
    "mail_name": "",
    "auto_week": False,
    "auto_month": False,
    "auto_time": "07:00",
    "auto_job": 0,
    "ha_sensors": True,
}

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$|^24:00$")
_MAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
SECRET = "smtp_password"
MASK = "••••••••"


def _mails(value: str) -> list[str]:
    return [m.strip() for m in re.split(r"[,;\s]+", value or "") if m.strip()]


def validate(raw: dict, base: dict) -> tuple[dict, list[str]]:
    out = copy.deepcopy(base)
    errors: list[str] = []
    for key, default in DEFAULTS.items():
        if key not in raw:
            continue
        val = raw[key]
        try:
            if key == "normal_hours":
                if not isinstance(val, list) or len(val) != 7:
                    raise ValueError
                val = [max(0.0, min(24.0, round(float(v), 2))) for v in val]
            elif key == "ob_rules":
                rules = []
                for r in val or []:
                    name = str(r.get("name") or "").strip()[:40] or "OB"
                    days = [d for d in (r.get("days") or []) if d == HOLIDAY or (isinstance(d, int) and 0 <= d <= 6)]
                    st, en = str(r.get("start") or ""), str(r.get("end") or "")
                    if not _TIME_RE.match(st) or not _TIME_RE.match(en) or st == en:
                        errors.append(f"OB-regeln '{name}' har ogiltiga tider")
                        continue
                    if not days:
                        errors.append(f"OB-regeln '{name}' saknar dagar")
                        continue
                    rules.append({"name": name, "days": days, "start": st, "end": en})
                val = rules
            elif key == "flex_start":
                val = str(val or "")
                if val:
                    date.fromisoformat(val)
            elif key == "auto_time":
                if not _TIME_RE.match(str(val)) or str(val) == "24:00":
                    raise ValueError
            elif key in ("mail_from",):
                val = str(val or "").strip()
                if val and not _MAIL_RE.match(val):
                    raise ValueError
            elif key == "mail_to":
                val = ", ".join(_mails(str(val)))
                if any(not _MAIL_RE.match(m) for m in _mails(val)):
                    raise ValueError
            elif key == SECRET:
                if val == MASK:
                    continue
                val = str(val or "")
            elif key == "smtp_security":
                if val not in ("starttls", "ssl", "none"):
                    raise ValueError
            elif isinstance(default, bool):
                val = bool(val)
            elif key == "round_min":
                val = int(val or 0)
                if val not in (0, 5, 10, 15, 30):
                    raise ValueError
            elif key in ("smtp_port", "auto_job"):
                val = int(val or 0)
                if key == "smtp_port" and not 0 < val < 65536:
                    raise ValueError
            elif isinstance(default, (int, float)):
                val = float(val or 0)
                if key == "long_shift_warn_h":
                    val = max(0.0, min(48.0, val))
            else:
                val = str(val or "").strip()
        except (TypeError, ValueError, AttributeError):
            errors.append(f"Ogiltigt värde för {key}")
            continue
        out[key] = val
    return out, errors


class SettingsStore:
    def __init__(self, path: str):
        self.path = path
        self.values = copy.deepcopy(DEFAULTS)
        try:
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.values, _ = validate(saved, self.values)
        except (OSError, ValueError):
            pass

    def __getitem__(self, key):
        return self.values[key]

    def public(self) -> dict:
        v = copy.deepcopy(self.values)
        v[SECRET] = MASK if v.get(SECRET) else ""
        return v

    def update(self, raw: dict) -> list[str]:
        new, errors = validate(raw, self.values)
        if errors:
            return errors
        self.values = new
        self.save()
        return []

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path) or ".", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self.values, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def mail_recipients(self) -> list[str]:
        return _mails(self.values.get("mail_to") or "")
