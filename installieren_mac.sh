#!/bin/bash
# Richtet den automatischen Lauf auf dem Mac ein (launchd):
#  - alle 15 Minuten: Kurse pruefen und Alarme senden
#  - werktags 08:30: neue Grenzen berechnen + Tagesueberblick aufs Handy
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="$(command -v python3)"
LA="$HOME/Library/LaunchAgents"
mkdir -p "$LA"

cat > "$LA/de.aktienalarm.check.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>de.aktienalarm.check</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$DIR/aktien_alarm.py</string><string>check</string></array>
  <key>StartInterval</key><integer>900</integer>
  <key>StandardOutPath</key><string>$DIR/log.txt</string>
  <key>StandardErrorPath</key><string>$DIR/log.txt</string>
</dict></plist>
PL

cat > "$LA/de.aktienalarm.vorschlag.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>de.aktienalarm.vorschlag</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$DIR/aktien_alarm.py</string><string>vorschlag</string></array>
  <key>StartCalendarInterval</key><array>
    <dict><key>Weekday</key><integer>1</integer><key>Hour</key><integer>8</integer><key>Minute</key><integer>30</integer></dict>
    <dict><key>Weekday</key><integer>2</integer><key>Hour</key><integer>8</integer><key>Minute</key><integer>30</integer></dict>
    <dict><key>Weekday</key><integer>3</integer><key>Hour</key><integer>8</integer><key>Minute</key><integer>30</integer></dict>
    <dict><key>Weekday</key><integer>4</integer><key>Hour</key><integer>8</integer><key>Minute</key><integer>30</integer></dict>
    <dict><key>Weekday</key><integer>5</integer><key>Hour</key><integer>8</integer><key>Minute</key><integer>30</integer></dict>
  </array>
  <key>StandardOutPath</key><string>$DIR/log.txt</string>
  <key>StandardErrorPath</key><string>$DIR/log.txt</string>
</dict></plist>
PL

for n in check vorschlag; do
  launchctl unload "$LA/de.aktienalarm.$n.plist" 2>/dev/null || true
  launchctl load "$LA/de.aktienalarm.$n.plist"
done
echo "Fertig. Laeuft jetzt automatisch, solange der Mac an ist (Ruhezustand pausiert)."
echo "Erster Lauf: macOS fragt evtl., ob python3 die App Nachrichten steuern darf -> Erlauben."
