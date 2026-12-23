"""Lädt Seiten: unter eigenem Namen, langsam und nur, wo robots.txt es erlaubt."""
from __future__ import annotations

import html
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

NAME = "stellenmonitor/1.0 (+https://github.com/moschle/stellenmonitor)"
GRENZE = 80_000_000             # der Feed von service.bund.de ist größer als man denkt
PAUSE = 1.0                     # Sekunden zwischen zwei Abrufen beim selben Server

_regeln: dict[str, urllib.robotparser.RobotFileParser] = {}
_zuletzt: dict[str, float] = {}


class Gesperrt(Exception):
    pass


def _lade(url: str, kopf: dict | None = None) -> tuple[bytes, str, str]:
    server = urllib.parse.urlsplit(url).netloc
    warten = _zuletzt.get(server, 0) + PAUSE - time.monotonic()
    if warten > 0:
        time.sleep(warten)
    anfrage = urllib.request.Request(url, headers={"User-Agent": NAME, "Accept-Language": "de,en;q=0.7", **(kopf or {})})
    try:
        with urllib.request.urlopen(anfrage, timeout=30) as r:
            daten = r.read(GRENZE + 1)
            if len(daten) > GRENZE:
                raise ValueError("Antwort zu groß")
            return daten, r.headers.get_content_type(), r.headers.get_content_charset() or ""
    finally:
        _zuletzt[server] = time.monotonic()


def erlaubt(url: str) -> bool:
    teile = urllib.parse.urlsplit(url)
    basis = f"{teile.scheme}://{teile.netloc}"
    if basis not in _regeln:
        regeln = urllib.robotparser.RobotFileParser()
        try:
            daten, art, _ = _lade(basis + "/robots.txt")
            regeln.parse(daten.decode("utf-8", "replace").splitlines() if art == "text/plain" else [])
        except (urllib.error.URLError, OSError, ValueError):
            regeln.parse([])            # keine Regeln; ist der Server weg, scheitert gleich die Seite selbst
        _regeln[basis] = regeln
    return _regeln[basis].can_fetch("stellenmonitor", url)


def hole(url: str, kopf: dict | None = None, regeln: bool = True) -> tuple[bytes, str, str]:
    """Daten, Medientyp, Zeichensatz. Ein zweiter Versuch, wenn Netz oder Server stolpern."""
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"keine Webadresse: {url}")
    if regeln and not erlaubt(url):
        raise Gesperrt("robots.txt erlaubt das nicht")
    try:
        return _lade(url, kopf)
    except urllib.error.HTTPError as e:
        if e.code < 500:
            raise
    except (urllib.error.URLError, OSError):
        pass
    time.sleep(3 * PAUSE)
    return _lade(url, kopf)


def text(daten: bytes, zeichensatz: str) -> str:
    for z in (zeichensatz, "utf-8"):
        try:
            return daten.decode(z)
        except (UnicodeDecodeError, LookupError):
            continue
    return daten.decode("cp1252", "replace")


def klartext(roh: str) -> str:
    roh = re.sub(r"(?is)<(script|style|nav|header|footer|noscript)\b[^>]*>.*?</\1>|<!--.*?-->", " ", roh)
    roh = html.unescape(re.sub(r"<[^>]+>", " ", roh))
    return re.sub(r"\s+", " ", re.sub("[\u200b-\u200f\u00ad\ufeff]", "", roh)).strip()
