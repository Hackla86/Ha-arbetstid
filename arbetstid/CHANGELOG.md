# Ändringslogg

## 0.2.0
- Utcheckning avrundas till närmaste kvart (kan ändras till 5/10/30 min eller stängas av under Inställningar → Normal arbetstid). "Ange annan tid" avrundas aldrig.
- Snabbknappar för rast (15/30/45 min, 1 tim) när du är incheckad. Tryck när rasten är slut, så räknas den bakåt från nu. Registrerad rast ersätter jobbets förvalda rast.
- Rast via HA-händelsen `arbetstid`: `action: rast`, `minuter: 30`.
- Anteckning för dagen går att skriva direkt när du ändrar ett pass, och i Historik visas "+ Lägg till anteckning" på dagar utan anteckning.

## 0.1.0
- Första versionen: in-/utcheckning, jobb som etiketter (valt jobb ligger kvar), redigering av pass, rast, beskrivning och frånvaro per dag.
- Historik per vecka/månad, normaltid, flexsaldo, OB-regler och svenska helgdagar.
- PDF-rapport för vecka/månad (med veckosummor), mejl via egen SMTP, automatiska rapporter.
- Sensorer i Home Assistant och styrning via händelsen `arbetstid`. Export som CSV/JSON.
