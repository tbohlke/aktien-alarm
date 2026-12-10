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


def hole_kurse(symbol):
    """Tageskerzen der letzten 1 Jahr + aktueller Kurs von Yahoo Finance."""
    pfad = "/v8/finance/chart/" + urllib.parse.quote(symbol) + "?range=1y&interval=1d"
    try:
        daten = json.loads(http_get("https://query1.finance.yahoo.com" + pfad))
    except Exception:
        daten = json.loads(http_get("https://query2.finance.yahoo.com" + pfad))
    res = daten["chart"]["result"][0]
    meta = res["meta"]
    q = res["indicators"]["quote"][0]
    kerzen = []
    for i in range(len(res.get("timestamp", []))):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c):
            continue
        kerzen.append({"o": o, "h": h, "l": l, "c": c})
    return {
        "symbol": symbol,
        "name": meta.get("longName") or meta.get("shortName") or symbol,
        "waehrung": meta.get("currency", ""),
        "kurs": meta.get("regularMarketPrice") or kerzen[-1]["c"],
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


def berechne_grenzen(daten, eintrag):
    """Leitet Kauf-/Verkaufsgrenzen aus einfachen technischen Regeln ab.

    Ohne Bestand (Kauf-Modus):
      kauf_unter   = Einstiegszone: naechste Unterstuetzung unter dem Kurs
                     (20-Tage-Tief oder SMA50), mindestens 1 ATR unter Kurs
      ausbruch_ueber = 60-Tage-Hoch + 0,25 ATR (Kauf auf Ausbruch, nur im Aufwaertstrend)
    Mit Bestand (einstand angegeben):
      stop_unter   = max(Einstand - 2 ATR, Kurs - 2,5 ATR)   (nachgezogener Stopp)
      verkauf_ueber = Kursziel: max(60-Tage-Hoch, Einstand + 3 ATR)
    Manuelle Werte in der Watchlist haben immer Vorrang.
    """
    k = daten["kerzen"]
    closes = [x["c"] for x in k]
    kurs = daten["kurs"]
    a = atr(k) or kurs * 0.02
    s20, s50, s200 = sma(closes, 20), sma(closes, 50), sma(closes, 200)
    r = rsi(closes)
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
        g["stop_unter"] = max(einstand - 2 * a, kurs - 2.5 * a)
        g["verkauf_ueber"] = max(hoch60, einstand + 3 * a)
        if g["verkauf_ueber"] <= kurs:  # Ziel schon erreicht -> naechstes Ziel
            g["verkauf_ueber"] = kurs + 2 * a
    else:
        kandidaten = [x for x in (tief20, s50) if x and x < kurs - a]
        g["kauf_unter"] = max(kandidaten) if kandidaten else kurs - 1.5 * a
        if trend == "aufwaerts":
            g["ausbruch_ueber"] = max(hoch60, kurs) + 0.25 * a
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

    return {
        "grenzen": {key: runde(v) for key, v in g.items()},
        "kennzahlen": {
            "kurs": runde(kurs), "atr": runde(a), "rsi": round(r, 1) if r else None,
            "sma20": runde(s20), "sma50": runde(s50), "sma200": runde(s200),
            "tief20": runde(tief20), "tief60": runde(tief60), "hoch60": runde(hoch60),
            "hoch52": runde(hoch52), "tief52": runde(tief52), "trend": trend,
        },
        "signale": signal,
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


def sende_ntfy(cfg, titel, text, prio="default", tags="chart_with_upwards_trend", link=None):
    url = cfg["ntfy_server"].rstrip("/") + "/" + cfg["ntfy_topic"]
    headers = {"Title": titel.encode("utf-8"), "Priority": prio, "Tags": tags,
               "Content-Type": "text/plain; charset=utf-8"}
    if link:
        headers["Click"] = link
    req = urllib.request.Request(url, data=text.encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status


SYMBOLE = {"green_circle": "🟢", "rocket": "🚀", "red_circle": "🔴", "moneybag": "💰",
           "clipboard": "📋", "white_check_mark": "✅"}


def sende_push(cfg, titel, text, prio="default", tags="chart_with_upwards_trend", link=None):
    if cfg.get("versand", "ntfy") == "imessage":
        return sende_imessage(cfg, (SYMBOLE.get(tags, "") + " " + titel).strip(), text, link)
    return sende_ntfy(cfg, titel, text, prio, tags, link)


# ---------------------------------------------------------------- Befehle

ALARM_TEXTE = {
    "kauf_unter": ("KAUF-Zone", "unter", "Kurs ist in die Kaufzone gefallen.", "high", "green_circle"),
    "ausbruch_ueber": ("AUSBRUCH", "ueber", "Kurs bricht ueber das 60-Tage-Hoch aus.", "high", "rocket"),
    "stop_unter": ("STOP-LOSS", "unter", "Kurs unter Stopp, Verlust begrenzen?", "urgent", "red_circle"),
    "verkauf_ueber": ("VERKAUF-Ziel", "ueber", "Kursziel erreicht, Gewinn mitnehmen?", "high", "moneybag"),
}


def aktualisiere_grenzen(eintrag, status, erzwingen=False):
    """Berechnet die Grenzen hoechstens einmal pro Tag neu, damit sie tagsueber stabil bleiben."""
    sym = eintrag["symbol"]
    heute = jetzt().date().isoformat()
    alt = status.setdefault("grenzen", {}).get(sym)
    daten = hole_kurse(sym)
    if erzwingen or not alt or alt.get("datum") != heute:
        ergebnis = berechne_grenzen(daten, eintrag)
        status["grenzen"][sym] = {"datum": heute, "name": daten["name"],
                                  "waehrung": daten["waehrung"], **ergebnis}
    else:
        status["grenzen"][sym]["kennzahlen"]["kurs"] = runde(daten["kurs"])
        # manuelle Werte aus der Watchlist sofort uebernehmen
        for schluessel in ALARM_TEXTE:
            if eintrag.get(schluessel) is not None:
                status["grenzen"][sym]["grenzen"][schluessel] = float(eintrag[schluessel])
    return daten, status["grenzen"][sym]


def yahoo_link(sym):
    return "https://finance.yahoo.com/quote/" + urllib.parse.quote(sym)


def befehl_check(cfg, watchlist, status, still=False):
    aktiv = status.setdefault("aktiv", {})
    gesendet = 0
    for eintrag in watchlist:
        sym = eintrag["symbol"]
        try:
            daten, info = aktualisiere_grenzen(eintrag, status)
        except Exception as e:
            print(f"{sym}: Fehler beim Abruf ({e})")
            continue
        kurs = daten["kurs"]
        name = eintrag.get("name") or info["name"]
        for schluessel, grenze in info["grenzen"].items():
            if schluessel not in ALARM_TEXTE or grenze is None:
                continue
            titel, richtung, text, prio, tag = ALARM_TEXTE[schluessel]
            erreicht = kurs <= grenze if richtung == "unter" else kurs >= grenze
            key = f"{sym}:{schluessel}"
            if erreicht and not aktiv.get(key):
                aktiv[key] = jetzt().isoformat(timespec="minutes")
                nachricht = (f"{text}\nKurs {runde(kurs)} {daten['waehrung']}, "
                             f"Grenze {grenze} ({'<=' if richtung == 'unter' else '>='}).\n"
                             f"Trend: {info['kennzahlen']['trend']}, RSI {info['kennzahlen']['rsi']}")
                if info["signale"]:
                    nachricht += "\nHinweise: " + ", ".join(info["signale"])
                if cfg.get("news_in_alarm"):
                    for n in hole_news(name, cfg.get("sprache_news", "de"), 2):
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
        try:
            daten, info = aktualisiere_grenzen(eintrag, status, erzwingen=True)
        except Exception as e:
            print(f"{sym}: Fehler beim Abruf ({e})")
            continue
        info["news"] = hole_news(eintrag.get("name") or info["name"], cfg.get("sprache_news", "de"), 3)
        zeilen.append((eintrag, info))

    # Konsole
    print(f"\n{'Aktie':<22}{'Kurs':>10}{'Trend':>12}{'RSI':>6}   Grenzen")
    for eintrag, info in zeilen:
        kz = info["kennzahlen"]
        gr = ", ".join(f"{k}={v}" for k, v in info["grenzen"].items())
        name = (eintrag.get("name") or info["name"])[:21]
        print(f"{name:<22}{kz['kurs']:>10}{kz['trend']:>12}{(kz['rsi'] or 0):>6}   {gr}")
    print("\n" + HINWEIS)

    schreibe_bericht(zeilen, cfg)
    print(f"Bericht: {BERICHT_DATEI}")

    if push and zeilen:
        text = []
        for eintrag, info in zeilen:
            gr = info["grenzen"]
            name = eintrag.get("name") or info["name"]
            teile = [f"{name} ({info['kennzahlen']['kurs']} {info['waehrung']})"]
            if "kauf_unter" in gr:
                teile.append(f"Kauf <= {gr['kauf_unter']}")
            if "ausbruch_ueber" in gr:
                teile.append(f"Ausbruch >= {gr['ausbruch_ueber']}")
            if "stop_unter" in gr:
                teile.append(f"Stop <= {gr['stop_unter']}")
            if "verkauf_ueber" in gr:
                teile.append(f"Ziel >= {gr['verkauf_ueber']}")
            text.append(" | ".join(teile))
        text.append(HINWEIS)
        try:
            sende_push(cfg, "Preisalarme: Tagesueberblick", "\n".join(text), "low", "clipboard")
        except Exception as e:
            print(f"Push fehlgeschlagen: {e}")


def schreibe_bericht(zeilen, cfg):
    def esc(s):
        return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    namen = {"kauf_unter": "Kauf unter", "ausbruch_ueber": "Ausbruch über",
             "stop_unter": "Stop-Loss unter", "verkauf_ueber": "Verkauf über",
             "stop_nach_kauf": "Stop nach Kauf (Orientierung)",
             "ziel_nach_kauf": "Ziel nach Kauf (Orientierung)"}
    karten = []
    for eintrag, info in zeilen:
        kz = info["kennzahlen"]
        name = eintrag.get("name") or info["name"]
        gr = "".join(f"<tr><td>{namen.get(k, k)}</td><td class=n>{v} {esc(info['waehrung'])}</td></tr>"
                     for k, v in info["grenzen"].items())
        news = "".join(f"<li><a href='{esc(n['link'])}'>{esc(n['titel'])}</a></li>"
                       for n in info.get("news", []))
        sig = ", ".join(info["signale"]) or "keine"
        karten.append(f"""
<section>
  <h2>{esc(name)} <small>{esc(eintrag['symbol'])}</small></h2>
  <p class=kurs>{kz['kurs']} {esc(info['waehrung'])} · Trend <b>{kz['trend']}</b> · RSI {kz['rsi']}</p>
  <table>{gr}</table>
  <p class=klein>SMA50 {kz['sma50']} · SMA200 {kz['sma200']} · ATR {kz['atr']} ·
  60T-Spanne {kz['tief60']} – {kz['hoch60']} · 52W {kz['tief52']} – {kz['hoch52']}<br>Hinweise: {esc(sig)}</p>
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
<h1>Preisalarme · {jetzt().strftime('%d.%m.%Y %H:%M')}</h1>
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
                   "Wenn du das liest, kommen deine Preisalarme an. " + HINWEIS, "default", "white_check_mark")
        ziel = cfg["ntfy_topic"] if cfg.get("versand") == "ntfy" else cfg.get("imessage_empfaenger")
        print(f"Test-Nachricht per {cfg.get('versand')} an {ziel} gesendet.")
        return
    if befehl == "kanal":
        print(cfg["ntfy_topic"])
        return
    if befehl == "news":
        for n in hole_news(" ".join(sys.argv[2:]) or "DAX", cfg.get("sprache_news", "de"), 8):
            print("-", n["titel"])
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
