from datetime import date, datetime
from zoneinfo import ZoneInfo

from app import calc
from app.settings import DEFAULTS

TZ = ZoneInfo("Europe/Stockholm")


def test_holidays_2026():
    h = calc.swedish_holidays(2026)
    assert h[date(2026, 4, 3)] == "Långfredagen"
    assert h[date(2026, 4, 6)] == "Annandag påsk"
    assert h[date(2026, 5, 14)] == "Kristi himmelsfärdsdag"
    assert h[date(2026, 6, 19)] == "Midsommarafton"
    assert h[date(2026, 10, 31)] == "Alla helgons dag"
    assert calc.swedish_holidays(2027)[date(2027, 11, 6)] == "Alla helgons dag"


def test_minutes_across_dst():
    # Sommartid börjar 2026-03-29 02:00 → natten är en timme kortare
    a, b = datetime(2026, 3, 28, 22, 0), datetime(2026, 3, 29, 6, 0)
    assert calc.minutes_between(a, b, TZ) == 7 * 60


def test_ob_priority_and_midnight():
    rules = DEFAULTS["ob_rules"]
    hol = calc.Holidays(True)
    # Fredag 17:00 → lördag 02:00: kväll 18–24 (6 h) + helg 00–02 (2 h)
    ob = calc.ob_minutes(datetime(2026, 12, 11, 17), datetime(2026, 12, 12, 2), rules, hol)
    assert ob == {"OB kväll": 360, "OB helg": 120}
    # Juldagen (fredag) räknas som helg hela dagen, inte kväll
    ob = calc.ob_minutes(datetime(2026, 12, 25, 16), datetime(2026, 12, 25, 20), rules, hol)
    assert ob == {"OB helg": 240}
    # Vanlig vardag dagtid → ingen OB
    assert calc.ob_minutes(datetime(2026, 12, 9, 7), datetime(2026, 12, 9, 16), rules, hol) == {}


def test_period_ranges():
    assert calc.period_range("week:2026-W50")[:2] == (date(2026, 12, 7), date(2026, 12, 13))
    assert calc.period_range("month:2026-02")[:2] == (date(2026, 2, 1), date(2026, 2, 28))
    assert calc.previous_period("week", date(2026, 12, 14)) == "week:2026-W50"
    assert calc.previous_period("month", date(2027, 1, 1)) == "month:2026-12"
    assert calc.previous_period("week", date(2027, 1, 4)) == "week:2026-W53"


def test_summarize_flex_and_absence():
    jobs = {1: {"name": "A", "color": "#000", "counts_normal": 1}, 2: {"name": "B", "color": "#111", "counts_normal": 0}}
    entries = [
        {"id": 1, "job_id": 1, "start": "2026-12-07T07:00", "stop": "2026-12-07T16:30", "break_min": 30},  # 9 h
        {"id": 2, "job_id": 1, "start": "2026-12-08T07:00", "stop": "2026-12-08T15:00", "break_min": 30},  # 7.5 h
        {"id": 3, "job_id": 2, "start": "2026-12-12T10:00", "stop": "2026-12-12T14:00", "break_min": 0},  # lör, B
    ]
    info = {"2026-12-09": {"note": "", "absence": "semester"}}
    now = datetime(2026, 12, 13, 12, 0)
    s = calc.summarize(entries, info, jobs, DEFAULTS, date(2026, 12, 7), date(2026, 12, 13), now, TZ)
    assert s["worked_min"] == 9 * 60 + 450 + 240
    # Normaltid: mån, tis, tor, fre (ons semester) = 32 h; räknat (utan jobb B) 16.5 h
    assert s["normal_min"] == 32 * 60
    assert s["diff_min"] == 990 - 32 * 60
    assert s["absence"] == {"semester": 1}
    assert s["ob"] == {"OB helg": 240}
    assert s["per_job"] == {"A": 990, "B": 240}


def test_future_days_have_no_normal_time():
    now = datetime(2026, 12, 9, 12, 0)
    s = calc.summarize([], {}, {}, DEFAULTS, date(2026, 12, 7), date(2026, 12, 13), now, TZ)
    assert s["normal_min"] == 3 * 8 * 60  # mån–ons


def test_hm():
    assert calc.hm(475) == "7:55"
    assert calc.hm(-30, sign=True) == "−0:30"
    assert calc.hm(90, sign=True) == "+1:30"
