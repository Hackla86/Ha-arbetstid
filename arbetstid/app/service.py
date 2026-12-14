"""Kärnan: in-/utcheckning, redigering, rapporter, schemalagda mejl och koppling mot Home Assistant."""
from __future__ import annotations

import asyncio
import logging
import os
from collections import deque
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import calc
from .db import DBError, Store
from .report import build_pdf, mail_text, send_mail
from .settings import SettingsStore

_LOG = logging.getLogger(__name__)
EVENT_TYPE = "arbetstid"


class ServiceError(Exception):
    pass


def _tz() -> ZoneInfo:
    try:
        return ZoneInfo(os.environ.get("TZ") or "Europe/Stockholm")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("Europe/Stockholm")


class Service:
    def __init__(self, store: Store, settings: SettingsStore, ha=None, version: str = ""):
        self.store, self.settings, self.ha, self.version = store, settings, ha, version
        self.tz = _tz()
        self.lock = asyncio.Lock()
        self.log: deque = deque(maxlen=100)
        self.changed = asyncio.Event()

    # -------------------------------------------------------------- hjälp
    def now(self) -> datetime:
        return datetime.now(self.tz).replace(tzinfo=None, second=0, microsecond=0)

    def add_log(self, text: str, level: str = "info") -> None:
        self.log.append({"ts": datetime.now(self.tz).isoformat(timespec="seconds"), "text": text, "level": level})
        getattr(_LOG, "warning" if level in ("warning", "error") else "info")(text)

    def jobs_map(self) -> dict[int, dict]:
        return {j["id"]: j for j in self.store.jobs()}

    def current_job_id(self) -> int | None:
        raw = self.store.meta("current_job")
        jid = int(raw) if raw and raw.isdigit() else None
        job = self.store.job(jid) if jid else None
        if job and not job["archived"]:
            return jid
        active = self.store.jobs(include_archived=False)
        return active[0]["id"] if active else None

    def _parse_time(self, value, field: str) -> datetime:
        try:
            return calc.parse(str(value))
        except (TypeError, ValueError):
            raise ServiceError(f"Ogiltig tid för {field}")

    def _check_overlap(self, start: datetime, stop: datetime | None, ignore_id: int | None = None) -> None:
        stop = stop or self.now()
        lo, hi = start.date() - timedelta(days=2), stop.date() + timedelta(days=1)
        for e in self.store.entries_between(lo, hi):
            if e["id"] == ignore_id:
                continue
            es = calc.parse(e["start"])
            ee = calc.parse(e["stop"]) if e["stop"] else self.now()
            if start < ee and es < stop:
                raise ServiceError(f"Tiden överlappar ett annat pass ({es:%Y-%m-%d %H:%M}–{ee:%H:%M})")

    def _default_break(self, job_id: int | None, day: date, ignore_id: int | None = None) -> int:
        """Jobbets förvalda rast – bara om dagen inte redan har en rast."""
        job = self.store.job(job_id) if job_id else None
        if not job or not job["break_min"]:
            return 0
        same_day = [e for e in self.store.entries_between(day, day) if e["id"] != ignore_id]
        return 0 if any(e["break_min"] for e in same_day) else int(job["break_min"])

    # -------------------------------------------------------------- in/ut
    async def check_in(self, job_id: int | None = None, at: str | None = None, source: str = "") -> dict:
        async with self.lock:
            if self.store.running():
                raise ServiceError("Du är redan incheckad")
            job_id = job_id or self.current_job_id()
            if job_id and not self.store.job(job_id):
                raise ServiceError("Jobbet finns inte")
            start = self._parse_time(at, "start") if at else self.now()
            if not at:
                # Föregående pass kan ha avrundats uppåt förbi "nu" – fortsätt i så fall där
                last = self.store.last_stopped()
                if last and start < calc.parse(last["stop"]) <= start + timedelta(minutes=30):
                    start = calc.parse(last["stop"])
            elif start > self.now() + timedelta(minutes=1):
                raise ServiceError("Starttiden ligger i framtiden")
            self._check_overlap(start, None)
            entry = self.store.add_entry(job_id, calc.fmt(start), None, 0)
            if job_id:
                self.store.set_meta("current_job", str(job_id))
            job = self.store.job(job_id) if job_id else None
            self.add_log(f"Incheckad {start:%H:%M}" + (f" – {job['name']}" if job else "") + (f" ({source})" if source else ""))
        self.changed.set()
        return entry

    def round_step(self) -> int:
        try:
            return max(0, int(self.settings["round_min"] or 0))
        except (TypeError, ValueError):
            return 0

    async def check_out(self, at: str | None = None, break_min: int | None = None, source: str = "",
                        rounding: bool = True) -> dict:
        async with self.lock:
            run = self.store.running()
            if not run:
                raise ServiceError("Du är inte incheckad")
            stop = self._parse_time(at, "slut") if at else self.now()
            start = calc.parse(run["start"])
            if stop <= start:
                raise ServiceError("Sluttiden måste vara efter starttiden")
            if not at and rounding and self.round_step():
                rounded = calc.round_time(stop, self.round_step())
                if rounded > start:
                    stop = rounded
            if break_min is not None:
                brk = int(break_min)
            elif run["break_min"]:
                brk = int(run["break_min"])  # rast registrerad under passet
            else:
                brk = self._default_break(run["job_id"], start.date(), run["id"])
            brk = max(0, min(brk, calc.minutes_between(start, stop, self.tz)))
            entry = self.store.update_entry(run["id"], stop=calc.fmt(stop), break_min=brk)
            worked = calc.minutes_between(start, stop, self.tz) - brk
            self.add_log(f"Utcheckad {stop:%H:%M} – {calc.hm(worked)} h" + (f", rast {brk} min" if brk else "")
                         + (f" ({source})" if source else ""))
        self.changed.set()
        return entry

    async def switch_job(self, job_id: int, source: str = "") -> dict:
        """Byter jobb: checkar ut från pågående pass och in på det nya (eller väljer bara jobbet)."""
        if not self.store.job(job_id):
            raise ServiceError("Jobbet finns inte")
        run = self.store.running()
        if not run:
            await self.select_job(job_id)
            return {"selected": job_id}
        if run["job_id"] == job_id:
            return {"selected": job_id}
        await self.check_out(source=source, rounding=False)
        return await self.check_in(job_id, source=source)

    async def add_break(self, minutes: int, source: str = "") -> dict:
        """Registrerar en rast som just tagit slut: de senaste `minutes` minuterna fram till nu."""
        try:
            minutes = int(minutes)
        except (TypeError, ValueError):
            raise ServiceError("Ogiltig rast")
        if not 1 <= minutes <= 600:
            raise ServiceError("Ogiltig rast")
        async with self.lock:
            run = self.store.running()
            if not run:
                raise ServiceError("Du är inte incheckad")
            now = self.now()
            start = calc.parse(run["start"])
            b_start = now - timedelta(minutes=minutes)
            if b_start < start:
                raise ServiceError(f"Rasten skulle börja {b_start:%H:%M}, före passets start {start:%H:%M}")
            total = int(run["break_min"] or 0) + minutes
            if total > calc.minutes_between(start, now, self.tz):
                raise ServiceError("Rasten blir längre än passet")
            entry = self.store.update_entry(run["id"], break_min=total)
            self.add_log(f"Rast {minutes} min ({b_start:%H:%M}–{now:%H:%M})" + (f", totalt {total} min" if total != minutes else "")
                         + (f" ({source})" if source else ""))
        self.changed.set()
        return {**entry, "break_from": calc.fmt(b_start), "break_to": calc.fmt(now), "added_min": minutes}

    async def select_job(self, job_id: int, update_running: bool = False) -> None:
        async with self.lock:
            job = self.store.job(job_id)
            if not job:
                raise ServiceError("Jobbet finns inte")
            self.store.set_meta("current_job", str(job_id))
            run = self.store.running()
            if update_running and run:
                self.store.update_entry(run["id"], job_id=job_id)
        self.changed.set()

    # -------------------------------------------------------------- redigering
    async def save_entry(self, data: dict) -> dict:
        async with self.lock:
            entry_id = data.get("id")
            old = self.store.entry(int(entry_id)) if entry_id else None
            if entry_id and not old:
                raise ServiceError("Passet finns inte")
            start = self._parse_time(data.get("start"), "start")
            stop_raw = data.get("stop")
            stop = self._parse_time(stop_raw, "slut") if stop_raw else None
            if stop is None and not (old and old["stop"] is None):
                if self.store.running():
                    raise ServiceError("Ange sluttid – det finns redan ett pågående pass")
            if stop is not None and stop <= start:
                raise ServiceError("Sluttiden måste vara efter starttiden")
            if stop is not None and calc.minutes_between(start, stop, self.tz) > 48 * 60:
                raise ServiceError("Ett pass kan inte vara längre än 48 timmar")
            if start > self.now() + timedelta(minutes=1):
                raise ServiceError("Starttiden ligger i framtiden")
            self._check_overlap(start, stop, int(entry_id) if entry_id else None)
            job_id = int(data["job_id"]) if data.get("job_id") else None
            if job_id and not self.store.job(job_id):
                raise ServiceError("Jobbet finns inte")
            try:
                brk = max(0, int(data.get("break_min") or 0))
            except (TypeError, ValueError):
                raise ServiceError("Ogiltig rast")
            if stop is not None and brk > calc.minutes_between(start, stop, self.tz):
                raise ServiceError("Rasten är längre än passet")
            fields = dict(job_id=job_id, start=calc.fmt(start), stop=calc.fmt(stop) if stop else None, break_min=brk)
            if old:
                entry = self.store.update_entry(old["id"], **fields)
                self.add_log(f"Pass {start:%Y-%m-%d} ändrat")
            else:
                entry = self.store.add_entry(**fields)
                self.add_log(f"Pass {start:%Y-%m-%d} tillagt")
        self.changed.set()
        return entry

    async def delete_entry(self, entry_id: int) -> None:
        async with self.lock:
            e = self.store.entry(entry_id)
            if not e:
                raise ServiceError("Passet finns inte")
            self.store.delete_entry(entry_id)
            self.add_log(f"Pass {e['start'][:10]} borttaget")
        self.changed.set()

    async def save_day(self, day: str, note=None, absence=None) -> dict:
        try:
            date.fromisoformat(day)
        except (TypeError, ValueError):
            raise ServiceError("Ogiltigt datum")
        if absence is not None and absence not in ("", *calc.ABSENCE_TYPES):
            raise ServiceError("Okänd frånvarotyp")
        async with self.lock:
            out = self.store.save_day(day, note, absence)
        self.changed.set()
        return out

    def save_job(self, data: dict) -> dict:
        try:
            return self.store.save_job(data)
        except DBError as err:
            raise ServiceError(str(err))

    # -------------------------------------------------------------- sammanställning
    def summary(self, first: date, last: date, job_id: int | None = None, with_flex: bool = True) -> dict:
        now = self.now()
        jobs = self.jobs_map()
        entries = self.store.entries_between(first, last)
        info = self.store.day_info(first, last)
        s = self.settings.values
        flex_entries = flex_info = None
        if with_flex and not job_id:
            fs = s.get("flex_start")
            try:
                flex_first = date.fromisoformat(fs) if fs else None
            except ValueError:
                flex_first = None
            if flex_first is None:
                cands = [d for d in (self.store.first_entry_day(), self.store.first_day_info()) if d]
                flex_first = min(cands) if cands else first
            until = min(last, now.date())
            flex_entries = self.store.entries_between(flex_first, until)
            flex_info = self.store.day_info(flex_first, until)
            s = {**s, "flex_start": flex_first.isoformat()}
        return calc.summarize(entries, info, jobs, s, first, last, now, self.tz, job_id,
                              flex_entries, flex_info)

    def period_summary(self, period: str, job_id: int | None = None) -> tuple[dict, str]:
        try:
            first, last, title = calc.period_range(period)
        except (ValueError, IndexError):
            raise ServiceError("Ogiltig period")
        if (last - first).days > 400:
            raise ServiceError("Perioden är för lång (max ett år)")
        return self.summary(first, last, job_id), title

    def status(self) -> dict:
        now = self.now()
        today = now.date()
        run = self.store.running()
        jobs = self.jobs_map()
        wk_first = today - timedelta(days=today.weekday())
        week = self.summary(wk_first, wk_first + timedelta(days=6))
        day = next((d for d in week["days"] if d["date"] == today.isoformat()), None)
        month = self.summary(today.replace(day=1), calc.month_range(today.year, today.month)[1], with_flex=False)
        warn = None
        if run:
            mins = calc.minutes_between(calc.parse(run["start"]), now, self.tz)
            limit = float(self.settings["long_shift_warn_h"] or 0) * 60
            if limit and mins > limit:
                warn = f"Du har varit incheckad i {calc.hm(mins)} h – glömde du checka ut?"
        info = self.store.day_info(today, today).get(today.isoformat()) or {}
        cur = self.current_job_id()
        return {
            "now": calc.fmt(now), "today": today.isoformat(), "version": self.version,
            "running": ({**run, "job": (jobs.get(run["job_id"]) or {}).get("name")} if run else None),
            "current_job": cur,
            "jobs": self.store.jobs(),
            "today_summary": day or {"date": today.isoformat(), "entries": [], "worked_min": 0,
                                     "normal_min": 0, "diff_min": 0},
            "today_note": info.get("note") or "", "today_absence": info.get("absence") or "",
            "week_min": week["worked_min"], "week_normal_min": week["normal_min"], "week_diff_min": week["diff_min"],
            "month_min": month["worked_min"], "flex_min": week["flex_min"],
            "holiday": calc.Holidays(bool(self.settings["holidays"])).name(today),
            "warning": warn, "log": list(self.log)[-30:],
            "round_min": self.round_step(),
            "mail_ready": bool(self.settings["smtp_host"] and self.settings.mail_recipients()),
        }

    # -------------------------------------------------------------- rapporter
    def report_pdf(self, period: str, job_id: int | None = None) -> tuple[bytes, str, dict]:
        summary, title = self.period_summary(period, job_id)
        job = self.store.job(job_id) if job_id else None
        pdf = build_pdf(summary, title, self.settings["mail_name"], job["name"] if job else "")
        safe = title.lower().replace(" ", "-").replace("–", "-").replace("å", "a").replace("ä", "a").replace("ö", "o")
        return pdf, f"arbetstid-{safe}.pdf", summary

    async def mail_report(self, period: str, job_id: int | None = None, to: str | None = None) -> str:
        pdf, filename, summary = self.report_pdf(period, job_id)
        _, _, title = calc.period_range(period)
        recipients = [m.strip() for m in (to or "").replace(";", ",").split(",") if m.strip()] \
            or self.settings.mail_recipients()
        person = self.settings["mail_name"]
        subject = f"Arbetstid {title}" + (f" – {person}" if person else "")
        await send_mail(self.settings.values, recipients, subject, mail_text(summary, title, person), pdf, filename)
        self.add_log(f"Rapport {title} skickad till {', '.join(recipients)}")
        return ", ".join(recipients)

    async def _auto_reports(self) -> None:
        s = self.settings.values
        if not (s["auto_week"] or s["auto_month"]):
            return
        now = self.now()
        hh, mm = (int(x) for x in s["auto_time"].split(":"))
        if (now.hour, now.minute) < (hh, mm):
            return
        jobs = [("week", now.weekday() == 0 and s["auto_week"]), ("month", now.day == 1 and s["auto_month"])]
        for kind, due in jobs:
            if not due:
                continue
            period = calc.previous_period(kind, now.date())
            key = f"sent_{kind}"
            if self.store.meta(key) == period:
                continue
            fail_key = f"fail_{kind}"
            last_fail = self.store.meta(fail_key)
            if last_fail and (datetime.fromisoformat(last_fail) > now - timedelta(hours=1)):
                continue
            try:
                await self.mail_report(period, int(s["auto_job"]) or None)
                self.store.set_meta(key, period)
                self.store.set_meta(fail_key, None)
            except Exception as err:  # noqa: BLE001
                self.store.set_meta(fail_key, now.isoformat())
                self.add_log(f"Automatisk rapport misslyckades: {err}", "error")

    # -------------------------------------------------------------- Home Assistant
    async def publish_sensors(self) -> None:
        if not self.ha or not self.settings["ha_sensors"]:
            return
        st = self.status()
        run = st["running"]
        today = st["today_summary"]
        sensors = [
            ("sensor.arbetstid_status", "Incheckad" if run else "Utcheckad",
             {"friendly_name": "Arbetstid status", "icon": "mdi:briefcase-clock" if run else "mdi:briefcase-outline",
              "jobb": run["job"] if run else (self.store.job(st["current_job"]) or {}).get("name") if st["current_job"] else None,
              "sedan": run["start"] if run else None}),
            ("sensor.arbetstid_idag", calc.hours(today["worked_min"]),
             {"friendly_name": "Arbetstid idag", "unit_of_measurement": "h", "icon": "mdi:clock-outline",
              "state_class": "measurement", "tid": calc.hm(today["worked_min"])}),
            ("sensor.arbetstid_vecka", calc.hours(st["week_min"]),
             {"friendly_name": "Arbetstid denna vecka", "unit_of_measurement": "h", "icon": "mdi:calendar-week",
              "tid": calc.hm(st["week_min"]), "normaltid": calc.hm(st["week_normal_min"])}),
            ("sensor.arbetstid_manad", calc.hours(st["month_min"]),
             {"friendly_name": "Arbetstid denna månad", "unit_of_measurement": "h", "icon": "mdi:calendar-month",
              "tid": calc.hm(st["month_min"])}),
        ]
        if st["flex_min"] is not None:
            sensors.append(("sensor.arbetstid_flex", calc.hours(st["flex_min"]),
                            {"friendly_name": "Arbetstid flexsaldo", "unit_of_measurement": "h",
                             "icon": "mdi:scale-balance", "tid": calc.hm(st["flex_min"], sign=True)}))
        for eid, state, attrs in sensors:
            try:
                await self.ha.set_state(eid, state, attrs)
            except Exception as err:  # noqa: BLE001
                _LOG.debug("Kunde inte uppdatera %s: %s", eid, err)
                return

    async def handle_event(self, data: dict) -> None:
        """Händelse 'arbetstid' från HA: {action: checka_in|checka_ut|vaxla|byt_jobb|rast, jobb: namn, minuter: 30}."""
        action = str(data.get("action") or "").lower().replace("-", "_")
        name = str(data.get("jobb") or data.get("job") or "").strip()
        job = self.store.job_by_name(name) if name else None
        if name and not job:
            self.add_log(f"Händelse från HA: okänt jobb '{name}'", "warning")
            return
        try:
            if action in ("checka_in", "in", "check_in"):
                await self.check_in(job["id"] if job else None, source="Home Assistant")
            elif action in ("checka_ut", "ut", "check_out"):
                await self.check_out(source="Home Assistant")
            elif action in ("vaxla", "toggle"):
                if self.store.running():
                    await self.check_out(source="Home Assistant")
                else:
                    await self.check_in(job["id"] if job else None, source="Home Assistant")
            elif action in ("rast", "break"):
                await self.add_break(data.get("minuter") or data.get("minutes") or 30, source="Home Assistant")
            elif action in ("byt_jobb", "switch") and job:
                await self.switch_job(job["id"], source="Home Assistant")
            else:
                self.add_log(f"Händelse från HA: okänd åtgärd '{action}'", "warning")
        except ServiceError as err:
            self.add_log(f"Händelse från HA: {err}", "warning")

    async def _listen_events(self) -> None:
        while True:
            try:
                await self.ha.subscribe_events(EVENT_TYPE, self.handle_event)
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                _LOG.debug("Händelselyssnaren avbröts: %s", err)
            await asyncio.sleep(30)

    async def run(self) -> None:
        if self.ha:
            asyncio.create_task(self._listen_events())
            try:
                cfg = await self.ha.get_config()
                if cfg.get("time_zone") and not os.environ.get("TZ"):
                    self.tz = ZoneInfo(cfg["time_zone"])
            except Exception:  # noqa: BLE001
                pass
        while True:
            try:
                await self._auto_reports()
                await self.publish_sensors()
            except Exception:  # noqa: BLE001 – loopen får aldrig dö
                _LOG.exception("Fel i bakgrundsloopen")
            self.changed.clear()
            try:
                await asyncio.wait_for(self.changed.wait(), timeout=60)
            except asyncio.TimeoutError:
                pass
