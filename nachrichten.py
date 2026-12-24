"""
Nachrichten und Firmenereignisse auswerten (kostenlose Quellen).

- Schlagzeilen: Google News RSS (deutsch und englisch)
- Termine/Analysten: Yahoo Finance quoteSummary (Quartalszahlen-Termin,
  Ex-Dividende, Analysten-Empfehlung und -Kursziel), best effort

Die Bewertung ist regelbasiert (Stichwoerter fuer Ereignistyp und Stimmung).
Sie versteht keine Ironie oder Verneinungen und ist nur ein grober Hinweis.
"""
import hashlib
import http.cookiejar
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"

# Ereignistyp: (Stichwoerter, Gewicht fuer Stimmung, wichtig -> Sofort-Hinweis, Anzeigename)
EREIGNISSE = {
    "insolvenz": (["insolvenz", "bankrott", "zahlungsunfähig", "bankruptcy", "chapter 11"],
                  -4, True, "Insolvenz-Gefahr"),
    "gewinnwarnung": (["gewinnwarnung", "profit warning", "senkt prognose", "senkt die prognose",
                       "prognose gesenkt", "kassiert prognose", "senkt ausblick", "cuts guidance",
                       "lowers guidance", "cuts outlook", "lowers outlook", "cuts forecast",
                       "lowers forecast", "slashes forecast"], -3, True, "Gewinnwarnung / Prognose gesenkt"),
    "prognose_hoch": (["hebt prognose", "erhöht prognose", "hebt die prognose", "erhöht die prognose",
                       "prognose angehoben", "prognose erhöht", "hebt ausblick", "raises guidance",
                       "raises outlook", "raises forecast", "boosts forecast", "lifts guidance"],
                      2, True, "Prognose erhöht"),
    "zahlen_gut": (["übertrifft", "übertroffen", "besser als erwartet", "rekordumsatz", "rekordgewinn",
                    "beats", "beat estimates", "tops estimates", "better-than-expected", "record revenue",
                    "record profit"], 2, True, "Zahlen besser als erwartet"),
    "zahlen_schlecht": (["verfehlt", "enttäuscht", "schwächer als erwartet", "gewinneinbruch",
                         "umsatzrückgang", "misses", "miss estimates", "disappoints", "disappointing",
                         "falls short", "worse-than-expected"], -2, True, "Zahlen schwächer als erwartet"),
    "zahlen": (["quartalszahlen", "quartalsbericht", "jahreszahlen", "bilanz", "earnings", "quarterly results",
                "q1", "q2", "q3", "q4"], 0, False, "Quartalszahlen"),
    "uebernahme": (["übernahme", "übernimmt", "übernahmeangebot", "fusion", "kauft konkurrent",
                    "takeover", "acquisition", "acquire", "merger", "buyout"],
                   1, True, "Übernahme / Fusion"),
    "hochstufung": (["hochgestuft", "stuft hoch", "hebt kursziel", "kursziel erhöht", "kursziel angehoben",
                     "kaufempfehlung", "upgrade", "upgraded", "raises price target", "lifts price target",
                     "outperform", "overweight"], 1, True, "Analyst hebt Einstufung/Kursziel"),
    "abstufung": (["abgestuft", "stuft ab", "senkt kursziel", "kursziel gesenkt", "verkaufsempfehlung",
                   "downgrade", "downgraded", "cuts price target", "lowers price target",
                   "underperform", "underweight"], -1, True, "Analyst senkt Einstufung/Kursziel"),
    "dividende_kuerzung": (["kürzt dividende", "dividende gekürzt", "streicht dividende", "dividende gestrichen",
                            "dividend cut", "cuts dividend", "suspends dividend"], -2, True, "Dividende gekürzt"),
    "dividende": (["dividende", "dividend", "ausschüttung"], 0, False, "Dividende"),
    "rueckkauf": (["aktienrückkauf", "rückkaufprogramm", "buyback", "share repurchase"],
                  1, False, "Aktienrückkauf"),
    "kapitalerhoehung": (["kapitalerhöhung", "platziert aktien", "neue aktien", "share offering",
                          "stock offering", "secondary offering"], -2, True, "Kapitalerhöhung"),
    "adhoc": (["ad-hoc", "adhoc", "insiderinformation"], 0, True, "Ad-hoc-Meldung"),
    "recht": (["klage", "ermittlung", "razzia", "staatsanwalt", "kartellstrafe", "bußgeld",
               "lawsuit", "investigation", "probe", "antitrust", "sec charges", "recall", "rückruf"],
              -1.5, True, "Rechtliches / Ermittlungen"),
    "management": (["tritt zurück", "rücktritt", "ceo geht", "chef geht", "resigns", "steps down",
                    "ousted"], -1, True, "Wechsel im Management"),
    "kurssturz": (["bricht ein", "stürzt ab", "kurssturz", "absturz", "sackt ab", "plunges", "tumbles",
                   "sinks", "slumps", "crash"], -1, False, "Kurssturz"),
    "kurssprung": (["springt", "schießt hoch", "kurssprung", "haussiert", "steigt kräftig", "soars",
                    "surges", "jumps", "skyrockets", "rallies"], 1, False, "Kurssprung"),
    "auftrag": (["großauftrag", "milliardenauftrag", "auftrag", "contract win", "wins contract",
                 "awarded contract"], 1, False, "Auftrag"),
}

ALLGEMEIN_POS = ["steigt", "gewinn", "stark", "wachstum", "erholt", "optimist", "rises", "gains",
                 "strong", "growth", "rebound", "bullish", "upbeat"]
ALLGEMEIN_NEG = ["fällt", "verlust", "schwach", "sorge", "druck", "pessimist", "falls", "loss",
                 "weak", "concern", "pressure", "bearish", "warn"]


def _treffer(text, wort):
    # Wortanfang muss passen (verhindert z. B. "fine" in "define"), Wortende darf weitergehen
    return re.search(r"(?<!\w)" + re.escape(wort), text) is not None


def bewerte_schlagzeile(titel):
    t = titel.lower()
    ereignisse, punkte = [], 0.0
    for key, (woerter, gewicht, _wichtig, _name) in EREIGNISSE.items():
        if any(_treffer(t, w) for w in woerter):
            ereignisse.append(key)
            punkte += gewicht
    if not ereignisse:  # nur allgemeine Stimmungswoerter, schwaecher gewichtet
        punkte += 0.25 * sum(_treffer(t, w) for w in ALLGEMEIN_POS)
        punkte -= 0.25 * sum(_treffer(t, w) for w in ALLGEMEIN_NEG)
    # "zahlen" allein ist neutral; wenn gut/schlecht erkannt, reicht das spezifische Ereignis
    if "zahlen" in ereignisse and ({"zahlen_gut", "zahlen_schlecht"} & set(ereignisse)):
        ereignisse.remove("zahlen")
    if "dividende" in ereignisse and "dividende_kuerzung" in ereignisse:
        ereignisse.remove("dividende")
        punkte -= EREIGNISSE["dividende"][1]
    wichtig = any(EREIGNISSE[e][2] for e in ereignisse)
    return {"ereignisse": ereignisse, "punkte": punkte, "wichtig": wichtig}


def _get(url, opener=None, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    return (opener.open(req, timeout=timeout) if opener else urllib.request.urlopen(req, timeout=timeout)).read()


def hole_schlagzeilen(suchbegriff, sprachen=("de",), max_alter_h=72, anzahl=15, zusatz_an=True):
    """Schlagzeilen der letzten max_alter_h Stunden aus Google News, beide Sprachen gemischt."""
    jetzt = datetime.now(timezone.utc)
    alle, gesehen = [], set()
    for sprache in sprachen:
        land = "DE" if sprache == "de" else "US"
        zusatz = (" Aktie" if sprache == "de" else " stock") if zusatz_an else ""
        url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(suchbegriff + zusatz + " when:3d")
               + f"&hl={sprache}&gl={land}&ceid={land}:{sprache}")
        try:
            root = ET.fromstring(_get(url))
        except Exception:
            continue
        for it in root.iter("item"):
            titel = (it.findtext("title") or "").strip()
            quelle = ""
            if " - " in titel:
                titel, quelle = titel.rsplit(" - ", 1)
            try:
                zeit = parsedate_to_datetime(it.findtext("pubDate"))
                if zeit.tzinfo is None:
                    zeit = zeit.replace(tzinfo=timezone.utc)
            except Exception:
                zeit = jetzt
            alter_h = (jetzt - zeit).total_seconds() / 3600
            if alter_h > max_alter_h:
                continue
            kennung = hashlib.sha1(titel.lower().encode()).hexdigest()[:12]
            if kennung in gesehen:
                continue
            gesehen.add(kennung)
            alle.append({"titel": titel, "quelle": quelle, "link": (it.findtext("link") or "").strip(),
                         "alter_h": round(alter_h, 1), "id": kennung, **bewerte_schlagzeile(titel)})
    alle.sort(key=lambda x: x["alter_h"])
    return alle[:anzahl]


def fasse_zusammen(schlagzeilen):
    """Gesamtstimmung: neuere Meldungen zaehlen mehr (Halbwertszeit 24 h)."""
    score = 0.0
    ereignisse = {}
    for s in schlagzeilen:
        gewicht = 0.5 ** (s["alter_h"] / 24)
        score += s["punkte"] * gewicht
        for e in s["ereignisse"]:
            ereignisse[e] = ereignisse.get(e, 0) + 1
    if score <= -2:
        stimmung = "negativ"
    elif score >= 2:
        stimmung = "positiv"
    else:
        stimmung = "neutral"
    namen = [EREIGNISSE[e][3] for e in sorted(ereignisse, key=lambda e: -abs(EREIGNISSE[e][1]))
             if e not in ("kurssprung", "kurssturz")]
    return {"score": round(score, 1), "stimmung": stimmung, "ereignisse": namen[:4],
            "anzahl": len(schlagzeilen)}


# ---------------------------------------------------------------- Yahoo: Termine und Analysten

_yahoo = {}


def _yahoo_opener():
    if "opener" not in _yahoo:
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        crumb, versuche = "", []
        for cookie_url in ("https://fc.yahoo.com", "https://finance.yahoo.com/quote/AAPL/"):
            try:
                _get(cookie_url, opener, 10)
            except Exception as e:
                versuche.append(f"{cookie_url}: {getattr(e, 'code', e)}")
            for host in ("query2", "query1"):
                try:
                    crumb = _get(f"https://{host}.finance.yahoo.com/v1/test/getcrumb", opener, 10).decode().strip()
                    if crumb and "<" not in crumb:
                        break
                    crumb = ""
                except Exception as e:
                    versuche.append(f"{host} crumb: {getattr(e, 'code', e)}")
            if crumb:
                break
        _yahoo.update(opener=opener, crumb=crumb, versuche=versuche)
    return _yahoo["opener"], _yahoo["crumb"]


def _nasdaq_zahlen(symbol):
    """Fallback fuer US-Aktien: naechster Zahlen-Termin von nasdaq.com."""
    try:
        d = json.loads(_get(f"https://api.nasdaq.com/api/analyst/{urllib.parse.quote(symbol)}/earnings-date"))
        text = (d.get("data") or {}).get("announcement") or ""
        m = re.search(r"([A-Z][a-z]{2} \d{1,2}, \d{4})", text)
        if m:
            return datetime.strptime(m.group(1), "%b %d, %Y").date()
        _yahoo["fehler_nasdaq"] = "kein Datum: " + json.dumps(d)[:300]
    except Exception as e:
        _yahoo["fehler_nasdaq"] = f"{type(e).__name__}: {getattr(e, 'code', e)}"
    return None


def hole_termine(symbol):
    """Naechster Zahlen-Termin, Ex-Dividende, Analysten-Konsens. Leeres dict, falls Yahoo blockt."""
    try:
        opener, crumb = _yahoo_opener()
        url = ("https://query2.finance.yahoo.com/v10/finance/quoteSummary/" + urllib.parse.quote(symbol)
               + "?modules=calendarEvents,financialData&crumb=" + urllib.parse.quote(crumb))
        res = json.loads(_get(url, opener))["quoteSummary"]["result"][0]
    except Exception as e:
        _yahoo["fehler"] = f"{type(e).__name__}: {e} (crumb={'ja' if _yahoo.get('crumb') else 'nein'})"
        if "." not in symbol:
            d = _nasdaq_zahlen(symbol)
            heute = datetime.now(timezone.utc).date()
            if d and d >= heute:
                return {"zahlen_am": d.isoformat(), "zahlen_in_tagen": (d - heute).days}
        return {}
    cal = res.get("calendarEvents", {}) or {}
    fin = res.get("financialData", {}) or {}
    heute = datetime.now(timezone.utc).date()
    out = {}
    zahlen = [datetime.fromtimestamp(d["raw"], timezone.utc).date()
              for d in (cal.get("earnings", {}) or {}).get("earningsDate", []) if d.get("raw")]
    zahlen = [d for d in zahlen if d >= heute]
    if zahlen:
        out["zahlen_am"] = min(zahlen).isoformat()
        out["zahlen_in_tagen"] = (min(zahlen) - heute).days
    exdiv = (cal.get("exDividendDate") or {}).get("raw")
    if exdiv:
        d = datetime.fromtimestamp(exdiv, timezone.utc).date()
        if d >= heute:
            out["exdividende_am"] = d.isoformat()
    if fin.get("recommendationKey") and fin.get("recommendationKey") != "none":
        out["analysten"] = {"strong_buy": "starker Kauf", "buy": "Kaufen", "hold": "Halten",
                            "underperform": "Untergewichten", "sell": "Verkaufen"}.get(
            fin["recommendationKey"], fin["recommendationKey"])
    if (fin.get("targetMeanPrice") or {}).get("raw"):
        out["analysten_kursziel"] = fin["targetMeanPrice"]["raw"]
        out["analysten_anzahl"] = (fin.get("numberOfAnalystOpinions") or {}).get("raw")
    return out
