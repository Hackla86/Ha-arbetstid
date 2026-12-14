"""Ren beräkningslogik: arbetad tid, normaltid, flex, OB, helgdagar och perioder."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

WEEKDAYS = ["Måndag", "Tisdag", "Onsdag", "Torsdag", "Fredag", "Lördag", "Söndag"]
WEEKDAYS_SHORT = ["mån", "tis", "ons", "tor", "fre", "lör", "sön"]
MONTHS = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti",
          "september", "oktober", "november", "december"]
ABSENCE_TYPES = {"semester": "Semester", "sjuk": "Sjuk", "vab": "VAB", "ledig": "Ledig", "komp": "Komp"}
HOLIDAY = "h"  # dagtyp i OB-regler: helgdag (röd dag/afton)


# ------------------------------------------------------------------ tid
def parse(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=None, microsecond=0)


def fmt(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat(timespec="minutes")


def round_time(value: datetime, step: int) -> datetime:
    """Avrundar till närmaste hela 'step' minuter (t.ex. kvart: 16:07 -> 16:00, 16:08 -> 16:15)."""
    if step <= 1:
        return value
    base = value.replace(second=0, microsecond=0)
    total = base.hour * 60 + base.minute
    rest = total % step
    delta = -rest if rest * 2 < step else step - rest
    return base + timedelta(minutes=delta)


def minutes_between(start: datetime, stop: datetime, tz: ZoneInfo) -> int:
    """Verklig tid mellan två lokala tidpunkter (hanterar sommartid)."""
    # Samma tzinfo ger väggklockans skillnad i Python – räkna via UTC
    a = start.replace(tzinfo=tz).astimezone(timezone.utc)
    b = stop.replace(tzinfo=tz).astimezone(timezone.utc)
    return max(0, round((b - a).total_seconds() / 60))


def hm(minutes: float | int, sign: bool = False) -> str:
    """Minuter → '7:45' (med tecken om sign=True)."""
    m = int(round(minutes))
    prefix = ("+" if m > 0 else "−" if m < 0 else "±") if sign else ("−" if m < 0 else "")
    m = abs(m)
    return f"{prefix}{m // 60}:{m % 60:02d}"


def hours(minutes: float | int) -> float:
    return round(minutes / 60.0, 2)


# ------------------------------------------------------------------ helgdagar
def _easter(year: int) -> date:
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _weekday_between(year: int, month: int, first: int, last: int, weekday: int) -> date:
    for d in range(first, last + 1):
        dt = date(year, month, d)
        if dt.weekday() == weekday:
            return dt
    raise ValueError("ingen dag hittad")


def swedish_holidays(year: int) -> dict[date, str]:
    """Röda dagar och aftnar (som brukar vara lediga) i Sverige."""
    e = _easter(year)
    midsommarafton = _weekday_between(year, 6, 19, 25, 4)
    days = {
        date(year, 1, 1): "Nyårsdagen",
        date(year, 1, 6): "Trettondedag jul",
        e - timedelta(days=2): "Långfredagen",
        e - timedelta(days=1): "Påskafton",
        e: "Påskdagen",
        e + timedelta(days=1): "Annandag påsk",
        date(year, 5, 1): "Första maj",
        e + timedelta(days=39): "Kristi himmelsfärdsdag",
        e + timedelta(days=49): "Pingstdagen",
        date(year, 6, 6): "Sveriges nationaldag",
        midsommarafton: "Midsommarafton",
        midsommarafton + timedelta(days=1): "Midsommardagen",
        date(year, 10, 31) + timedelta(days=(5 - date(year, 10, 31).weekday()) % 7): "Alla helgons dag",
        date(year, 12, 24): "Julafton",
        date(year, 12, 25): "Juldagen",
        date(year, 12, 26): "Annandag jul",
        date(year, 12, 31): "Nyårsafton",
    }
    return days


class Holidays:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._cache: dict[int, dict[date, str]] = {}

    def name(self, day: date) -> str | None:
        if not self.enabled:
            return None
        if day.year not in self._cache:
            self._cache[day.year] = swedish_holidays(day.year)
        return self._cache[day.year].get(day)


# ------------------------------------------------------------------ OB
def _clock(value: str) -> int:
    if value in ("24:00", "24"):
        return 1440
    h, m = value.split(":")
    return int(h) * 60 + int(m)


def _subtract(intervals: list[tuple[int, int]], taken: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out = intervals
    for ts, te in taken:
        nxt = []
        for s, e in out:
            if te <= s or ts >= e:
                nxt.append((s, e))
                continue
            if s < ts:
                nxt.append((s, ts))
            if te < e:
                nxt.append((te, e))
        out = nxt
    return out


def rule_applies(rule: dict, day: date, holidays: Holidays) -> bool:
    days = rule.get("days") or []
    if HOLIDAY in days and holidays.name(day):
        return True
    if holidays.name(day) and rule.get("not_holiday"):
        return False
    return day.weekday() in days


def ob_minutes(start: datetime, stop: datetime, rules: list[dict], holidays: Holidays) -> dict[str, int]:
    """Minuter inom varje OB-regel. Reglerna prioriteras i ordning – en minut räknas bara en gång.
    Väggklocka används (sommartidsbytet ignoreras)."""
    out: dict[str, int] = {}
    if stop <= start or not rules:
        return out
    day = start.date()
    while datetime.combine(day, datetime.min.time()) < stop:
        d0 = datetime.combine(day, datetime.min.time())
        seg_s = max(0, int((start - d0).total_seconds() // 60))
        seg_e = min(1440, int((stop - d0).total_seconds() // 60))
        if seg_e > seg_s:
            taken: list[tuple[int, int]] = []
            for rule in rules:
                if not rule_applies(rule, day, holidays):
                    continue
                rs, re_ = _clock(rule.get("start", "00:00")), _clock(rule.get("end", "24:00"))
                windows = [(rs, re_)] if rs < re_ else [(rs, 1440), (0, re_)]
                hits = []
                for ws, we in windows:
                    s, e = max(ws, seg_s), min(we, seg_e)
                    if e > s:
                        hits.append((s, e))
                hits = _subtract(hits, taken)
                mins = sum(e - s for s, e in hits)
                if mins:
                    name = rule.get("name") or "OB"
                    out[name] = out.get(name, 0) + mins
                taken.extend(hits)
        day += timedelta(days=1)
    return out


# ------------------------------------------------------------------ perioder
def week_range(year: int, week: int) -> tuple[date, date]:
    start = date.fromisocalendar(year, week, 1)
    return start, start + timedelta(days=6)


def month_range(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return start, nxt - timedelta(days=1)


def period_range(period: str) -> tuple[date, date, str]:
    """'week:2026-W50' | 'month:2026-12' | 'range:2026-12-01:2026-12-13' → (från, till, rubrik)."""
    kind, _, value = period.partition(":")
    if kind == "week":
        y, w = value.split("-W")
        a, b = week_range(int(y), int(w))
        return a, b, f"Vecka {int(w)} {y}"
    if kind == "month":
        y, m = value.split("-")
        a, b = month_range(int(y), int(m))
        return a, b, f"{MONTHS[int(m) - 1].capitalize()} {y}"
    if kind == "range":
        a_s, b_s = value.split(":")
        a, b = date.fromisoformat(a_s), date.fromisoformat(b_s)
        if b < a:
            a, b = b, a
        return a, b, f"{a.isoformat()} – {b.isoformat()}"
    raise ValueError(f"Okänd period: {period}")


def period_key(kind: str, day: date) -> str:
    if kind == "week":
        y, w, _ = day.isocalendar()
        return f"week:{y}-W{w:02d}"
    return f"month:{day.year}-{day.month:02d}"


def previous_period(kind: str, today: date) -> str:
    if kind == "week":
        return period_key("week", today - timedelta(days=7))
    first = today.replace(day=1)
    return period_key("month", first - timedelta(days=1))


# ------------------------------------------------------------------ sammanställning
def normal_minutes(day: date, settings: dict, holidays: Holidays, absence: str = "") -> int:
    if absence or holidays.name(day):
        return 0
    try:
        h = float((settings.get("normal_hours") or [8, 8, 8, 8, 8, 0, 0])[day.weekday()])
    except (TypeError, ValueError, IndexError):
        h = 0.0
    return int(round(h * 60))


def summarize(entries: list[dict], day_info: dict[str, dict], jobs: dict[int, dict], settings: dict,
              first: date, last: date, now: datetime, tz: ZoneInfo, job_filter: int | None = None,
              flex_entries: list[dict] | None = None, flex_info: dict[str, dict] | None = None) -> dict:
    """Sammanställer en period. entries: rader från databasen (id, job_id, start, stop, break_min)."""
    holidays = Holidays(bool(settings.get("holidays", True)))
    rules = settings.get("ob_rules") or []
    today = now.date()
    by_day: dict[date, list[dict]] = {}
    for e in entries:
        if job_filter and e.get("job_id") != job_filter:
            continue
        start = parse(e["start"])
        if not first <= start.date() <= last:
            continue
        by_day.setdefault(start.date(), []).append(e)

    days, tot_worked, tot_normal, tot_counted = [], 0, 0, 0
    ob_tot: dict[str, int] = {}
    per_job: dict[str, int] = {}
    absence_tot: dict[str, int] = {}
    day = first
    while day <= last:
        info = day_info.get(day.isoformat()) or {}
        absence = info.get("absence") or ""
        rows, worked, counted = [], 0, 0
        for e in sorted(by_day.get(day, []), key=lambda x: x["start"]):
            start = parse(e["start"])
            running = not e.get("stop")
            stop = now if running else parse(e["stop"])
            gross = minutes_between(start, stop, tz)
            brk = int(e.get("break_min") or 0)
            net = max(0, gross - brk)
            ob = ob_minutes(start, stop, rules, holidays)
            job = jobs.get(e.get("job_id")) or {}
            jname = job.get("name") or "Inget jobb"
            rows.append({
                "id": e["id"], "job_id": e.get("job_id"), "job": jname, "color": job.get("color") or "#8e8e93",
                "start": e["start"], "stop": e.get("stop"), "running": running,
                "break_min": brk, "gross_min": gross, "worked_min": net, "ob": ob,
            })
            worked += net
            if job.get("counts_normal", 1):
                counted += net
            per_job[jname] = per_job.get(jname, 0) + net
            for k, v in ob.items():
                ob_tot[k] = ob_tot.get(k, 0) + v
        normal = normal_minutes(day, settings, holidays, absence) if day <= today else 0
        if absence:
            absence_tot[absence] = absence_tot.get(absence, 0) + 1
        include = bool(rows) or bool(info.get("note")) or bool(absence) or normal > 0
        if include:
            days.append({
                "date": day.isoformat(), "weekday": WEEKDAYS[day.weekday()], "holiday": holidays.name(day),
                "absence": absence, "note": info.get("note") or "", "entries": rows,
                "worked_min": worked, "normal_min": normal, "diff_min": counted - normal if not job_filter else 0,
            })
        tot_worked += worked
        tot_counted += counted
        tot_normal += normal
        day += timedelta(days=1)

    result = {
        "from": first.isoformat(), "to": last.isoformat(), "days": days,
        "worked_min": tot_worked, "normal_min": tot_normal,
        "diff_min": (tot_counted - tot_normal) if not job_filter else None,
        "ob": ob_tot, "per_job": per_job, "absence": absence_tot,
        "workdays": sum(1 for d in days if d["entries"]),
        "flex_min": None,
    }
    if flex_entries is not None and not job_filter:
        result["flex_min"] = flex_balance(flex_entries, flex_info or {}, jobs, settings, min(last, today), now, tz)
    return result


def flex_balance(entries: list[dict], day_info: dict[str, dict], jobs: dict[int, dict], settings: dict,
                 until: date, now: datetime, tz: ZoneInfo) -> int:
    """Flexsaldo från startdatum (inställning) till och med 'until', plus ev. ingående saldo."""
    start_s = settings.get("flex_start") or ""
    try:
        first = date.fromisoformat(start_s)
    except ValueError:
        starts = [parse(e["start"]).date() for e in entries]
        first = min(starts) if starts else until
    if until < first:
        return int(round(float(settings.get("flex_initial_h") or 0) * 60))
    s = summarize(entries, day_info, jobs, settings, first, until, now, tz)
    return s["diff_min"] + int(round(float(settings.get("flex_initial_h") or 0) * 60))
