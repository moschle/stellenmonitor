"""Holt Stellen. Jede Quelle liefert Einträge mit id, titel, url, text, quelle.

Findet eine Quelle gar nichts, ist das ein Fehler und kein leerer Tag: Meist hat sich die Seite geändert.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import urllib.parse
from datetime import date, timedelta
from html.parser import HTMLParser

import feedparser

from . import netz

BA = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
BA_KOPF = {"X-API-Key": "jobboerse-jobsuche"}       # der öffentliche Schlüssel der Jobsuche, kein Geheimnis


# Beiwerk um den Titel, meist für Vorleseprogramme: „Lesen Sie den Artikel: … mehr“
BEIWERK = re.compile(r"^(lesen sie (den artikel|mehr)|weiterlesen|mehr (über|zu|erfahren))\s*:?\s+|\s+(mehr|weiterlesen)$", re.I)


class NichtsGefunden(Exception):
    pass


def _feed(q: dict, heute: date) -> list[dict]:
    daten, _, _ = netz.hole(q["url"], regeln=False)     # ein Feed ist zum Abholen da
    return [{"id": e.get("id") or e["link"], "titel": netz.klartext(e.get("title", "")),
             "url": urllib.parse.urljoin(q["url"], e["link"]), "text": netz.klartext(e.get("summary", ""))[:1500]}
            for e in feedparser.parse(daten).entries if e.get("link")]


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.offen = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "a" and (ziel := dict(attrs).get("href")):
            self.offen = [ziel, "", dict(attrs).get("title") or ""]

    def handle_data(self, daten):
        if self.offen:
            self.offen[1] += " " + daten

    def handle_endtag(self, tag):
        if tag == "a" and self.offen:
            self.links.append(self.offen)
            self.offen = None


def _links(adresse: str, muster: re.Pattern) -> dict[str, dict]:
    daten, _, zeichensatz = netz.hole(adresse)
    p = _Links()
    p.feed(netz.text(daten, zeichensatz))
    treffer = {}
    for ziel, text, titel in p.links:
        url = urllib.parse.urldefrag(urllib.parse.urljoin(adresse, ziel))[0]
        name = BEIWERK.sub("", netz.klartext(text))
        if len(name) < 12:                              # „mehr“, „PDF“, „hier“
            name = netz.klartext(titel) or urllib.parse.unquote(url.rstrip("/").rsplit("/", 1)[-1])
            name = re.sub(r"\.\w{2,4}$", "", name).replace("-", " ").replace("_", " ")
        if muster.search(url) and len(name) > len(treffer.get(url, {}).get("titel", "")):
            treffer[url] = {"id": url, "titel": name[:250], "url": url, "text": ""}
    return treffer


def _seite(q: dict, heute: date) -> list[dict]:
    muster = re.compile(q["muster"])
    treffer = _links(q["url"], muster)
    for n in range(2, q.get("seiten", 1) + 1):
        neu = _links(q["url"] + ("&" if "?" in q["url"] else "?") + f"page={n}", muster)
        if not set(neu) - set(treffer):
            break
        treffer = {**neu, **treffer}
    return list(treffer.values())


def _arbeitsagentur(q: dict, heute: date) -> list[dict]:
    basis, treffer, seit = os.environ.get("ARBEITSAGENTUR_URL", BA), {}, (heute - timedelta(q.get("tage", 21))).isoformat()
    for was in q["suche"]:
        felder = {"was": was, "angebotsart": 1, "size": 100, "page": 1}
        if q.get("ort"):
            felder |= {"wo": q["ort"], "umkreis": q.get("umkreis", 25)}
        daten, _, _ = netz.hole(f"{basis}/pc/v6/jobs?{urllib.parse.urlencode(felder)}", BA_KOPF, regeln=False)
        for s in json.loads(daten).get("ergebnisliste") or []:
            nr = s.get("referenznummer")
            if not nr or (s.get("datumErsteVeroeffentlichung") or "9999") < seit:
                continue
            orte = ", ".join(o for o in ((l.get("adresse") or {}).get("ort") for l in s.get("stellenlokationen") or []) if o)
            teile = [s.get("hauptberuf"), s.get("firma"), orte[:200], "Vollzeit" if s.get("arbeitszeitVollzeit") else ""]
            treffer[nr] = {"id": f"arbeitsagentur:{nr}", "titel": s.get("stellenangebotsTitel") or s.get("hauptberuf") or "",
                           "url": f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{urllib.parse.quote(nr)}",
                           "text": " · ".join(t for t in teile if t), "nr": nr}
    return list(treffer.values())


def hole(q: dict, heute: date) -> list[dict]:
    stellen = {"feed": _feed, "seite": _seite, "arbeitsagentur": _arbeitsagentur}[q["art"]](q, heute)
    if not stellen and q["art"] != "arbeitsagentur":    # dort kann eine enge Suche wirklich leer sein
        raise NichtsGefunden("Seite geladen, aber keine Stelle gefunden; stimmt die Adresse oder das Muster noch?")
    if q.get("nur"):
        stellen = [s for s in stellen if re.search(q["nur"], s["titel"], re.I)]
    for s in stellen:
        s["quelle"] = q["name"]
    return [s for s in stellen if s["titel"]]


# --- Der ganze Ausschreibungstext ------------------------------------------------------------

def _beschreibung(knoten) -> str:
    """Sucht in verschachtelten JSON-Daten das längste Feld, das eine Beschreibung ist."""
    if isinstance(knoten, dict):
        eigene = [v for k, v in knoten.items() if isinstance(v, str) and re.search("beschreibung|description", k, re.I)]
        return max(eigene + [_beschreibung(v) for v in knoten.values()], key=len, default="")
    if isinstance(knoten, list):
        return max(map(_beschreibung, knoten), key=len, default="")
    return ""


def _strukturiert(seite: str) -> dict:
    """Viele Stellenseiten tragen die Angaben für Suchmaschinen maschinenlesbar mit (schema.org/JobPosting)."""
    for block in re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', seite):
        try:
            daten = json.loads(block, strict=False)
        except ValueError:
            continue
        kandidaten = daten if isinstance(daten, list) else [daten, *(daten.get("@graph") or [])] if isinstance(daten, dict) else []
        for k in kandidaten:
            if isinstance(k, dict) and "JobPosting" in str(k.get("@type")):
                return k
    return {}


def _pdf(daten: bytes) -> str:
    import io

    from pypdf import PdfReader
    return netz.klartext(" ".join(s.extract_text() or "" for s in PdfReader(io.BytesIO(daten)).pages[:5]))


def lies_ganz(s: dict, zeichen: int = 6000) -> None:
    """Ergänzt text und frist. Geht das nicht, bleibt es bei dem, was die Übersicht hergab."""
    try:
        if s.get("nr"):
            nr = base64.b64encode(s["nr"].encode()).decode()
            daten, _, _ = netz.hole(f"{os.environ.get('ARBEITSAGENTUR_URL', BA)}/pc/v4/jobdetails/{urllib.parse.quote(nr)}",
                                    BA_KOPF, regeln=False)
            ganz = netz.klartext(_beschreibung(json.loads(daten)))
        else:
            daten, art, zeichensatz = netz.hole(s["url"])
            if art == "application/pdf" or daten[:4] == b"%PDF":
                ganz = _pdf(daten)
            else:
                seite = netz.text(daten, zeichensatz)
                angaben = _strukturiert(seite)
                s["frist"] = str(angaben.get("validThrough") or "")[:10]
                ganz = netz.klartext(netz.klartext(str(angaben.get("description") or "")))  # oft doppelt verpackt
                if len(ganz) < 400:
                    ganz = netz.klartext(seite)
                    m = re.search(r"Ihre Aufgaben|Aufgabengebiet|Aufgaben|Wir suchen|Ihr Profil|Your tasks|Responsibilities", ganz)
                    ganz = ganz[max(0, m.start() - 1500):] if m else ganz
    except Exception as e:
        print(f"  {s['url']}: {type(e).__name__}: {e}", file=sys.stderr)
        return
    if len(ganz) > len(s["text"]):
        s["text"] = (s["text"] + " | " + ganz if s["text"] else ganz)[:zeichen]
