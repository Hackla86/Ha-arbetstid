import asyncio
import os
from datetime import datetime, timedelta

import pytest

from app import calc
from app.db import Store
from app.report import build_pdf
from app.service import Service, ServiceError
from app.settings import SettingsStore


class FakeHA:
    def __init__(self):
        self.states = {}

    async def set_state(self, eid, state, attrs):
        self.states[eid] = (state, attrs)


def make(tmp_path, now=None, ha=None):
    store = Store(os.path.join(tmp_path, "a.db"))
    svc = Service(store, SettingsStore(os.path.join(tmp_path, "s.json")), ha)
    if now:
        svc.now = lambda: now
    return svc


def run(c):
    return asyncio.run(c)


def test_checkin_checkout_default_break_and_job_memory(tmp_path):
    t = datetime(2026, 12, 9, 7, 0)
    svc = make(tmp_path, t)
    a = svc.save_job({"name": "Elfirman", "break_min": 30})
    b = svc.save_job({"name": "Extra"})
    run(svc.select_job(b["id"]))
    run(svc.check_in())
    assert svc.store.running()["job_id"] == b["id"]
    with pytest.raises(ServiceError):
        run(svc.check_in())
    svc.now = lambda: t + timedelta(hours=8, minutes=30)
    e = run(svc.check_out())
    assert e["break_min"] == 0  # jobb Extra har ingen rast
    # Nästa dag: jobbet är kvar som valt
    svc.now = lambda: t + timedelta(days=1)
    run(svc.check_in())
    assert svc.store.running()["job_id"] == b["id"]
    # Byt jobb mitt i: checka ut och in
    svc.now = lambda: t + timedelta(days=1, hours=2)
    run(svc.switch_job(a["id"]))
    assert svc.store.running()["job_id"] == a["id"] and svc.current_job_id() == a["id"]
    svc.now = lambda: t + timedelta(days=1, hours=9)
    e = run(svc.check_out())
    assert e["break_min"] == 30


def test_edit_validation_and_overlap(tmp_path):
    svc = make(tmp_path, datetime(2026, 12, 13, 12, 0))
    j = svc.save_job({"name": "A"})
    run(svc.save_entry({"job_id": j["id"], "start": "2026-12-10T07:00", "stop": "2026-12-10T16:00", "break_min": 30}))
    with pytest.raises(ServiceError, match="överlappar"):
        run(svc.save_entry({"job_id": j["id"], "start": "2026-12-10T15:00", "stop": "2026-12-10T18:00"}))
    with pytest.raises(ServiceError, match="efter starttiden"):
        run(svc.save_entry({"start": "2026-12-11T10:00", "stop": "2026-12-11T09:00"}))
    with pytest.raises(ServiceError, match="framtiden"):
        run(svc.save_entry({"start": "2026-12-14T10:00", "stop": "2026-12-14T12:00"}))
    # Nattpass över midnatt
    e = run(svc.save_entry({"job_id": j["id"], "start": "2026-12-11T22:00", "stop": "2026-12-12T06:00"}))
    e2 = run(svc.save_entry({**e, "break_min": 15}))
    assert e2["break_min"] == 15 and e2["stop"] == "2026-12-12T06:00"
    s, title = svc.period_summary("week:2026-W50")
    assert title == "Vecka 50 2026"
    assert s["worked_min"] == 8 * 60 + 30 + 8 * 60 - 15


def test_status_sensors_and_pdf(tmp_path):
    ha = FakeHA()
    svc = make(tmp_path, datetime(2026, 12, 9, 12, 0), ha)
    j = svc.save_job({"name": "Elfirman", "break_min": 30})
    run(svc.save_entry({"job_id": j["id"], "start": "2026-12-08T07:00", "stop": "2026-12-08T16:00", "break_min": 30}))
    run(svc.save_day("2026-12-08", note="Installerade laddbox – 22 kW ✓"))
    run(svc.check_in(at="2026-12-09T08:00"))
    st = svc.status()
    assert st["running"]["job"] == "Elfirman"
    assert st["today_summary"]["worked_min"] == 240
    run(svc.publish_sensors())
    assert ha.states["sensor.arbetstid_status"][0] == "Incheckad"
    assert ha.states["sensor.arbetstid_idag"][0] == 4.0
    pdf, name, summary = svc.report_pdf("week:2026-W50")
    assert pdf.startswith(b"%PDF") and name == "arbetstid-vecka-50-2026.pdf"
    pdf_month = build_pdf(svc.period_summary("month:2026-12")[0], "December 2026", "Test")
    assert len(pdf_month) > 1000


def test_events_from_ha(tmp_path):
    svc = make(tmp_path, datetime(2026, 12, 9, 7, 0))
    svc.save_job({"name": "Elfirman"})
    b = svc.save_job({"name": "Extra"})
    run(svc.handle_event({"action": "checka_in", "jobb": "extra"}))
    assert svc.store.running()["job_id"] == b["id"]
    svc.now = lambda: datetime(2026, 12, 9, 15, 0)
    run(svc.handle_event({"action": "vaxla"}))
    assert svc.store.running() is None


def test_auto_report_once(tmp_path, monkeypatch):
    svc = make(tmp_path, datetime(2026, 12, 14, 7, 5))  # måndag
    svc.settings.update({"auto_week": True, "smtp_host": "x", "mail_to": "a@b.se"})
    sent = []

    async def fake_mail(period, job_id=None, to=None):
        sent.append(period)
        return "a@b.se"
    monkeypatch.setattr(svc, "mail_report", fake_mail)
    run(svc._auto_reports())
    run(svc._auto_reports())
    assert sent == ["week:2026-W50"]


def test_settings_mask_password(tmp_path):
    s = SettingsStore(os.path.join(tmp_path, "s.json"))
    assert s.update({"smtp_password": "hemligt", "mail_to": "a@b.se; c@d.se"}) == []
    assert s.public()["smtp_password"] != "hemligt"
    s.update({"smtp_password": s.public()["smtp_password"]})
    assert s["smtp_password"] == "hemligt"
    assert s.mail_recipients() == ["a@b.se", "c@d.se"]
    assert s.update({"mail_to": "inte en adress"})


def test_round_time():
    d = datetime(2026, 12, 9, 16, 7)
    assert calc.round_time(d, 15) == datetime(2026, 12, 9, 16, 0)
    assert calc.round_time(d.replace(minute=8), 15) == datetime(2026, 12, 9, 16, 15)
    assert calc.round_time(d.replace(hour=23, minute=55), 15) == datetime(2026, 12, 10, 0, 0)
    assert calc.round_time(d, 0) == d


def test_checkout_rounding_and_toggle(tmp_path):
    t = datetime(2026, 12, 9, 7, 0)
    svc = make(tmp_path, t)
    run(svc.check_in())
    svc.now = lambda: datetime(2026, 12, 9, 16, 8)
    e = run(svc.check_out())
    assert e["stop"] == "2026-12-09T16:15"  # närmaste kvart (standard)
    # Checkar in igen innan den avrundade tiden – fortsätter där förra passet slutade
    svc.now = lambda: datetime(2026, 12, 9, 16, 10)
    e = run(svc.check_in())
    assert e["start"] == "2026-12-09T16:15"
    svc.now = lambda: datetime(2026, 12, 9, 17, 7)
    assert run(svc.check_out())["stop"] == "2026-12-09T17:00"
    # Avstängd
    assert svc.settings.update({"round_min": 0}) == []
    svc.now = lambda: datetime(2026, 12, 10, 7, 0)
    run(svc.check_in())
    svc.now = lambda: datetime(2026, 12, 10, 16, 8)
    assert run(svc.check_out())["stop"] == "2026-12-10T16:08"
    # Ange annan tid avrundas aldrig
    svc.settings.update({"round_min": 15})
    svc.now = lambda: datetime(2026, 12, 11, 7, 0)
    run(svc.check_in())
    svc.now = lambda: datetime(2026, 12, 11, 17, 0)
    assert run(svc.check_out("2026-12-11T16:08"))["stop"] == "2026-12-11T16:08"
    assert svc.settings.update({"round_min": 7}) != []


def test_quick_break_backwards(tmp_path):
    t = datetime(2026, 12, 9, 7, 0)
    svc = make(tmp_path, t)
    job = svc.save_job({"name": "Elfirman", "break_min": 45})
    run(svc.select_job(job["id"]))
    with pytest.raises(ServiceError):
        run(svc.add_break(30))  # inte incheckad
    run(svc.check_in())
    svc.now = lambda: t + timedelta(minutes=20)
    with pytest.raises(ServiceError):
        run(svc.add_break(30))  # skulle börja före passet
    svc.now = lambda: datetime(2026, 12, 9, 12, 0)
    r = run(svc.add_break(30))
    assert (r["break_from"], r["break_to"], r["break_min"]) == ("2026-12-09T11:30", "2026-12-09T12:00", 30)
    svc.now = lambda: datetime(2026, 12, 9, 14, 0)
    assert run(svc.add_break(15))["break_min"] == 45
    svc.now = lambda: datetime(2026, 12, 9, 16, 0)
    e = run(svc.check_out())
    assert e["break_min"] == 45  # registrerad rast behålls, förvald läggs inte till
    run(svc.handle_event({"action": "checka_in"}))
    svc.now = lambda: datetime(2026, 12, 9, 17, 0)
    run(svc.handle_event({"action": "rast", "minuter": 15}))
    assert svc.store.running()["break_min"] == 15
