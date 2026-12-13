"""PDF-rapport och mejl för en period."""
from __future__ import annotations

import asyncio
import os
import smtplib
import ssl
from datetime import date, datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from fpdf import FPDF
from fpdf.fonts import FontFace

from .calc import ABSENCE_TYPES, WEEKDAYS_SHORT, hm, parse

# (vanligt, fet) – DejaVu installeras i tillägget, övriga är reserv vid utveckling
FONT_CANDIDATES = [
    ("/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/TTF/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf", "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/google-noto/NotoSans-Regular.ttf", "/usr/share/fonts/google-noto/NotoSans-Bold.ttf"),
]
_LATIN1 = str.maketrans({"–": "-", "—": "-", "−": "-", "…": "...", "•": "*", "’": "'", "“": '"', "”": '"'})


def _font_paths() -> tuple[str, str] | None:
    return next(((r, b) for r, b in FONT_CANDIDATES if os.path.exists(r) and os.path.exists(b)), None)


class _PDF(FPDF):
    def __init__(self, title: str, subtitle: str):
        super().__init__(orientation="L", unit="mm", format="A4")
        self.title_text, self.subtitle = title, subtitle
        fonts = _font_paths()
        if fonts:
            self.add_font("Sans", "", fonts[0])
            self.add_font("Sans", "B", fonts[1])
            self.family, self.unicode = "Sans", True
        else:
            self.family, self.unicode = "Helvetica", False
        self.set_auto_page_break(True, margin=14)
        self.set_margins(12, 12, 12)
        self.alias_nb_pages()

    def t(self, text) -> str:
        text = "" if text is None else str(text)
        if self.unicode:
            return text
        return text.translate(_LATIN1).encode("latin-1", "replace").decode("latin-1")

    def footer(self):
        self.set_y(-10)
        self.set_font(self.family, "", 8)
        self.set_text_color(130)
        self.cell(0, 5, self.t(f"{self.title_text} · sida {self.page_no()}/{{nb}}"), align="R")
        self.set_text_color(0)


def _day_label(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{WEEKDAYS_SHORT[d.weekday()]} {d.day}/{d.month}"


def _clock(value: str | None) -> str:
    return parse(value).strftime("%H:%M") if value else ""


def _stop_label(start: str, stop: str | None, running: bool) -> str:
    if running or not stop:
        return "pågår"
    a, b = parse(start), parse(stop)
    extra = f" (+{(b.date() - a.date()).days})" if b.date() != a.date() else ""
    return b.strftime("%H:%M") + extra


def build_pdf(summary: dict, title: str, person: str = "", job_name: str = "") -> bytes:
    sub = " · ".join(x for x in (person, job_name or "Alla jobb", f"{summary['from']} – {summary['to']}") if x)
    pdf = _PDF(title, sub)
    pdf.add_page()
    f = pdf.family
    pdf.set_font(f, "B", 18)
    pdf.cell(0, 9, pdf.t(f"Arbetstid – {title}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(f, "", 10)
    pdf.set_text_color(90)
    pdf.cell(0, 6, pdf.t(sub), new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0)
    pdf.ln(3)

    # Sammanfattning
    rows = [("Arbetad tid", hm(summary["worked_min"]) + " h"),
            ("Arbetsdagar", str(summary["workdays"]))]
    if summary.get("diff_min") is not None:
        rows += [("Normaltid", hm(summary["normal_min"]) + " h"),
                 ("Över-/undertid", hm(summary["diff_min"], sign=True) + " h")]
    if summary.get("flex_min") is not None:
        rows.append(("Flexsaldo", hm(summary["flex_min"], sign=True) + " h"))
    for k, v in sorted(summary.get("ob", {}).items()):
        rows.append((k, hm(v) + " h"))
    for k, v in sorted(summary.get("absence", {}).items()):
        rows.append((ABSENCE_TYPES.get(k, k), f"{v} dag" + ("ar" if v != 1 else "")))
    if len(summary.get("per_job", {})) > 1:
        for k, v in sorted(summary["per_job"].items()):
            rows.append((f"Jobb: {k}", hm(v) + " h"))

    head = FontFace(emphasis="BOLD", fill_color=(235, 238, 243))
    pdf.set_font(f, "", 10)
    with pdf.table(col_widths=(60, 40), width=100, align="LEFT", first_row_as_headings=False,
                   line_height=6, borders_layout="HORIZONTAL_LINES") as table:
        for k, v in rows:
            r = table.row()
            r.cell(pdf.t(k), style=FontFace(emphasis="BOLD"))
            r.cell(pdf.t(v), align="RIGHT")
    pdf.ln(5)

    # Dagar
    pdf.set_font(f, "", 9)
    ob_names = sorted(summary.get("ob", {}).keys())
    with pdf.table(col_widths=(22, 34, 15, 19, 13, 15, 28, 127), headings_style=head, line_height=5.2,
                   text_align=("LEFT", "LEFT", "CENTER", "CENTER", "RIGHT", "RIGHT", "LEFT", "LEFT"),
                   borders_layout="HORIZONTAL_LINES", repeat_headings=1) as table:
        h = table.row()
        for c in ("Datum", "Jobb", "Start", "Slut", "Rast", "Tid", "OB", "Beskrivning"):
            h.cell(pdf.t(c))
        multi_week = (date.fromisoformat(summary["to"]) - date.fromisoformat(summary["from"])).days > 7
        week_tot: dict[int, list[int]] = {}
        for d in summary["days"]:
            wk = date.fromisoformat(d["date"]).isocalendar()[1]
            week_tot.setdefault(wk, [0, 0])
            week_tot[wk][0] += d["worked_min"]
            week_tot[wk][1] += d["normal_min"]
        last_day = {date.fromisoformat(d["date"]).isocalendar()[1]: d["date"] for d in summary["days"]}
        bold = FontFace(emphasis="BOLD", fill_color=(246, 247, 250))

        def week_row(wk: int) -> None:
            if not multi_week:
                return
            worked, normal = week_tot[wk]
            r = table.row(style=bold)
            r.cell(pdf.t(f"Vecka {wk}"), colspan=5)
            r.cell(pdf.t(hm(worked)))
            r.cell(pdf.t(f"normaltid {hm(normal)}" if normal else ""), colspan=2)

        for d in summary["days"]:
            wk = date.fromisoformat(d["date"]).isocalendar()[1]
            label = _day_label(d["date"])
            if d.get("holiday"):
                label += "*"
            entries = d["entries"]
            note = d.get("note") or ""
            if not entries:
                if not (d.get("absence") or note or d.get("normal_min")):
                    continue
                r = table.row()
                r.cell(pdf.t(label))
                r.cell(pdf.t(ABSENCE_TYPES.get(d.get("absence"), d.get("absence")) or "–"))
                for _ in range(5):
                    r.cell("")
                r.cell(pdf.t(note))
                if last_day[wk] == d["date"]:
                    week_row(wk)
                continue
            for i, e in enumerate(entries):
                r = table.row()
                r.cell(pdf.t(label if i == 0 else ""))
                r.cell(pdf.t(e["job"]))
                r.cell(_clock(e["start"]))
                r.cell(pdf.t(_stop_label(e["start"], e["stop"], e["running"])))
                r.cell(pdf.t(f"{e['break_min']} min" if e["break_min"] else ""))
                r.cell(pdf.t(hm(e["worked_min"])))
                r.cell(pdf.t(", ".join(f"{k.replace('OB ', '')} {hm(v)}" for k, v in sorted(e["ob"].items()))
                             if ob_names else ""))
                r.cell(pdf.t(note if i == 0 else ""))
            if last_day[wk] == d["date"]:
                week_row(wk)
    if any(d.get("holiday") for d in summary["days"]):
        pdf.ln(2)
        pdf.set_font(f, "", 8)
        pdf.set_text_color(110)
        pdf.cell(0, 4, pdf.t("* helgdag"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0)
    pdf.ln(2)
    pdf.set_font(f, "", 8)
    pdf.set_text_color(110)
    pdf.cell(0, 4, pdf.t(f"Skapad {datetime.now().strftime('%Y-%m-%d %H:%M')} av Arbetstid i Home Assistant"))
    return bytes(pdf.output())


def mail_text(summary: dict, title: str, person: str = "") -> str:
    lines = [f"Arbetstid – {title}" + (f" ({person})" if person else ""), "",
             f"Arbetad tid: {hm(summary['worked_min'])} h ({summary['workdays']} arbetsdagar)"]
    if summary.get("diff_min") is not None:
        lines.append(f"Normaltid: {hm(summary['normal_min'])} h")
        lines.append(f"Över-/undertid: {hm(summary['diff_min'], sign=True)} h")
    if summary.get("flex_min") is not None:
        lines.append(f"Flexsaldo: {hm(summary['flex_min'], sign=True)} h")
    for k, v in sorted(summary.get("ob", {}).items()):
        lines.append(f"{k}: {hm(v)} h")
    lines += ["", "Hela rapporten finns i bifogad PDF."]
    return "\n".join(lines)


def _send_sync(settings: dict, recipients: list[str], subject: str, body: str,
               attachment: bytes | None, filename: str) -> None:
    host = settings.get("smtp_host")
    if not host:
        raise RuntimeError("Ingen e-postserver (SMTP) är inställd")
    if not recipients:
        raise RuntimeError("Ingen mottagare är inställd")
    sender = settings.get("mail_from") or settings.get("smtp_user")
    if not sender:
        raise RuntimeError("Ingen avsändaradress är inställd")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr(("Arbetstid", sender))
    msg["To"] = ", ".join(recipients)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    msg.set_content(body)
    if attachment:
        msg.add_attachment(attachment, maintype="application", subtype="pdf", filename=filename)
    port = int(settings.get("smtp_port") or 587)
    security = settings.get("smtp_security") or "starttls"
    ctx = ssl.create_default_context()
    if security == "ssl":
        server = smtplib.SMTP_SSL(host, port, context=ctx, timeout=30)
    else:
        server = smtplib.SMTP(host, port, timeout=30)
    try:
        server.ehlo()
        if security == "starttls":
            server.starttls(context=ctx)
            server.ehlo()
        if settings.get("smtp_user"):
            server.login(settings["smtp_user"], settings.get("smtp_password") or "")
        server.send_message(msg)
    finally:
        try:
            server.quit()
        except smtplib.SMTPException:
            pass


async def send_mail(settings: dict, recipients: list[str], subject: str, body: str,
                    attachment: bytes | None = None, filename: str = "arbetstid.pdf") -> None:
    try:
        await asyncio.to_thread(_send_sync, settings, recipients, subject, body, attachment, filename)
    except smtplib.SMTPAuthenticationError as err:
        raise RuntimeError("Inloggningen till e-postservern misslyckades – kontrollera användare och "
                           "lösenord (Gmail/iCloud kräver ett app-specifikt lösenord)") from err
    except (smtplib.SMTPException, OSError) as err:
        raise RuntimeError(f"Kunde inte skicka mejl: {err}") from err
