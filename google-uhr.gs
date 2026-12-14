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
