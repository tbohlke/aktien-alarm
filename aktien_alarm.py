#!/usr/bin/env python3
"""
Aktien-Preisalarm  (Version 0.1)

Holt kostenlose Kursdaten (Yahoo Finance) und Schlagzeilen (Google News RSS),
berechnet daraus Vorschlaege fuer Kauf- und Verkaufsgrenzen und schickt
Preisalarme per iMessage (oder optional ntfy) aufs Handy/Tablet. Es wird NICHT gehandelt.

KEINE ANLAGEBERATUNG. Die Grenzen sind einfache technische Faustregeln
(Gleitende Durchschnitte, Unterstuetzung/Widerstand, ATR, RSI) und koennen
falsch liegen. Jede Kauf-/Verkaufsentscheidung triffst du selbst.

Benutzung:
  python3 aktien_alarm.py test        -> Test-Nachricht aufs Handy
  python3 aktien_alarm.py vorschlag   -> Grenzen berechnen, Tabelle + Bericht + Push-Uebersicht
  python3 aktien_alarm.py check       -> Kurse pruefen und bei Grenzueberschreitung Alarm senden
  python3 aktien_alarm.py news SAP.DE -> aktuelle Schlagzeilen zu einer Aktie

Nur Python 3 Standardbibliothek, keine Zusatzpakete noetig.
"""
import json
import math
import os
import secrets
import subprocess
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nachrichten as N  # noqa: E402

BERLIN = ZoneInfo("Europe/Berlin")


def jetzt():
    return datetime.now(BERLIN)

HIER = os.path.dirname(os.path.abspath(__file__))
CONFIG_DATEI = os.path.join(HIER, "config.json")
WATCHLIST_DATEI = os.path.join(HIER, "watchlist.json")
STATUS_DATEI = os.path.join(HIER, "status.json")
BERICHT_DATEI = os.path.join(HIER, "bericht.html")

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15"}

HINWEIS = "Keine Anlageberatung. Technische Faustregel, Entscheidung liegt bei dir."


# ---------------------------------------------------------------- Dateien

def lade_json(pfad, standard):
    if not os.path.exists(pfad):
        return standard
    with open(pfad, encoding="utf-8") as f:
        return json.load(f)


def speichere_json(pfad, daten):
    tmp = pfad + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(daten, f, indent=2, ensure_ascii=False)
    os.replace(tmp, pfad)


def lade_config():
    cfg = lade_json(CONFIG_DATEI, {})
    geaendert = False
    if not cfg.get("ntfy_topic"):
        # Zufaelliger, schwer zu erratender Kanalname: wer ihn kennt, kann mitlesen.
        cfg["ntfy_topic"] = "aktien-" + secrets.token_hex(6)
        geaendert = True
    cfg.setdefault("ntfy_server", "https://ntfy.sh")
    # versand: "ntfy" (Standard, Push-App ntfy) oder "imessage" (nur wenn das Skript auf dem Mac laeuft)
    if "versand" not in cfg:
        cfg["versand"] = "ntfy"
        geaendert = True
    if "imessage_empfaenger" not in cfg:
        cfg["imessage_empfaenger"] = ""  # deine Handynummer (+49...) oder Apple-ID-E-Mail
        geaendert = True
    cfg.setdefault("news_in_alarm", True)
    cfg.setdefault("sprache_news", "de")
    if geaendert or not os.path.exists(CONFIG_DATEI):
        speichere_json(CONFIG_DATEI, cfg)
    return cfg


# ---------------------------------------------------------------- Daten holen

def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _yahoo_chart(symbol, spanne="1y"):
    pfad = "/v8/finance/chart/" + urllib.parse.quote(symbol) + f"?range={spanne}&interval=1d"
    try:
        daten = json.loads(http_get("https://query1.finance.yahoo.com" + pfad))
    except Exception:
        daten = json.loads(http_get("https://query2.finance.yahoo.com" + pfad))
    return daten["chart"]["result"][0]


_fx_cache = {}


def wechselkurs_nach_eur(waehrung):
    """Wie viel EUR ist 1 Einheit der Waehrung wert (aktueller Kurs, z. B. USD -> ca. 0,86)."""
    if waehrung in ("EUR", "", None):
        return 1.0
    faktor = 1.0
    if waehrung in ("GBp", "GBX"):  # Londoner Kurse in Pence
        waehrung, faktor = "GBP", 0.01
    if waehrung not in _fx_cache:
        meta = _yahoo_chart(f"{waehrung}EUR=X", "5d")["meta"]
        _fx_cache[waehrung] = meta["regularMarketPrice"]
    return _fx_cache[waehrung] * faktor


def hole_kurse(symbol):
    """Tageskerzen des letzten Jahres + aktueller Kurs von Yahoo Finance, immer in EUR.

    Am besten nimmt man in der Watchlist ein Euro-Kuerzel (Xetra .DE / Frankfurt .F).
    Notiert die Aktie in einer anderen Waehrung, wird mit dem aktuellen Wechselkurs umgerechnet.
    """
    res = _yahoo_chart(symbol)
    meta = res["meta"]
    q = res["indicators"]["quote"][0]
    orig = meta.get("currency", "EUR")
    fx = wechselkurs_nach_eur(orig)
    kerzen = []
    for i in range(len(res.get("timestamp", []))):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c):
            continue
        tag = datetime.fromtimestamp(res["timestamp"][i], BERLIN).date().isoformat()
        kerzen.append({"t": tag, "o": o * fx, "h": h * fx, "l": l * fx, "c": c * fx})
    return {
        "symbol": symbol,
        "name": meta.get("longName") or meta.get("shortName") or symbol,
        "waehrung": "EUR",
        "original_waehrung": orig,
        "wechselkurs": fx,
        "kurs": (meta.get("regularMarketPrice") or q["close"][-1]) * fx,
        "kurs_zeit": datetime.fromtimestamp(meta["regularMarketTime"], BERLIN).strftime("%d.%m. %H:%M")
                     if meta.get("regularMarketTime") else "",
        "kerzen": kerzen,
    }


def hole_news(suchbegriff, sprache="de", anzahl=3):
    """Schlagzeilen aus dem Google-News-RSS-Feed (kostenlos, ohne Schluessel)."""
    land = "DE" if sprache == "de" else "US"
    url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(suchbegriff + " Aktie")
           + f"&hl={sprache}&gl={land}&ceid={land}:{sprache}")
    try:
        root = ET.fromstring(http_get(url))
    except Exception:
        return []
    items = []
    for it in root.iter("item"):
        items.append({"titel": (it.findtext("title") or "").strip(),
                      "link": (it.findtext("link") or "").strip(),
                      "datum": (it.findtext("pubDate") or "").strip()})
        if len(items) >= anzahl:
            break
    return items


# ---------------------------------------------------------------- Kennzahlen

def sma(werte, n):
    return sum(werte[-n:]) / n if len(werte) >= n else None


def atr(kerzen, n=14):
    if len(kerzen) < n + 1:
        return None
    trs = []
    for i in range(1, len(kerzen)):
        h, l, pc = kerzen[i]["h"], kerzen[i]["l"], kerzen[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-n:]) / n


def rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    gew, verl = 0.0, 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gew += max(d, 0)
        verl += max(-d, 0)
    gew /= n
    verl /= n
    for i in range(n + 1, len(closes)):  # Wilder-Glaettung
        d = closes[i] - closes[i - 1]
        gew = (gew * (n - 1) + max(d, 0)) / n
        verl = (verl * (n - 1) + max(-d, 0)) / n
    if verl == 0:
        return 100.0
    return 100 - 100 / (1 + gew / verl)


def runde(x):
    if x is None:
        return None
    if x >= 100:
        return round(x, 1)
    if x >= 1:
        return round(x, 2)
    return round(x, 4)


def berechne_grenzen(daten, eintrag, kontext=None):
    """Leitet Kauf-/Verkaufsgrenzen aus einfachen technischen Regeln ab.

    Ohne Bestand (Kauf-Modus):
      kauf_unter   = Einstiegszone: naechste Unterstuetzung unter dem Kurs
                     (20-Tage-Tief oder SMA50), mindestens 1 ATR unter Kurs
      ausbruch_ueber = 60-Tage-Hoch + 0,25 ATR (Kauf auf Ausbruch, nur im Aufwaertstrend)
    Mit Bestand (einstand angegeben):
      stop_unter   = nachgezogener Stop-Loss nach Schwankungsklasse (siehe STOP_REGELN)
      verkauf_ueber = Kursziel: max(60-Tage-Hoch, Einstand + 3 ATR)
    Nachrichten und Termine (kontext):
      negative Nachrichtenlage -> Kaufgrenze 1 ATR tiefer, kein Ausbruchs-Kauf, Stop enger (Kurs - 1,5 ATR)
      positive Nachrichtenlage -> Kaufgrenze 0,5 ATR hoeher, Kursziel 1 ATR hoeher
      Quartalszahlen in <= 3 Tagen -> Kaufgrenze 0,5 ATR tiefer, Stop enger
    Manuelle Werte in der Watchlist haben immer Vorrang.
    """
    k = daten["kerzen"]
    closes = [x["c"] for x in k]
    kurs = daten["kurs"]
    a = atr(k) or kurs * 0.02
    s20, s50, s200 = sma(closes, 20), sma(closes, 50), sma(closes, 200)
    r = rsi(closes)
    renditen = [math.log(closes[i] / closes[i - 1]) for i in range(max(1, len(closes) - 250), len(closes))
                if closes[i - 1] > 0]
    vola = None
    if len(renditen) > 20:
        mittel = sum(renditen) / len(renditen)
        vola = math.sqrt(sum((x - mittel) ** 2 for x in renditen) / (len(renditen) - 1)) * math.sqrt(252) * 100
    tief20 = min(x["l"] for x in k[-20:])
    hoch60 = max(x["h"] for x in k[-60:])
    tief60 = min(x["l"] for x in k[-60:])
    hoch52 = max(x["h"] for x in k)
    tief52 = min(x["l"] for x in k)

    if s200 and s50:
        if kurs > s200 and s50 > s200:
            trend = "aufwaerts"
        elif kurs < s200 and s50 < s200:
            trend = "abwaerts"
        else:
            trend = "seitwaerts"
    else:
        trend = "unbekannt"

    g = {}
    einstand = eintrag.get("einstand")
    if einstand:
        g["verkauf_ueber"] = max(hoch60, einstand + 3 * a)
        if g["verkauf_ueber"] <= kurs:  # Ziel schon erreicht -> naechstes Ziel
            g["verkauf_ueber"] = kurs + 2 * a
    else:
        kandidaten = [x for x in (tief20, s50) if x and x < kurs - a]
        g["kauf_unter"] = max(kandidaten) if kandidaten else kurs - 1.5 * a
        if trend == "aufwaerts":
            g["ausbruch_ueber"] = max(hoch60, kurs) + 0.25 * a

    # --- Nachrichten und Termine einbeziehen
    kontext = kontext or {}
    news = kontext.get("news") or {}
    termine = kontext.get("termine") or {}
    stimmung = news.get("stimmung", "neutral")
    anpassungen = []
    zahlen_bald = termine.get("zahlen_in_tagen") is not None and termine["zahlen_in_tagen"] <= 3
    zahlen_text = ""
    if termine.get("zahlen_am"):
        zahlen_text = datetime.fromisoformat(termine["zahlen_am"]).strftime("%d.%m.")
    if einstand:
        # Der Stop-Loss wird wegen Nachrichten bewusst NICHT enger gesetzt (sonst zu fruehe Verkaeufe).
        if stimmung == "negativ":
            anpassungen.append("Achtung: negative Nachrichtenlage, Stop-Loss im Blick behalten")
        if zahlen_bald:
            anpassungen.append(f"Achtung: Quartalszahlen am {zahlen_text}, Kurssprung möglich")
        if stimmung == "positiv":
            g["verkauf_ueber"] += a
            anpassungen.append("Verkaufen (Ziel) 1 ATR höher (positive Nachrichten)")
    else:
        if stimmung == "negativ":
            g["kauf_unter"] -= a
            g.pop("ausbruch_ueber", None)
            anpassungen.append("Kaufen unter 1 ATR tiefer, kein Kaufen bei Ausbruch (negative Nachrichten)")
        elif stimmung == "positiv":
            hoeher = min(g["kauf_unter"] + 0.5 * a, kurs - 0.75 * a)
            if hoeher > g["kauf_unter"]:
                g["kauf_unter"] = hoeher
                anpassungen.append("Kaufen unter 0,5 ATR höher (positive Nachrichten)")
        if zahlen_bald:
            g["kauf_unter"] -= 0.5 * a
            anpassungen.append(f"Kaufen unter 0,5 ATR tiefer (Quartalszahlen am {zahlen_text})")
        # Orientierung fuer den Fall eines Kaufs an der Kaufgrenze
        g["stop_nach_kauf"] = g["kauf_unter"] - 2 * a
        g["ziel_nach_kauf"] = max(hoch60, g["kauf_unter"] + 3 * a)

    for schluessel in ("kauf_unter", "ausbruch_ueber", "stop_unter", "verkauf_ueber"):
        if eintrag.get(schluessel) is not None:
            g[schluessel] = float(eintrag[schluessel])

    signal = []
    if r is not None and r < 30:
        signal.append("RSI ueberverkauft")
    if r is not None and r > 70:
        signal.append("RSI ueberkauft")
    if s200 and abs(kurs - s200) / s200 < 0.02:
        signal.append("nahe 200-Tage-Linie")
    if zahlen_text:
        signal.append(f"Quartalszahlen am {zahlen_text}")
    if termine.get("exdividende_am"):
        signal.append("Ex-Dividende am " + datetime.fromisoformat(termine["exdividende_am"]).strftime("%d.%m."))
    if termine.get("analysten"):
        t = f"Analysten: {termine['analysten']}"
        if termine.get("analysten_kursziel"):
            t += f", Kursziel {runde(termine['analysten_kursziel'])}"
            if termine.get("analysten_anzahl"):
                t += f" ({termine['analysten_anzahl']} Analysten)"
        signal.append(t)

    return {
        "grenzen": {key: runde(v) for key, v in g.items()},
        "kennzahlen": {
            "kurs": runde(kurs), "atr": runde(a), "rsi": round(r, 1) if r else None,
            "sma20": runde(s20), "sma50": runde(s50), "sma200": runde(s200),
            "tief20": runde(tief20), "tief60": runde(tief60), "hoch60": runde(hoch60),
            "hoch52": runde(hoch52), "tief52": runde(tief52), "trend": trend,
            "vola": round(vola, 1) if vola else None,
        },
        "signale": signal,
        "anpassungen": anpassungen,
        "nachrichtenlage": news,
        "termine": termine,
    }


# ---------------------------------------------------------------- Push

APPLESCRIPT = """
on run argv
    set empfaenger to item 1 of argv
    set nachricht to item 2 of argv
    tell application "Messages"
        set dienst to 1st account whose service type = iMessage
        send nachricht to participant empfaenger of dienst
    end tell
end run
"""


def sende_imessage(cfg, titel, text, link=None):
    empf = (cfg.get("imessage_empfaenger") or "").strip()
    if not empf:
        raise RuntimeError("In config.json fehlt 'imessage_empfaenger' (Handynummer +49... oder Apple-ID)")
    nachricht = titel + "\n" + text + (("\n" + link) if link else "")
    r = subprocess.run(["osascript", "-e", APPLESCRIPT, empf, nachricht],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError("iMessage fehlgeschlagen: " + (r.stderr or r.stdout).strip())


NTFY_PRIO = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5}


def sende_ntfy(cfg, titel, text, prio="default", tags="chart_with_upwards_trend", link=None):
    daten = {"topic": cfg["ntfy_topic"], "title": titel, "message": text,
             "priority": NTFY_PRIO.get(prio, 3), "tags": [tags]}
    if link:
        daten["click"] = link
    req = urllib.request.Request(cfg["ntfy_server"].rstrip("/"), data=json.dumps(daten).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status


SYMBOLE = {"green_circle": "🟢", "rocket": "🚀", "red_circle": "🔴", "moneybag": "💰",
           "clipboard": "📋", "white_check_mark": "✅"}


def sende_push(cfg, titel, text, prio="default", tags="chart_with_upwards_trend", link=None):
    if cfg.get("versand", "ntfy") == "imessage":
        return sende_imessage(cfg, (SYMBOLE.get(tags, "") + " " + titel).strip(), text, link)
    return sende_ntfy(cfg, titel, text, prio, tags, link)


# ---------------------------------------------------------------- Befehle

# Einheitliche Begriffe (auch in Bericht und Anleitung)
BEGRIFFE = {
    "kauf_unter": "Kaufen unter",
    "ausbruch_ueber": "Kaufen bei Ausbruch über",
    "verkauf_ueber": "Verkaufen (Ziel) über",
    "stop_unter": "Stop-Loss unter",
    "stop_nach_kauf": "Stop-Loss nach Kauf (Orientierung)",
    "ziel_nach_kauf": "Verkaufsziel nach Kauf (Orientierung)",
}

# Schluessel: (Push-Titel, Richtung, Erklaerung, Prioritaet, Symbol)
ALARM_TEXTE = {
    "kauf_unter": ("Kaufen", "unter", "Kurs ist unter die Grenze „Kaufen unter“ gefallen.", "high", "green_circle"),
    "ausbruch_ueber": ("Kaufen (Ausbruch)", "ueber", "Kurs ist über die Grenze „Kaufen bei Ausbruch über“ gestiegen.",
                       "high", "rocket"),
    "stop_unter": ("Stop-Loss", "unter", "Kurs ist unter die Grenze „Stop-Loss unter“ gefallen. Verlust begrenzen?",
                   "urgent", "red_circle"),
    "verkauf_ueber": ("Verkaufen (Ziel erreicht)", "ueber",
                      "Kurs ist über die Grenze „Verkaufen (Ziel) über“ gestiegen. Gewinn mitnehmen?", "high", "moneybag"),
}


def depot_text(eintrag, kurs):
    """z. B. 'Im Depot: 2 Stk. zu 326,05, aktuell +3,2 % (+20,86 EUR)'"""
    ein = eintrag.get("einstand")
    if not ein:
        return ""
    t = f"Im Depot: {eintrag.get('stueck', '?')} Stk. zu {ein}"
    proz = (kurs / ein - 1) * 100
    t += f", aktuell {proz:+.1f} %"
    if eintrag.get("stueck"):
        t += f" ({(kurs - ein) * eintrag['stueck']:+.2f})"
    return t


def hole_kontext(eintrag, name):
    """Schlagzeilen (de+en) der letzten 3 Tage holen und bewerten."""
    such = eintrag.get("suchbegriff") or name
    rohstoff = eintrag["symbol"].endswith("=F")  # z. B. Gold: ohne "Aktie"/"stock" suchen
    schlag = N.hole_schlagzeilen(such, ("de", "en"), zusatz_an=not rohstoff)
    return {"schlagzeilen": schlag, "news": N.fasse_zusammen(schlag)}


# Nachgezogener Stop-Loss je Schwankungsklasse:
#   start:  Stop am Anfang (x % unter Einstand)
#   be_ab:  ab diesem Gewinn (vom Hoechstkurs aus) kommt der Stop auf Einstand + Gebuehren
#   zieh_ab: ab diesem Gewinn zieht der Stop mit, x % unter dem Hoechstkurs
STOP_REGELN = {
    "ruhig":   {"start": 8,  "be_ab": 8,  "zieh_ab": 12, "abstand": 8},
    "normal":  {"start": 10, "be_ab": 10, "zieh_ab": 15, "abstand": 10},
    "volatil": {"start": 15, "be_ab": 15, "zieh_ab": 25, "abstand": 15},
}
KLASSEN_NAME = {"ruhig": "ruhig", "normal": "normal", "volatil": "stark schwankend"}
GEBUEHR_JE_ORDER = 1.0  # Trade Republic


def schwankungsklasse(eintrag, vola):
    if eintrag.get("klasse") in STOP_REGELN:
        return eintrag["klasse"]
    if vola is None:
        return "normal"
    if vola < 25:
        return "ruhig"
    if vola < 40:
        return "normal"
    return "volatil"


def nachgezogener_stop(eintrag, daten, status, vola):
    """Stop-Loss aus Einstand und Hoechstkurs seit Kauf. Wird nie gesenkt."""
    sym, ein = eintrag["symbol"], float(eintrag["einstand"])
    klasse = schwankungsklasse(eintrag, vola)
    regel = STOP_REGELN[klasse]
    seit = eintrag.get("gekauft_am", "")
    schluss = [k["c"] for k in daten["kerzen"] if k.get("t", "") >= seit] if seit else []
    hoechst = max(schluss + [daten["kurs"], ein])
    alt = status.setdefault("stops", {}).get(sym) or {}
    if alt.get("einstand") != ein:  # neue Position oder Nachkauf -> neu beginnen
        alt = {}
    hoechst = max(hoechst, alt.get("hoechst", 0))
    gewinn = (hoechst / ein - 1) * 100
    stop, phase = ein * (1 - regel["start"] / 100), f"Start: {regel['start']} % unter Einstand"
    if gewinn >= regel["be_ab"]:
        stueck = eintrag.get("stueck") or 1
        stop, phase = ein + 2 * GEBUEHR_JE_ORDER / stueck, "auf Einstand + Gebühren"
    if gewinn >= regel["zieh_ab"]:
        zieh = hoechst * (1 - regel["abstand"] / 100)
        if zieh > stop:
            stop, phase = zieh, f"zieht mit: {regel['abstand']} % unter Höchstkurs"
    stop = max(stop, alt.get("stop", 0))  # nie senken
    neu = {"einstand": ein, "hoechst": round(hoechst, 4), "stop": round(stop, 4), "klasse": klasse,
           "phase": phase, "gemeldet": alt.get("gemeldet")}
    status["stops"][sym] = neu
    return neu


def setze_stop(eintrag, daten, info, status):
    if not eintrag.get("einstand"):
        return
    if eintrag.get("ohne_stop"):  # bewusst ohne Stop-Loss: keine Stop-Alarme, keine Stop-Meldungen
        info["grenzen"].pop("stop_unter", None)
        info.pop("stop_info", None)
        return
    st = nachgezogener_stop(eintrag, daten, status, info["kennzahlen"].get("vola"))
    info["stop_info"] = st
    if eintrag.get("stop_unter") is None:
        info["grenzen"]["stop_unter"] = runde(st["stop"])


def aktualisiere_grenzen(eintrag, status, kontext, erzwingen=False):
    """Berechnet die Grenzen einmal pro Tag neu, und zusaetzlich, wenn sich die Nachrichtenlage aendert."""
    sym = eintrag["symbol"]
    heute = jetzt().date().isoformat()
    alt = status.setdefault("grenzen", {}).get(sym)
    daten = hole_kurse(sym)
    stimmung = kontext["news"]["stimmung"]
    if erzwingen or not alt or alt.get("datum") != heute or alt.get("stimmung") != stimmung:
        if alt and alt.get("datum") == heute and not erzwingen and alt.get("termine") is not None:
            kontext["termine"] = alt["termine"]
        else:
            kontext["termine"] = N.hole_termine(sym)
        ergebnis = berechne_grenzen(daten, eintrag, kontext)
        status["grenzen"][sym] = {"datum": heute, "name": daten["name"], "stimmung": stimmung,
                                  "waehrung": daten["waehrung"], **ergebnis}
        status["grenzen"][sym]["neu_berechnet"] = bool(alt and alt.get("grenzen") != ergebnis["grenzen"])
    else:
        status["grenzen"][sym]["kennzahlen"]["kurs"] = runde(daten["kurs"])
        status["grenzen"][sym]["nachrichtenlage"] = kontext["news"]
        status["grenzen"][sym]["neu_berechnet"] = False
        # manuelle Werte aus der Watchlist sofort uebernehmen
        for schluessel in ALARM_TEXTE:
            if eintrag.get(schluessel) is not None:
                status["grenzen"][sym]["grenzen"][schluessel] = float(eintrag[schluessel])
    setze_stop(eintrag, daten, status["grenzen"][sym], status)
    return daten, status["grenzen"][sym]


def melde_stop_anheben(cfg, eintrag, info, status, still=False):
    """Schickt 'Stop-Loss anheben', wenn der berechnete Stop ueber dem zuletzt gemeldeten liegt."""
    st = info.get("stop_info")
    if not st or eintrag.get("stop_unter") is not None:
        return 0
    if st.get("gemeldet") is None:  # erster Lauf: Startwert merken, steht im Tagesueberblick
        status["stops"][eintrag["symbol"]]["gemeldet"] = st["stop"]
        return 0
    if st["stop"] <= st["gemeldet"] * 1.002:
        return 0
    name = eintrag.get("name") or info["name"]
    kurs = info["kennzahlen"]["kurs"]
    text = (f"Stop-Loss bei {name} auf {runde(st['stop'])} EUR anheben (bisher {runde(st['gemeldet'])}).\n"
            f"Kurs {kurs} EUR, Höchstkurs seit Kauf {runde(st['hoechst'])}, Einstand {st['einstand']} "
            f"({(kurs / st['einstand'] - 1) * 100:+.1f} %).\n"
            f"Regel ({KLASSEN_NAME[st['klasse']]}): {st['phase']}. Der Stop wird nie gesenkt.\n"
            "Bitte selbst bei Trade Republic ändern.\n" + HINWEIS)
    print(f"STOP ANHEBEN {name}: {st['gemeldet']} -> {st['stop']}")
    if still:
        return 0
    try:
        sende_push(cfg, f"Stop-Loss anheben: {name}", text, "high", "arrow_up", yahoo_link(eintrag["symbol"]))
    except Exception as e:
        print(f"Push fehlgeschlagen: {e}")
        return 0
    status["stops"][eintrag["symbol"]]["gemeldet"] = st["stop"]
    return 1


def grenzen_kurz(gr):
    teile = []
    for k in ("kauf_unter", "ausbruch_ueber", "stop_unter", "verkauf_ueber"):
        if k in gr:
            teile.append(f"{BEGRIFFE[k]} {gr[k]}")
    return " | ".join(teile)


def lage_kurz(info):
    lage = info.get("nachrichtenlage") or {}
    if not lage:
        return ""
    t = f"News: {lage.get('stimmung', 'neutral')}"
    if lage.get("ereignisse"):
        t += " (" + ", ".join(lage["ereignisse"][:2]) + ")"
    return t


def merke_gesehen(status, sym, schlagzeilen):
    """Merkt sich gesehene Schlagzeilen. Gibt die neuen zurueck (leer beim allerersten Mal)."""
    gesehen = status.setdefault("gesehen", {})
    erstmal = sym not in gesehen
    alt = gesehen.get(sym, [])
    neu = [x for x in schlagzeilen if x["id"] not in alt]
    gesehen[sym] = list(dict.fromkeys(alt + [x["id"] for x in schlagzeilen]))[-300:]
    return [] if erstmal else neu


def yahoo_link(sym):
    return "https://finance.yahoo.com/quote/" + urllib.parse.quote(sym)


def befehl_check(cfg, watchlist, status, still=False):
    aktiv = status.setdefault("aktiv", {})
    gesendet = 0
    for eintrag in watchlist:
        sym = eintrag["symbol"]
        name = eintrag.get("name") or status.get("grenzen", {}).get(sym, {}).get("name") or sym
        try:
            kontext = hole_kontext(eintrag, name)
            daten, info = aktualisiere_grenzen(eintrag, status, kontext)
        except Exception as e:
            print(f"{sym}: Fehler beim Abruf ({e})")
            continue
        kurs = daten["kurs"]

        # Sofort-Hinweis bei neuen wichtigen Meldungen (max. 24 h alt)
        neue = [x for x in merke_gesehen(status, sym, kontext["schlagzeilen"])
                if x["wichtig"] and x["alter_h"] <= 24]
        if neue:
            zeilen_n = []
            for x in neue[:4]:
                art = ", ".join(N.EREIGNISSE[e][3] for e in x["ereignisse"] if N.EREIGNISSE[e][2])
                zeilen_n.append(f"- [{art}] {x['titel']}" + (f" ({x['quelle']})" if x["quelle"] else ""))
            lage = info["nachrichtenlage"]
            nachricht = "\n".join(zeilen_n)
            nachricht += f"\nNachrichtenlage: {lage['stimmung']} (Wert {lage['score']})"
            nachricht += f"\nKurs {runde(kurs)} {daten['waehrung']}"
            if depot_text(eintrag, kurs):
                nachricht += "\n" + depot_text(eintrag, kurs)
            if info.get("neu_berechnet"):
                nachricht += "\nGrenzen angepasst: " + grenzen_kurz(info["grenzen"])
                if info.get("anpassungen"):
                    nachricht += "\n" + "; ".join(info["anpassungen"])
            nachricht += "\n" + HINWEIS.replace("Technische Faustregel", "Automatische Stichwort-Auswertung")
            stark = any(abs(N.EREIGNISSE[e][1]) >= 2 for x in neue for e in x["ereignisse"])
            print(f"MELDUNG {name}: {len(neue)} neue wichtige Schlagzeile(n)")
            if not still:
                try:
                    sende_push(cfg, f"Wichtige Meldung: {name}", nachricht,
                               "high" if stark else "default", "newspaper", neue[0]["link"])
                    gesendet += 1
                except Exception as e:
                    print(f"Push fehlgeschlagen: {e}")
        gesendet += melde_stop_anheben(cfg, eintrag, info, status, still)
        for schluessel, grenze in info["grenzen"].items():
            if schluessel not in ALARM_TEXTE or grenze is None:
                continue
            titel, richtung, text, prio, tag = ALARM_TEXTE[schluessel]
            erreicht = kurs <= grenze if richtung == "unter" else kurs >= grenze
            key = f"{sym}:{schluessel}"
            if erreicht and not aktiv.get(key):
                aktiv[key] = jetzt().isoformat(timespec="minutes")
                nachricht = (f"{text}\nKurs {runde(kurs)} {daten['waehrung']} | {BEGRIFFE[schluessel]} {grenze}\n")
                if daten.get("original_waehrung") not in ("EUR", None):
                    nachricht += f"(umgerechnet aus {daten['original_waehrung']}, Kurs {daten['wechselkurs']:.4f})\n"
                if depot_text(eintrag, kurs):
                    nachricht += depot_text(eintrag, kurs) + "\n"
                nachricht += f"Trend: {info['kennzahlen']['trend']}, RSI {info['kennzahlen']['rsi']}"
                if info["signale"]:
                    nachricht += "\nHinweise: " + ", ".join(info["signale"])
                if lage_kurz(info):
                    nachricht += "\n" + lage_kurz(info)
                if info.get("anpassungen"):
                    nachricht += "\nBerücksichtigt: " + "; ".join(info["anpassungen"])
                if cfg.get("news_in_alarm"):
                    for n in kontext["schlagzeilen"][:2]:
                        nachricht += "\n- " + n["titel"]
                nachricht += "\n" + HINWEIS
                print(f"ALARM {name}: {titel} {kurs} / {grenze}")
                if not still:
                    try:
                        sende_push(cfg, f"{titel}: {name}", nachricht, prio, tag, yahoo_link(sym))
                        gesendet += 1
                    except Exception as e:
                        print(f"Push fehlgeschlagen: {e}")
                        del aktiv[key]
            elif not erreicht and aktiv.get(key):
                del aktiv[key]  # Kurs hat die Zone verlassen -> Alarm wieder scharf
    status["letzter_check"] = jetzt().isoformat(timespec="minutes")
    print(f"Check fertig, {gesendet} Alarm(e) gesendet.")


def befehl_vorschlag(cfg, watchlist, status, push=True):
    zeilen = []
    for eintrag in watchlist:
        sym = eintrag["symbol"]
        name = eintrag.get("name") or status.get("grenzen", {}).get(sym, {}).get("name") or sym
        try:
            kontext = hole_kontext(eintrag, name)
            daten, info = aktualisiere_grenzen(eintrag, status, kontext, erzwingen=True)
        except Exception as e:
            print(f"{sym}: Fehler beim Abruf ({e})")
            continue
        merke_gesehen(status, sym, kontext["schlagzeilen"])
        melde_stop_anheben(cfg, eintrag, info, status, not push)
        zeilen.append((eintrag, dict(info, news=kontext["schlagzeilen"][:6])))

    # Konsole
    print(f"\n{'Aktie':<22}{'Kurs':>10}{'Trend':>12}{'RSI':>6}   Grenzen")
    for eintrag, info in zeilen:
        kz = info["kennzahlen"]
        gr = ", ".join(f"{k}={v}" for k, v in info["grenzen"].items())
        name = (eintrag.get("name") or info["name"])[:21]
        print(f"{name:<22}{kz['kurs']:>10}{kz['trend']:>12}{(kz['rsi'] or 0):>6}   {gr}")
        extra = [lage_kurz(info)] + info.get("signale", []) + info.get("anpassungen", [])
        print(" " * 22 + "  " + " · ".join(x for x in extra if x))
    print("\n" + HINWEIS)

    schreibe_bericht(zeilen, cfg)
    print(f"Bericht: {BERICHT_DATEI}")

    if push and zeilen:
        def block(eintrag, info):
            gr = info["grenzen"]
            name = eintrag.get("name") or info["name"]
            kurs = info["kennzahlen"]["kurs"]
            zeile = f"{name}: {kurs} {info['waehrung']}"
            if eintrag.get("einstand"):
                zeile += f" ({(kurs / eintrag['einstand'] - 1) * 100:+.1f} % seit Kauf)"
            zeile += "\n   " + grenzen_kurz(gr)
            if info.get("stop_info"):
                st = info["stop_info"]
                zeile += f" ({KLASSEN_NAME[st['klasse']]}, {st['phase']})"
            extra = [lage_kurz(info)] + [x for x in info.get("signale", []) if x.startswith("Quartalszahlen")]
            extra = [x for x in extra if x and x != "News: neutral"]
            if extra:
                zeile += "\n   " + " · ".join(extra)
            return zeile
        depot = [block(e, i) for e, i in zeilen if e.get("einstand")]
        beob = [block(e, i) for e, i in zeilen if not e.get("einstand")]
        text = []
        if depot:
            text.append("IM DEPOT")
            text += depot
        if beob:
            text.append("\nBEOBACHTUNG")
            text += beob
        text.append("\n" + HINWEIS)
        try:
            sende_push(cfg, "Preisalarme: Tagesüberblick", "\n".join(text), "default", "clipboard")
        except Exception as e:
            print(f"Push fehlgeschlagen: {e}")


def schreibe_bericht(zeilen, cfg):
    def esc(s):
        return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    namen = BEGRIFFE
    karten = []
    zeilen = sorted(zeilen, key=lambda z: not z[0].get("einstand"))
    for nr, (eintrag, info) in enumerate(zeilen):
        if nr == 0 or bool(eintrag.get("einstand")) != bool(zeilen[nr - 1][0].get("einstand")):
            karten.append("<h1>Im Depot</h1>" if eintrag.get("einstand") else "<h1>Beobachtung</h1>")
        kz = info["kennzahlen"]
        name = eintrag.get("name") or info["name"]
        gr = "".join(f"<tr><td>{namen.get(k, k)}</td><td class=n>{v} {esc(info['waehrung'])}</td></tr>"
                     for k, v in info["grenzen"].items())
        def marke(n):
            arten = [N.EREIGNISSE[e][3] for e in n.get("ereignisse", [])]
            farbe = "#1a7f37" if n.get("punkte", 0) > 0 else "#b42318" if n.get("punkte", 0) < 0 else "#667"
            return f"<b style='color:{farbe}'>[{esc(', '.join(arten))}]</b> " if arten else ""
        news = "".join(f"<li>{marke(n)}<a href='{esc(n['link'])}'>{esc(n['titel'])}</a>"
                       f" <small>{esc(n.get('quelle', ''))}, vor {n.get('alter_h', '?')} h</small></li>"
                       for n in info.get("news", []))
        lage = info.get("nachrichtenlage") or {}
        anp = "; ".join(info.get("anpassungen", [])) or "keine"
        sig = ", ".join(info["signale"]) or "keine"
        karten.append(f"""
<section>
  <h2>{esc(name)} <small>{esc(eintrag['symbol'])}</small></h2>
  <p class=kurs>{kz['kurs']} {esc(info['waehrung'])} · Trend <b>{kz['trend']}</b> · RSI {kz['rsi']}</p>
  {f"<p class=kurs><b>{esc(depot_text(eintrag, kz['kurs']))}</b></p>" if eintrag.get("einstand") else ""}
  {f"<p class=klein>Stop-Loss: {esc(KLASSEN_NAME[info['stop_info']['klasse']])} · {esc(info['stop_info']['phase'])} · Höchstkurs seit Kauf {runde(info['stop_info']['hoechst'])} · Schwankung {kz.get('vola')} % p.a.</p>" if info.get("stop_info") else ""}
  <table>{gr}</table>
  <p class=klein>SMA50 {kz['sma50']} · SMA200 {kz['sma200']} · ATR {kz['atr']} ·
  60T-Spanne {kz['tief60']} – {kz['hoch60']} · 52W {kz['tief52']} – {kz['hoch52']}<br>Hinweise: {esc(sig)}<br>
  Nachrichtenlage: <b>{esc(lage.get('stimmung', '-'))}</b> (Wert {lage.get('score', '-')}, {lage.get('anzahl', 0)} Meldungen)
  · Grenzen angepasst: {esc(anp)}</p>
  <ul>{news}</ul>
</section>""")
    html = f"""<!DOCTYPE html><html lang=de><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Preisalarme</title><style>
body{{font-family:-apple-system,system-ui,sans-serif;margin:0;padding:16px;background:#f6f7f9;color:#1d2430}}
section{{background:#fff;border-radius:12px;padding:14px 16px;margin:0 0 14px;box-shadow:0 1px 3px #0001}}
h1{{font-size:1.3em}} h2{{font-size:1.1em;margin:0 0 4px}} small{{color:#778;font-weight:normal}}
table{{width:100%;border-collapse:collapse}} td{{padding:5px 0;border-bottom:1px solid #eee}}
.n{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600}}
.kurs{{margin:0 0 8px}} .klein{{font-size:.8em;color:#667}} ul{{padding-left:18px;font-size:.85em}}
.hinweis{{font-size:.8em;color:#a33}}</style></head><body>
<p><b>Preisalarme · {jetzt().strftime('%d.%m.%Y %H:%M')}</b></p>
<p class=hinweis>{HINWEIS} Kurse von Yahoo Finance, können verzögert sein.</p>
{''.join(karten)}
</body></html>"""
    with open(BERICHT_DATEI, "w", encoding="utf-8") as f:
        f.write(html)


def main():
    befehl = sys.argv[1] if len(sys.argv) > 1 else "check"
    cfg = lade_config()
    watchlist = lade_json(WATCHLIST_DATEI, [])
    status = lade_json(STATUS_DATEI, {})

    if befehl == "test":
        sende_push(cfg, "Aktien-Preisalarm verbunden",
                   "Wenn du das liest, kommen deine Preisalarme an. " + HINWEIS, "high", "white_check_mark")
        ziel = cfg["ntfy_topic"] if cfg.get("versand") == "ntfy" else cfg.get("imessage_empfaenger")
        print(f"Test-Nachricht per {cfg.get('versand')} an {ziel} gesendet.")
        return
    if befehl == "kanal":
        print(cfg["ntfy_topic"])
        return
    if befehl == "kurs":
        for sym in sys.argv[2:]:
            try:
                d = hole_kurse(sym)
                print(f"{sym}: {d['name']} {runde(d['kurs'])} EUR (Original {d['original_waehrung']})")
            except Exception as e:
                print(f"{sym}: FEHLER {e}")
        return
    if befehl == "analyse":
        # Kennzahlen und Grenzen beliebiger Aktien, ohne Push und ohne Eintrag in die Watchlist
        for sym in sys.argv[2:]:
            try:
                d = hole_kurse(sym)
                erg = berechne_grenzen(d, {"symbol": sym})
                print(f"ANALYSE {sym} | {d['name']} | {d['kurs_zeit']} | Schluss {[(k['t'][5:], runde(k['c'])) for k in d['kerzen'][-6:]]} | {json.dumps(erg, ensure_ascii=False, default=str)}")
            except Exception as ex:
                print(f"ANALYSE {sym}: FEHLER {ex}")
        return
    if befehl == "suche":
        q = " ".join(sys.argv[2:])
        d = json.loads(http_get("https://query2.finance.yahoo.com/v1/finance/search?quotesCount=10&newsCount=0&q="
                                + urllib.parse.quote(q)))
        for x in d.get("quotes", []):
            print(f"TREFFER {x.get('symbol')} | {x.get('shortname') or x.get('longname')} | {x.get('exchange')} | {x.get('quoteType')}")
        return
    if befehl == "klassen":
        for e in watchlist:
            try:
                d = hole_kurse(e["symbol"])
                v = berechne_grenzen(d, e)["kennzahlen"]["vola"]
                print(f"KLASSE {e.get('name')}: Schwankung {v} % -> {schwankungsklasse(e, v)}")
            except Exception as ex:
                print(f"KLASSE {e.get('name')}: FEHLER {ex}")
        return
    if befehl == "termine":
        for sym in sys.argv[2:] or ["SAP.DE", "AAPL"]:
            print(sym, N.hole_termine(sym), N._yahoo.get("fehler", ""), N._yahoo.get("fehler_nasdaq", ""))
        print("Versuche:", N._yahoo.get("versuche"))
        return
    if befehl == "news":
        schlag = N.hole_schlagzeilen(" ".join(sys.argv[2:]) or "DAX", ("de", "en"))
        for n in schlag:
            print(f"{n['punkte']:+5.1f} {n['alter_h']:5.1f}h {','.join(n['ereignisse']) or '-':<25} {n['titel']}")
        print(N.fasse_zusammen(schlag))
        return
    if not watchlist:
        print("watchlist.json ist leer.")
        return
    t = jetzt()
    if "--nur-handelszeit" in sys.argv:
        # Xetra 9:00-17:30, US-Boersen 15:30-22:00 (Berliner Zeit), Mo-Fr
        minuten = t.hour * 60 + t.minute
        if t.weekday() >= 5 or not (8 * 60 + 55 <= minuten <= 22 * 60 + 10):
            print(f"{t:%a %H:%M} Berliner Zeit: ausserhalb der Handelszeit, nichts zu tun.")
            return
    if "--nur-um" in sys.argv:
        stunde = int(sys.argv[sys.argv.index("--nur-um") + 1])
        if t.weekday() >= 5 or t.hour != stunde:
            print(f"{t:%a %H:%M} Berliner Zeit: Tagesueberblick nur werktags um {stunde} Uhr.")
            return
    if befehl == "vorschlag":
        befehl_vorschlag(cfg, watchlist, status, push="--ohne-push" not in sys.argv)
    elif befehl == "check":
        befehl_check(cfg, watchlist, status, still="--still" in sys.argv)
    else:
        print(__doc__)
        return
    speichere_json(STATUS_DATEI, status)


if __name__ == "__main__":
    main()
