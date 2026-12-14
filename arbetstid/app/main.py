"""Webbserver (Ingress) för Arbetstid."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import os
from datetime import date

from aiohttp import web

from . import calc
from .db import Store
from .ha_client import HAClient
from .service import Service, ServiceError
from .settings import SettingsStore

VERSION = "0.2.0"
WEB_DIR = os.path.join(os.path.dirname(__file__), "web")
INGRESS_IPS = {"172.30.32.2", "127.0.0.1", "::1"}

_LOG = logging.getLogger("arbetstid")


@web.middleware
async def guard(request: web.Request, handler):
    if request.app["restrict"] and request.remote not in INGRESS_IPS:
        raise web.HTTPForbidden(text="Endast åtkomst via Home Assistant")
    try:
        resp = await handler(request)
    except ServiceError as err:
        resp = web.json_response({"error": str(err)}, status=400)
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


def _svc(request) -> Service:
    return request.app["service"]


async def _body(request) -> dict:
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        raise web.HTTPBadRequest(text="Ogiltig JSON")
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="Ogiltig JSON")
    return body


def _int(value) -> int | None:
    try:
        return int(value) if value not in (None, "", "0", 0) else None
    except (TypeError, ValueError):
        raise ServiceError("Ogiltigt id")


async def index(request):
    with open(os.path.join(WEB_DIR, "index.html"), encoding="utf-8") as fh:
        html = fh.read().replace("{{VERSION}}", VERSION)
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-cache"})


async def get_status(request):
    return web.json_response(_svc(request).status())


async def post_checkin(request):
    b = await _body(request)
    e = await _svc(request).check_in(_int(b.get("job_id")), b.get("at") or None)
    return web.json_response(e)


async def post_checkout(request):
    b = await _body(request)
    brk = b.get("break_min")
    e = await _svc(request).check_out(b.get("at") or None, int(brk) if brk not in (None, "") else None)
    return web.json_response(e)


async def post_break(request):
    b = await _body(request)
    return web.json_response(await _svc(request).add_break(b.get("minutes")))


async def post_switch(request):
    b = await _body(request)
    return web.json_response(await _svc(request).switch_job(_int(b.get("job_id"))))


async def post_select_job(request):
    b = await _body(request)
    await _svc(request).select_job(_int(b.get("job_id")), bool(b.get("update_running")))
    return web.json_response({"ok": True})


async def get_period(request):
    q = request.query
    summary, title = _svc(request).period_summary(q.get("period", ""), _int(q.get("job")))
    return web.json_response({**summary, "title": title})


async def get_report_pdf(request):
    q = request.query
    pdf, filename, _ = await asyncio.to_thread(_svc(request).report_pdf, q.get("period", ""), _int(q.get("job")))
    disp = "attachment" if q.get("download") else "inline"
    return web.Response(body=pdf, content_type="application/pdf",
                        headers={"Content-Disposition": f'{disp}; filename="{filename}"'})


async def post_mail(request):
    b = await _body(request)
    try:
        to = await _svc(request).mail_report(str(b.get("period") or ""), _int(b.get("job")), b.get("to") or None)
    except RuntimeError as err:
        return web.json_response({"error": str(err)}, status=502)
    return web.json_response({"ok": True, "to": to})


async def post_entry(request):
    return web.json_response(await _svc(request).save_entry(await _body(request)))


async def delete_entry(request):
    await _svc(request).delete_entry(int(request.match_info["id"]))
    return web.json_response({"ok": True})


async def post_day(request):
    b = await _body(request)
    return web.json_response(await _svc(request).save_day(str(b.get("day") or ""), b.get("note"), b.get("absence")))


async def get_settings(request):
    return web.json_response({"values": request.app["settings"].public(),
                              "absence_types": calc.ABSENCE_TYPES, "ha": request.app["ha"] is not None})


async def post_settings(request):
    errors = request.app["settings"].update(await _body(request))
    if errors:
        return web.json_response({"error": "; ".join(errors)}, status=400)
    _svc(request).changed.set()
    return web.json_response({"ok": True, "values": request.app["settings"].public()})


async def post_test_mail(request):
    svc = _svc(request)
    today = svc.now().date()
    try:
        to = await svc.mail_report(calc.period_key("week", today))
    except RuntimeError as err:
        return web.json_response({"error": str(err)}, status=502)
    return web.json_response({"ok": True, "to": to})


async def post_job(request):
    job = _svc(request).save_job(await _body(request))
    _svc(request).changed.set()
    return web.json_response(job)


async def delete_job(request):
    _svc(request).store.delete_job(int(request.match_info["id"]))
    _svc(request).changed.set()
    return web.json_response({"ok": True})


async def get_export_json(request):
    data = json.dumps(_svc(request).store.export_all(), ensure_ascii=False, indent=1)
    return web.Response(text=data, content_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="arbetstid-{date.today()}.json"'})


async def get_export_csv(request):
    svc = _svc(request)
    jobs = svc.jobs_map()
    days = {d["day"]: d for d in svc.store.export_all()["days"]}
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Datum", "Jobb", "Start", "Slut", "Rast (min)", "Arbetad tid (h)", "Frånvaro", "Beskrivning"])
    for e in svc.store.export_all()["entries"]:
        start = calc.parse(e["start"])
        stop = calc.parse(e["stop"]) if e["stop"] else None
        mins = calc.minutes_between(start, stop, svc.tz) - e["break_min"] if stop else 0
        d = days.get(start.date().isoformat()) or {}
        w.writerow([start.date().isoformat(), (jobs.get(e["job_id"]) or {}).get("name", ""),
                    start.strftime("%H:%M"), stop.strftime("%Y-%m-%d %H:%M") if stop else "",
                    e["break_min"], str(calc.hours(mins)).replace(".", ","),
                    calc.ABSENCE_TYPES.get(d.get("absence"), ""), d.get("note", "")])
    return web.Response(body=("﻿" + buf.getvalue()).encode("utf-8"), content_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="arbetstid-{date.today()}.csv"'})


async def on_startup(app):
    app["task"] = asyncio.create_task(app["service"].run())


async def on_cleanup(app):
    app["task"].cancel()
    if app["ha"]:
        await app["ha"].close()
    app["service"].store.close()


def create_app(data_dir: str | None = None) -> web.Application:
    data_dir = data_dir or os.environ.get("DATA_DIR", "/data")
    os.makedirs(data_dir, exist_ok=True)
    demo = os.environ.get("DEMO") == "1"
    store = Store(os.path.join(data_dir, "arbetstid.db"))
    settings = SettingsStore(os.path.join(data_dir, "settings.json"))
    if demo:
        from .demo import seed
        seed(store)
    ha = HAClient() if HAClient.available() and not demo else None
    service = Service(store, settings, ha, VERSION)

    app = web.Application(middlewares=[guard])
    app["restrict"] = bool(os.environ.get("SUPERVISOR_TOKEN")) and not demo
    app["ha"], app["settings"], app["service"] = ha, settings, service
    r = app.router
    r.add_get("/", index)
    r.add_get("/api/status", get_status)
    r.add_post("/api/checkin", post_checkin)
    r.add_post("/api/checkout", post_checkout)
    r.add_post("/api/break", post_break)
    r.add_post("/api/switch", post_switch)
    r.add_post("/api/select_job", post_select_job)
    r.add_get("/api/period", get_period)
    r.add_get("/api/report.pdf", get_report_pdf)
    r.add_post("/api/mail", post_mail)
    r.add_post("/api/entry", post_entry)
    r.add_delete("/api/entry/{id:\\d+}", delete_entry)
    r.add_post("/api/day", post_day)
    r.add_get("/api/settings", get_settings)
    r.add_post("/api/settings", post_settings)
    r.add_post("/api/test_mail", post_test_mail)
    r.add_post("/api/job", post_job)
    r.add_delete("/api/job/{id:\\d+}", delete_job)
    r.add_get("/api/export.json", get_export_json)
    r.add_get("/api/export.csv", get_export_csv)
    r.add_static("/static/", WEB_DIR)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


def main():
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    port = int(os.environ.get("PORT", "8099"))
    _LOG.info("Arbetstid %s startar på port %s", VERSION, port)
    web.run_app(create_app(), host="0.0.0.0", port=port, access_log=None, print=None)


if __name__ == "__main__":
    main()
