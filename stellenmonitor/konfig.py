"""Liest stellenmonitor.toml und .env und sagt deutlich, was daran nicht stimmt."""
from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from zoneinfo import ZoneInfo

SCHLUESSEL = {
    "": {"profil", "ab", "hoechstens", "ab_stichwort", "ausschluss", "zeitzone", "daten", "stichwort", "quelle",
         "claude", "mail"},
    "stichwort": {"punkte", "begriffe"},
    "quelle": {"name", "art", "url", "muster", "seiten", "nur", "suche", "ort", "umkreis", "tage"},
    "claude": {"modell", "aufwand"},
    "mail": {"smtp", "smtp_port", "absender", "an"},
}
ARTEN = {"feed": ("url",), "seite": ("url", "muster"), "arbeitsagentur": ("suche",)}


class KonfigFehler(Exception):
    pass


def lies_env(pfad: Path) -> None:
    """Zeilen der Form NAME=Wert. Was schon in der Umgebung steht, gilt."""
    if not pfad.exists():
        return
    for zeile in pfad.read_text(encoding="utf-8").splitlines():
        zeile = zeile.strip()
        if not zeile or zeile.startswith("#") or "=" not in zeile:
            continue
        name, wert = zeile.removeprefix("export ").split("=", 1)
        wert = wert.strip()
        if len(wert) > 1 and wert[0] == wert[-1] and wert[0] in "\"'":
            wert = wert[1:-1]
        os.environ.setdefault(name.strip(), wert)


def geheim(name: str) -> str:
    wert = os.environ.get(name, "").strip()
    if not wert:
        raise KonfigFehler(f"{name} fehlt (in .env oder in der Umgebung)")
    return wert


def begriff(text: str) -> re.Pattern:
    """„lektor*“ findet Lektorat und Lektorin, „*pädagog*“ auch Sozialpädagogik, sonst ganze Wörter."""
    kern = r"\s+".join(re.escape(w).replace(r"\*", r"\w*") for w in text.split())
    return re.compile(rf"(?<!\w){kern}(?!\w)", re.I)


def _pruefe(tabelle, wo: str) -> None:
    if not isinstance(tabelle, dict):
        raise KonfigFehler(f"[{wo}] muss eine Tabelle sein")
    fremd = set(tabelle) - SCHLUESSEL[wo]
    if fremd:
        raise KonfigFehler(f"unbekannt: {', '.join(sorted(fremd))} in [{wo or 'oberste Ebene'}]")


def lade(pfad: Path) -> dict:
    try:
        c = tomllib.loads(pfad.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise KonfigFehler(f"{pfad} fehlt; stellenmonitor.beispiel.toml kopieren und anpassen") from None
    except tomllib.TOMLDecodeError as e:
        raise KonfigFehler(f"{pfad}: {e}") from None
    _pruefe(c, "")
    for name in ("claude", "mail"):
        _pruefe(c.setdefault(name, {}), name)
    for name in ("quelle", "stichwort"):
        if not isinstance(c.setdefault(name, []), list):
            raise KonfigFehler(f"[[{name}]] mit zwei Klammern schreiben")
        for t in c[name]:
            _pruefe(t, name)
    if not c["quelle"]:
        raise KonfigFehler("mindestens eine [[quelle]] ist nötig")
    for q in c["quelle"]:
        if not q.get("name") or q.get("art") not in ARTEN:
            raise KonfigFehler(f"jede [[quelle]] braucht name und art ({', '.join(ARTEN)})")
        for feld in ARTEN[q["art"]]:
            if not q.get(feld):
                raise KonfigFehler(f"Quelle {q['name']} braucht {feld}")
        for feld in ("muster", "nur"):
            try:
                re.compile(q.get(feld, ""))
            except re.error as e:
                raise KonfigFehler(f"Quelle {q['name']}, {feld}: {e}") from None
    namen = [q["name"] for q in c["quelle"]]
    if len(set(namen)) < len(namen):
        raise KonfigFehler("zwei Quellen heißen gleich")
    for s in c["stichwort"]:
        if not isinstance(s.get("punkte"), int) or not isinstance(s.get("begriffe"), list):
            raise KonfigFehler("jedes [[stichwort]] braucht punkte = Zahl und begriffe = [\"…\"]")
        s["muster"] = [begriff(b) for b in s["begriffe"]]
    c["ausschluss"] = [begriff(b) for b in c.get("ausschluss", [])]
    c["profil"] = c.get("profil", "").strip()
    c.setdefault("ab", 6)
    c.setdefault("ab_stichwort", 3)
    c.setdefault("hoechstens", 60)
    try:
        c["tz"] = ZoneInfo(c.get("zeitzone", "Europe/Berlin"))
    except Exception:
        raise KonfigFehler(f"unbekannte Zeitzone {c['zeitzone']}") from None
    c["daten"] = pfad.resolve().parent / c.get("daten", "daten")
    c["claude"].setdefault("modell", "claude-haiku-5-5")
    c["claude"].setdefault("aufwand", "low")
    return c
