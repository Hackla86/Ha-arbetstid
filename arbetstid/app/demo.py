"""Exempeldata för DEMO=1 (bara om databasen är tom)."""
from __future__ import annotations

import random
from datetime import datetime, timedelta

NOTES = ["Service på värmepump", "Möte med kund, offert", "Installation laddbox", "Felsökning elcentral",
         "Kontorsdag, fakturering", "", "", ""]


def seed(store) -> None:
    if store.jobs():
        return
    rnd = random.Random(42)
    a = store.save_job({"name": "Elfirman", "color": "#0a84ff", "break_min": 30})
    b = store.save_job({"name": "Extrajobb", "color": "#ff9f0a", "break_min": 0, "counts_normal": False})
    today = datetime.now().replace(second=0, microsecond=0)
    for back in range(45, 0, -1):
        day = (today - timedelta(days=back)).date()
        if day.weekday() < 5:
            start = datetime.combine(day, datetime.min.time()).replace(hour=7, minute=rnd.choice([0, 5, 15, 30]))
            stop = start + timedelta(hours=8, minutes=rnd.choice([15, 30, 45, 60, 90]))
            store.add_entry(a["id"], start.isoformat(timespec="minutes"), stop.isoformat(timespec="minutes"), 30)
            note = rnd.choice(NOTES)
            if note:
                store.save_day(day.isoformat(), note)
        elif day.weekday() == 5 and rnd.random() < 0.5:
            start = datetime.combine(day, datetime.min.time()).replace(hour=10)
            store.add_entry(b["id"], start.isoformat(timespec="minutes"),
                            (start + timedelta(hours=4)).isoformat(timespec="minutes"), 0)
    store.set_meta("current_job", str(a["id"]))
