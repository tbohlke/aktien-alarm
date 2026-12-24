# Aktien-Preisalarm – Anleitung (Version 0.5, läuft in der Cloud)

> **Keine Anlageberatung.** Die vorgeschlagenen Grenzen sind einfache technische Faustregeln und können danebenliegen. Kaufen und verkaufen tust du selbst.

## Was die App macht
1. Holt kostenlos Tageskurse eines Jahres (Yahoo Finance) und aktuelle Schlagzeilen (Google News).
2. Berechnet für jede Aktie Preisgrenzen. In Push, Tagesüberblick und Bericht heißen sie überall gleich:
   - **Kaufen unter**: die nächste Unterstützung unter dem Kurs, also das 20-Tage-Tief oder die 50-Tage-Linie, mindestens 1 ATR entfernt
   - **Kaufen bei Ausbruch über**: das 60-Tage-Hoch plus etwas Puffer (nur im Aufwärtstrend)
   - **Verkaufen (Ziel) über**: das Kursziel für Aktien im Depot
   - **Stop-Loss unter**: die Verlustbremse für Aktien im Depot. Sie wird nachgezogen (siehe unten).
   - Dazu Trend (50- und 200-Tage-Linie) und RSI als Hinweis
   Die Liste ist in zwei Bereiche geteilt. **Im Depot** stehen die Aktien mit Einstandspreis, für sie gibt es „Verkaufen (Ziel) über“ und „Stop-Loss unter“ sowie Gewinn bzw. Verlust seit dem Kauf. Unter **Beobachtung** stehen die übrigen, für sie gibt es „Kaufen unter“ und „Kaufen bei Ausbruch über“.
   **Nachgezogener Stop-Loss** (für Aktien im Depot):

   | Art der Aktie (`klasse`) | Stop am Anfang | Stop auf Einstand + Gebühren ab | Danach mitziehen |
   |---|---|---|---|
   | ruhig (`ruhig`) | 8 % unter Einstand | +8 % | ab +12 %: 8 % unter Höchstkurs |
   | normal (`normal`) | 10 % unter Einstand | +10 % | ab +15 %: 10 % unter Höchstkurs |
   | stark schwankend (`volatil`) | 15 % unter Einstand | +15 % | ab +25 %: 15 % unter Höchstkurs |

   Gemessen wird am höchsten Schlusskurs seit dem Kauf (`gekauft_am`). Der Stop wird nie gesenkt. Wenn er steigt, kommt die Nachricht **„Stop-Loss anheben: …“** mit dem neuen Wert, den du dann selbst bei Trade Republic einträgst. Negative Nachrichten verschieben den Stop nicht, du bekommst dazu nur einen Hinweis. Die Klasse steht in der Watchlist und kann geändert werden. Fehlt sie, schätzt die App sie aus der Schwankung des letzten Jahres.
3. **Wertet Nachrichten und Firmenereignisse aus** (Version 0.3):
   - Liest zu jeder Aktie die Schlagzeilen der letzten 3 Tage aus Google News, auf Deutsch und Englisch.
   - Erkennt den Ereignistyp: Quartalszahlen (besser oder schlechter als erwartet), Gewinnwarnung, erhöhte oder gesenkte Prognose, Übernahme/Fusion, Analysten-Hoch- oder -Abstufung, Dividende oder Dividendenkürzung, Aktienrückkauf, Kapitalerhöhung, Ad-hoc-Meldung, Ermittlungen/Klagen, Managementwechsel, Insolvenz.
   - Berechnet daraus eine Nachrichtenlage (positiv, neutral oder negativ). Neuere Meldungen zählen dabei mehr.
   - Bei US-Aktien holt die App außerdem den nächsten Termin für Quartalszahlen von nasdaq.com, sobald er feststeht. Termine für deutsche Aktien und Analysten-Kursziele würde Yahoo liefern, Yahoo blockt diese Abfrage aber im Moment aus der Cloud. Die App versucht es trotzdem bei jedem Lauf und nutzt die Daten automatisch, sobald es wieder klappt. Analysten-Hoch- und -Abstufungen erkennt sie unabhängig davon über die Nachrichten.
   - **So verändern sich die Grenzen:**
     - Bei negativer Nachrichtenlage liegt „Kaufen unter“ 1 ATR tiefer und „Kaufen bei Ausbruch über“ entfällt. Im Depot rückt „Stop-Loss unter“ näher an den Kurs.
     - Bei positiver Nachrichtenlage liegt „Kaufen unter“ etwas höher. Im Depot steigt „Verkaufen (Ziel) über“.
     - Wenn in den nächsten 3 Tagen Quartalszahlen kommen, liegt „Kaufen unter“ vorsichtiger und „Stop-Loss unter“ näher am Kurs.
   - **Sofort-Hinweis:** Erscheint eine neue wichtige Meldung (z. B. Gewinnwarnung, Übernahme, Ad-hoc, Herab- oder Heraufstufung), bekommst du sofort einen Push. Falls sich dadurch die Grenzen ändern, stehen die neuen Grenzen gleich dabei.
   - Die Auswertung funktioniert über Stichwörter. Ironie oder Verneinungen („keine Gewinnwarnung“) versteht sie nicht. Sieh sie deshalb nur als groben Hinweis.
4. Läuft kostenlos bei **GitHub** (GitHub Actions), auch wenn dein Mac aus ist:
   - Mo–Fr von 9 bis 22 Uhr (Berliner Zeit) alle 15 Minuten: Kurse prüfen und bei Erreichen einer Grenze einen Push senden (einmal pro Ereignis, kein Dauerfeuer)
   - Mo–Fr um 8:30 Uhr: Tagesüberblick mit allen Grenzen
   GitHub startet geplante Läufe manchmal ein paar Minuten zu spät, das ist normal.

## Aufs Handy (einmalig)
1. Die kostenlose App **ntfy** aus dem App Store auf iPhone und/oder iPad installieren. Ein Konto brauchst du nicht.
2. In ntfy auf **+** tippen und den Kanal **`aktien-703835bbb2d6`** abonnieren (Server: ntfy.sh). Gib den Namen nicht weiter, denn wer ihn kennt, kann mitlesen.

## Watchlist ändern (geht auch am Handy)
1. Auf github.com (oder in der GitHub-App) dein Repository **aktien-alarm** öffnen.
2. Die Datei **`watchlist.json`** antippen, dann auf das **Stift-Symbol** (Bearbeiten).
3. Ändern und unten auf **„Commit changes“** tippen. Ab dem nächsten Lauf gilt die neue Liste.

Pro Aktie gibt es eine Zeile. Die Kürzel sind die von Yahoo Finance: deutsche Aktien mit `.DE` (Xetra), z. B. `SAP.DE`, US-Aktien ohne Endung, z. B. `AAPL`. Das Kürzel findest du auf finance.yahoo.com über die Suche.
```json
[
  {"symbol": "APC.DE", "name": "Apple", "einstand": 322.55, "stueck": 4, "gekauft_am": "2026-12-02", "klasse": "normal"},
  {"symbol": "SAP.DE", "name": "SAP"},
  {"symbol": "ALV.DE", "name": "Allianz", "kauf_unter": 330, "verkauf_ueber": 400}
]
```
- **Im Depot**: Trag `einstand` (dein Kaufpreis in EUR) und `stueck` ein. Dann rechnet die App „Stop-Loss unter“ und „Verkaufen (Ziel) über“ aus und zeigt dir Gewinn bzw. Verlust.
- **Beobachtung**: Lass `einstand` weg. Dann bekommst du „Kaufen unter“ und „Kaufen bei Ausbruch über“.
- **Verkauft?** Entferne `einstand` und `stueck`, dann steht die Aktie wieder unter Beobachtung. Oder lösch die ganze Zeile.
- Nimm für Aktien aus Trade Republic am besten das **Euro-Kürzel**, damit Kurs und Einstand zusammenpassen. US-Aktien in Euro findest du über das Xetra- oder Frankfurt-Kürzel, z. B. Apple `APC.DE`, Micron `MTE.DE`, CrowdStrike `45C.DE`. Du kannst mir auch einfach den Trade-Republic-Export schicken, dann trage ich alles ein.
- `"ohne_stop": true`: Die Aktie bleibt im Depot, aber ohne Stop-Loss, also ohne Stop-Alarme und ohne „Stop-Loss anheben“.
- Eigene feste Grenzen haben immer Vorrang: `kauf_unter` (Kaufen unter), `ausbruch_ueber` (Kaufen bei Ausbruch über), `verkauf_ueber` (Verkaufen (Ziel) über), `stop_unter` (Stop-Loss unter).
- Wichtig: Zwischen den Zeilen steht ein Komma, nach der letzten Zeile keins. Nach einem Tippfehler meldet GitHub den Lauf als fehlgeschlagen (rotes X unter „Actions“).

## Von Hand starten
Unter **Actions → Preisalarme → Run workflow** kannst du einen Lauf sofort starten:
- `test`: schickt eine Test-Nachricht
- `vorschlag`: berechnet die Grenzen neu und schickt den Überblick
- `check`: prüft sofort alle Grenzen

Den aktuellen Bericht mit allen Kennzahlen und News findest du im Branch **status**, Datei `bericht.html`.

## Trade Republic
Eine direkte Verbindung gibt es nicht, weil Trade Republic keine offizielle öffentliche Schnittstelle hat. Du kannst die vorgeschlagenen Grenzen aber zusätzlich als Kursalarm in der Trade-Republic-App eintragen.

## Kosten und Grenzen
- ntfy, Yahoo, Google News und GitHub Actions sind kostenlos. Ein privates Repo hat 2.000 Freiminuten im Monat, die App braucht etwa 1.300.
- **Alle Kurse, Grenzen und Alarme sind in Euro.** Am besten nimmst du in der Watchlist die Euro-Kürzel von Xetra (`.DE`). Trägst du doch ein Dollar-Kürzel ein (z. B. `MSFT`), rechnet die App mit dem aktuellen Wechselkurs in Euro um und schreibt das im Alarm dazu.
- Die Kurse können ca. 15 Minuten verzögert sein. Yahoo zeigt Xetra-Kurse, Trade Republic handelt über LS Exchange, deshalb sind kleine Abweichungen normal.
- Optional: Wenn die Suche nach dem Namen zu viele falsche Treffer liefert (z. B. bei „Apple“), kannst du in der Watchlist einen eigenen Suchbegriff angeben, etwa `"suchbegriff": "Apple Inc"`.
- Optional per iMessage (nur wenn das Skript auf dem Mac läuft): in `config.json` `"versand": "imessage"` und `"imessage_empfaenger"` setzen.
