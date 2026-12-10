# Aktien-Preisalarm – Anleitung (Version 0.2, läuft in der Cloud)

> **Keine Anlageberatung.** Die vorgeschlagenen Grenzen sind einfache technische Faustregeln und können danebenliegen. Kaufen und verkaufen tust du selbst.

## Was die App macht
1. Holt kostenlos Tageskurse eines Jahres (Yahoo Finance) und aktuelle Schlagzeilen (Google News).
2. Berechnet für jede Aktie Preisgrenzen:
   - **Kauf unter**: die nächste Unterstützung unter dem Kurs, also das 20-Tage-Tief oder die 50-Tage-Linie, mindestens 1 ATR entfernt
   - **Ausbruch über**: das 60-Tage-Hoch plus etwas Puffer (nur im Aufwärtstrend)
   - **Stop-Loss unter** und **Verkauf über** (Kursziel): nur wenn du in der Watchlist einen Einstandspreis einträgst
   - Dazu Trend (50- und 200-Tage-Linie) und RSI als Hinweis
3. Läuft kostenlos bei **GitHub** (GitHub Actions), auch wenn dein Mac aus ist:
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
  {"symbol": "SAP.DE", "name": "SAP"},
  {"symbol": "NVDA", "name": "Nvidia", "einstand": 120.5},
  {"symbol": "ALV.DE", "name": "Allianz", "kauf_unter": 330, "verkauf_ueber": 400}
]
```
- `einstand`: dein Kaufpreis. Dann rechnet die App Stop-Loss und Kursziel aus.
- `kauf_unter`, `ausbruch_ueber`, `stop_unter`, `verkauf_ueber`: eigene feste Grenzen. Die haben immer Vorrang.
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
- Die Kurse können ca. 15 Minuten verzögert sein. Yahoo zeigt Xetra-Kurse, Trade Republic handelt über LS Exchange, deshalb sind kleine Abweichungen normal.
- Die News werden nur angezeigt, nicht bewertet.
- Optional per iMessage (nur wenn das Skript auf dem Mac läuft): in `config.json` `"versand": "imessage"` und `"imessage_empfaenger"` setzen.
