# Arbetstid

Stämpla in och ut, redigera tider i efterhand, skriv vad du gjort och skicka färdiga vecko- och månadsrapporter som PDF med mejl.

## Kom igång
1. Starta tillägget och öppna **Arbetstid** i sidomenyn.
2. Gå till **Inställningar → Jobb** och lägg upp dina jobb (etiketter). Varje jobb kan ha en förvald rast som dras av när du checkar ut.
3. Ställ in **normal arbetstid** per veckodag. Den används för över-/undertid och flexsaldo.
4. Fyll i **E-post** om du vill skicka rapporter.

## Idag
- Tryck på den stora knappen för att checka in och sedan ut.
- Valt jobb ligger kvar till nästa dag tills du väljer ett annat.
- Väljer du ett annat jobb medan du är incheckad kan du antingen byta nu (checka ut och in på det nya) eller ändra det pågående passet.
- **Ange annan tid** används om du glömde stämpla.
- Utcheckningen avrundas till närmaste kvart (16:07 → 16:00, 16:08 → 16:15). Du kan ändra eller stänga av det under *Inställningar → Normal arbetstid*. *Ange annan tid* avrundas inte.
- **Rast**: när du är incheckad finns knapparna 15/30/45 min och 1 tim. Tryck när rasten är *slut*, så räknas den bakåt (30 min kl. 12:00 = rast 11:30–12:00). Flera tryck läggs ihop. Har du registrerat en rast dras inte jobbets förvalda rast av vid utcheckningen.
- Beskrivningen sparas automatiskt. Frånvaro (semester, sjuk, VAB, ledig, komp) gör att dagen inte räknas med i normaltiden.

## Historik
- Bläddra per vecka eller månad. Tryck på en dag för att ändra beskrivning och frånvaro eller lägga till pass.
- Tryck på ett pass för att ändra start, slut, rast, jobb och dagens anteckning, eller ta bort det. Pass över midnatt fungerar.

## Beräkningar
- **Arbetad tid** = slut − start − rast. Sommartidsomställningen räknas med.
- **Normaltid** räknas bara för dagar fram till idag. Svenska helgdagar (även aftnar) och frånvarodagar har normaltid 0.
- **Flexsaldo** räknas från datumet du anger, annars från första passet, plus ett eventuellt ingående saldo. Jobb som inte "räknas mot normaltid" (till exempel ett extrajobb) påverkar inte flex.
- **OB** räknas per regel i ordning, och en minut räknas bara en gång. Dagtypen *helgdag* gäller röda dagar och aftnar. Rasten dras inte av från OB-tiden.

## E-post
Använd ett **app-specifikt lösenord**:
- **iCloud:** `smtp.mail.me.com`, port 587, STARTTLS. Användaren är din iCloud-adress. Skapa lösenordet på appleid.apple.com.
- **Gmail:** `smtp.gmail.com`, port 587, STARTTLS. Kräver tvåstegsverifiering och ett applösenord.
- **Outlook:** `smtp-mail.outlook.com`, port 587, STARTTLS.

Med **Automatiska rapporter** skickas förra veckan varje måndag och förra månaden den 1:a, vid vald tid.

## Home Assistant
Tillägget skapar sensorerna:
- `sensor.arbetstid_status` (Incheckad/Utcheckad, med attributen jobb och sedan)
- `sensor.arbetstid_idag`
- `sensor.arbetstid_vecka`
- `sensor.arbetstid_manad`
- `sensor.arbetstid_flex`

Sensorerna skapas om när tillägget startar. Efter en omstart av HA syns de igen inom en minut.

Du kan styra tillägget med händelsen `arbetstid`, till exempel från en knapp, en NFC-tagg eller en automation när du kommer till jobbet. Lägg ett steg av typen *händelse* i ett skript eller en automation:

```yaml
script:
  arbetstid_vaxla:
    alias: Stämpla in/ut
    sequence:
      - event: arbetstid
        event_data:
          action: vaxla      # checka_in | checka_ut | vaxla | byt_jobb | rast
          # jobb: Elfirman   # valfritt – vid checka_in och byt_jobb
          # minuter: 30      # vid rast – rasten som just tog slut
```

Skriptet kan sedan läggas som en knapp på instrumentpanelen eller köras av en NFC-tagg.

## Data
All historik ligger i `/data/arbetstid.db` (SQLite) och följer med i Home Assistants säkerhetskopior. Under **Inställningar → Data** kan du exportera allt som CSV eller JSON.
