# Arbetstid – projektkontext

Home Assistant-tillägg (Python 3.12 + aiohttp, webbgränssnitt i ren JS via Ingress) för tidrapportering.
All text i GUI, PDF och loggar är på svenska. Byggt 2026-12-13, med inspiration från iOS-appen Tidrapport.

## Användarens önskemål
- Enkel in-/utcheckning. Tider ska kunna redigeras i efterhand. Historiken ska sparas länge (SQLite i /data).
- Vecko- och månadskalkyl skickas som **PDF-bilaga** via **egen SMTP**.
- Frivillig beskrivning per dag. Flera jobb som etiketter. Valt jobb följer med till nästa dag tills användaren byter.
- Raster läggs in manuellt, med förvald rast per jobb som fylls i vid utcheckning (bara om dagen saknar rast).
- Kalkylen innehåller timmar per dag och totalt, **övertid/flex** mot normaltid per veckodag och **OB-tillägg**. Ingen lön.

## Struktur
- `arbetstid/app/calc.py` – ren logik: tid (via UTC, sommartid), helgdagar, OB (regler i prioritetsordning), perioder, `summarize`, `flex_balance`.
- `arbetstid/app/db.py` – SQLite: jobs, entries (start/stop lokal tid "YYYY-MM-DDTHH:MM", stop NULL = pågår), days (note, absence), meta (current_job, sent_week/month).
- `arbetstid/app/service.py` – in/ut, byt jobb, redigering med överlappskontroll, status, rapporter, automatiska mejl, HA-sensorer och händelsen `arbetstid`.
- `arbetstid/app/report.py` – PDF (fpdf2, DejaVu i containern) och SMTP.
- `arbetstid/app/settings.py` – JSON-inställningar. Lösenordet maskeras i API:t.
- `arbetstid/app/web/` – GUI med flikarna Idag/Historik/Rapport/Inställningar. `#history` osv. öppnar en flik direkt.

## Arbetssätt
- Tester: `cd arbetstid && python -m pytest tests` (kräver aiohttp, tzdata, fpdf2, pytest).
- Demo: `DEMO=1 DATA_DIR=/tmp/x PORT=8098 python -m app.main` → http://127.0.0.1:8098 (exempeldata).
- Vid ändring: höj `version` i `arbetstid/config.yaml` **och** `VERSION` i `app/main.py`, uppdatera `CHANGELOG.md`.
- Publicering: GitHub-repot `Hackla86/Ha-arbetstid`. Git sparar token i KWallet (credential.helper libsecret, 2026-12-14). Användaren pushar själv, första gången med `env -u SSH_ASKPASS git push origin main`
  (KWallet/ksshaskpass svarar annars med en gammal token). Token skrivs aldrig i chatten eller i filer.

## Status
- 2026-12-13: 0.1.0 pushad till GitHub. Användaren installerar i HA.
- E-post: iCloud fungerade inte för användaren, så hen bytte till Gmail (smtp.gmail.com:587 STARTTLS + applösenord).
  Testmejlet är ännu inte bekräftat, och inte heller sensorerna/händelsen mot riktig HA.
- 2026-12-14: 0.2.0 – avrundning vid utcheckning (`round_min`, standard 15, 0 = av; gäller inte "annan tid" eller jobbyte),
  rastknappar 15/30/45/60 som räknas bakåt från nu (`add_break`, `/api/break`, HA `action: rast`), anteckning i passdialogen.
  Rasten sparas fortfarande bara som minuter per pass (inga rastintervall i databasen).

## Idéer / nästa steg (inte beställt)
- Påminnelse via HA-notis om man glömt checka ut eller in.
- Automatisk in-/utcheckning via zon (person-entitet) eller NFC.
- Lön/timlön per jobb, avrundning av tider, veckosummering i mejltexten.
