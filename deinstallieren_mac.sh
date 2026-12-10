#!/bin/bash
for n in check vorschlag; do
  launchctl unload "$HOME/Library/LaunchAgents/de.aktienalarm.$n.plist" 2>/dev/null
  rm -f "$HOME/Library/LaunchAgents/de.aktienalarm.$n.plist"
done
echo "Automatischer Lauf entfernt."
