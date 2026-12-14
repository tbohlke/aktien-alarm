# Google als Uhr für den Preisalarm (einmalig, ca. 5 Minuten)

Am besten am Mac oder iPad im Browser erledigen. Du brauchst nur dein GitHub- und dein Google-Konto.

## Schritt 1: Schlüssel bei GitHub anlegen
1. Öffne **https://github.com/settings/personal-access-tokens/new**
2. **Token name:** `Aktien-Uhr`
3. **Expiration:** Wähl die längste Laufzeit, z. B. 1 Jahr. Danach musst du einen neuen Schlüssel anlegen.
4. **Repository access:** Wähl **Only select repositories** und dann **aktien-alarm**.
5. **Permissions → Repository permissions → Actions:** Stell **Read and write** ein. Alles andere bleibt, wie es ist.
6. Klick unten auf **Generate token** und **kopier den Schlüssel** (er beginnt mit `github_pat_`). GitHub zeigt ihn nur dieses eine Mal an.

Mit diesem Schlüssel kann man nur Läufe in deinem Repo aktien-alarm starten, sonst nichts.

## Schritt 2: Skript bei Google einfügen
1. Öffne **https://script.google.com** und klick auf **Neues Projekt**.
2. Klick oben auf „Unbenanntes Projekt“ und nenn es `Aktien-Uhr`.
3. Lösch den vorhandenen Text im Editor (`function myFunction() {...}`) und füg das Skript von unten ein. Danach mit dem **Disketten-Symbol** speichern.
4. Klick links auf das **Zahnrad (Projekteinstellungen)**, scroll ganz nach unten zu **Skripteigenschaften** und klick auf **Skripteigenschaft hinzufügen**:
   - Property: `GITHUB_TOKEN`
   - Wert: den Schlüssel aus Schritt 1
   Danach auf **Skripteigenschaften speichern** klicken.

## Schritt 3: Einschalten
1. Klick links auf **< > Editor**.
2. Wähl oben im Auswahlfeld neben „Debuggen“ die Funktion **einrichten** aus und klick auf **Ausführen**.
3. Google fragt dann nach einer Erlaubnis:
   - Klick auf **Berechtigungen prüfen** und wähl dein Konto aus.
   - Wenn „Google hat diese App nicht überprüft“ erscheint, klick auf **Erweitert** und dann auf **Zu Aktien-Uhr wechseln (unsicher)**. Das ist normal, weil es dein eigenes Skript ist.
   - Zum Schluss auf **Zulassen** klicken.
4. Nach etwa einer Minute kommt eine **Test-Nachricht** aufs Handy. Damit ist alles fertig.

Ab dann prüft die App Mo–Fr von 9 bis 22 Uhr alle 15 Minuten und schickt um 8:30 Uhr den Tagesüberblick. Ausschalten kannst du die Uhr in script.google.com unter **Trigger** (Wecker-Symbol links): dort den Eintrag löschen.

## Das Skript (komplett kopieren)
```javascript
/**
 * Aktien-Preisalarm: Google als zuverlässige Uhr.
 * Stößt alle 15 Minuten (Mo–Fr, 8:55–22:10 Berliner Zeit) den GitHub-Lauf "check" an
 * und werktags um 8:30 den Tagesüberblick ("vorschlag").
 *
 * Einrichtung: siehe GOOGLE-UHR.md
 */
const REPO = 'tbohlke/aktien-alarm';
const WORKFLOW = 'preisalarm.yml';

function starteLauf_(befehl) {
  const token = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN');
  if (!token) throw new Error('GITHUB_TOKEN fehlt (Projekteinstellungen > Skripteigenschaften)');
  const antwort = UrlFetchApp.fetch(
    'https://api.github.com/repos/' + REPO + '/actions/workflows/' + WORKFLOW + '/dispatches', {
      method: 'post',
      contentType: 'application/json',
      headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json' },
      payload: JSON.stringify({ ref: 'main', inputs: { befehl: befehl } }),
      muteHttpExceptions: true,
    });
  if (antwort.getResponseCode() !== 204) {
    throw new Error('GitHub antwortet ' + antwort.getResponseCode() + ': ' + antwort.getContentText());
  }
}

/** Wird alle 15 Minuten vom Zeitplan aufgerufen. */
function alle15Minuten() {
  const jetzt = new Date();
  const tag = Utilities.formatDate(jetzt, 'Europe/Berlin', 'u');      // 1 = Montag … 7 = Sonntag
  const hm = Number(Utilities.formatDate(jetzt, 'Europe/Berlin', 'H')) * 60 +
             Number(Utilities.formatDate(jetzt, 'Europe/Berlin', 'm'));
  if (Number(tag) > 5) return;                                          // Wochenende
  if (hm >= 8 * 60 + 25 && hm < 8 * 60 + 40) starteLauf_('vorschlag');  // Tagesüberblick ~8:30
  if (hm >= 8 * 60 + 55 && hm <= 22 * 60 + 10) starteLauf_('check');    // Handelszeit
}

/** Einmal von Hand ausführen: legt den 15-Minuten-Zeitplan an. */
function einrichten() {
  ScriptApp.getProjectTriggers().forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('alle15Minuten').timeBased().everyMinutes(15).create();
  starteLauf_('test');  // schickt sofort eine Test-Nachricht aufs Handy
}
```
