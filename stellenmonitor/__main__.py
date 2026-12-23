"""stellenmonitor: neue Stellen holen, bewerten, die passenden verschicken."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from . import __version__, auswahl, claude, post, quellen
from .konfig import KonfigFehler, lade, lies_env

JE_FRAGE = 5            # Stellen je Anfrage an Claude
VERGESSEN = 120         # Tage, nachdem eine Stelle zuletzt zu sehen war


def lies_stand(ordner: Path) -> dict:
    pfad = ordner / "stand.json"
    return json.loads(pfad.read_text(encoding="utf-8")) if pfad.exists() else {"stellen": {}, "ausfaelle": []}


def schreib_stand(ordner: Path, stand: dict, heute: date) -> None:
    alt = (heute - timedelta(VERGESSEN)).isoformat()
    stand["stellen"] = {i: s for i, s in stand["stellen"].items() if s["gesehen"] >= alt}
    ordner.mkdir(parents=True, exist_ok=True)
    neu = ordner / "stand.json.neu"
    neu.write_text(json.dumps(stand, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(neu, ordner / "stand.json")


def sammle(c: dict, heute: date) -> tuple[list[dict], dict[str, str]]:
    stellen, ausfaelle = [], {}
    for q in c["quelle"]:
        try:
            neu = quellen.hole(q, heute)
            print(f"{q['name']}: {len(neu)}", file=sys.stderr)
            stellen += neu
        except Exception as e:
            print(f"{q['name']}: {type(e).__name__}: {e}", file=sys.stderr)
            ausfaelle[q["name"]] = str(e) or type(e).__name__
    return auswahl.ohne_dubletten(stellen), ausfaelle


def waehle(stellen: list[dict], stand: dict, c: dict, heute: date, sichere) -> tuple[list[dict], list[str]]:
    """Die neuen passenden Stellen und Hinweise für die Mail. Ergänzt stand["stellen"]."""
    bekannt, offen, hinweise = stand["stellen"], [], []
    for s in stellen:
        alt = next((bekannt[i] for i in s["ids"] if i in bekannt), None)
        for i in s["ids"]:
            bekannt[i] = {**(alt or {}), "gesehen": heute.isoformat()}
        if alt and alt.get("fertig"):
            continue
        ergebnis = None if auswahl.abgelaufen(s, heute) else auswahl.stichworte(s, c)
        if ergebnis is None:
            _fertig(s, bekannt)
        else:
            s["punkte"], s["stichworte"] = ergebnis
            offen.append(s)
    offen.sort(key=lambda s: -s["punkte"])

    if not (c["profil"] and claude.vorhanden()):
        if c["profil"]:
            hinweise.append("Ohne ANTHROPIC_API_KEY zählen nur die Stichwörter.")
        for s in offen:
            _fertig(s, bekannt)
        return [s for s in offen if s["punkte"] >= c["ab_stichwort"]], hinweise

    treffer, dran = [], offen[:c["hoechstens"]]
    for i in range(0, len(dran), JE_FRAGE):
        teil = dran[i:i + JE_FRAGE]
        for s in teil:
            quellen.lies_ganz(s)
        for s in [s for s in teil if auswahl.abgelaufen(s, heute)]:
            _fertig(s, bekannt)
            teil.remove(s)
        if not teil:
            continue
        try:
            urteile = auswahl.bewerte(teil, c, heute)
        except claude.ClaudeFehler as e:
            print(f"Claude: {e}", file=sys.stderr)
            hinweise.append(f"Claude hat nicht alles bewertet ({e}). Der Rest kommt beim nächsten Lauf dran.")
            break
        for s in teil:
            if s["id"] in urteile:
                s["bewertung"], s["punkte"] = urteile[s["id"]], urteile[s["id"]]["punkte"]
                passt = s["punkte"] >= c["ab"]
                _fertig(s, bekannt, offen=passt)
                treffer += [s] if passt else []
        sichere()       # Bewertetes ist bezahlt und wird nicht noch einmal gefragt
    if len(offen) > len(dran):
        hinweise.append(f"{len(offen) - len(dran)} weitere neue Stellen kommen bei den nächsten Läufen dran.")
    return sorted(treffer, key=lambda s: -s["punkte"]), hinweise


def _fertig(s: dict, bekannt: dict, offen: bool = False) -> None:
    """offen: ein Treffer, der erst als erledigt gilt, wenn die Mail draußen ist."""
    for i in s["ids"]:
        bekannt[i]["fertig"] = True
        if offen:
            bekannt[i]["treffer"] = {k: s[k] for k in ("titel", "url", "text", "quellen", "punkte", "bewertung")}
            bekannt[i]["treffer"]["text"] = ""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="stellenmonitor", description="Schickt neue Stellen, die zum eigenen Profil passen.")
    p.add_argument("-c", "--konfig", type=Path, default=Path("stellenmonitor.toml"))
    p.add_argument("--vorschau", type=Path, metavar="ORDNER", help="nur hineinschreiben, nichts verschicken, nichts merken")
    p.add_argument("--quellen", action="store_true", help="nur zeigen, was jede Quelle liefert")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args(argv)
    try:
        lies_env(a.konfig.resolve().parent / ".env")
        c = lade(a.konfig)
        zugang = None if a.vorschau or a.quellen else post.zugang(c)
        stand = lies_stand(c["daten"])
    except (KonfigFehler, ValueError, OSError) as e:
        print(f"stellenmonitor: {e}", file=sys.stderr)
        return 2
    heute = datetime.now(c["tz"]).date()

    stellen, ausfaelle = sammle(c, heute)
    if a.quellen:
        for q in c["quelle"]:
            eigene = [s for s in stellen if q["name"] in s["quellen"]]
            print(f"\n{q['name']}: {ausfaelle.get(q['name']) or len(eigene)}")
            for s in eigene[:5]:
                print(f"  {s['titel'][:100]}\n    {s['url']}")
            if eigene:
                vorher = len(eigene[0]["text"])
                quellen.lies_ganz(eigene[0])
                gelesen = len(eigene[0]["text"])
                print("  Ausschreibung der ersten: " + (f"{gelesen} Zeichen" if gelesen > vorher else "nicht lesbar, nur die Übersicht"))
        return 1 if ausfaelle else 0

    sichere = (lambda: None) if a.vorschau else (lambda: schreib_stand(c["daten"], stand, heute))
    neu, hinweise = waehle(stellen, stand, c, heute, sichere)
    # Treffer, deren Mail beim letzten Mal nicht hinausging
    liegen = {s["treffer"]["url"]: s["treffer"] for s in stand["stellen"].values() if s.get("treffer")}
    treffer = neu + [t for url, t in liegen.items() if url not in {s["url"] for s in neu}]
    hinweise += [f"{name}: {grund}" for name, grund in ausfaelle.items()]
    text, seite = post.text(treffer, hinweise), post.seite(treffer, hinweise)
    if a.vorschau:
        a.vorschau.mkdir(parents=True, exist_ok=True)
        (a.vorschau / "mail.html").write_text(seite, encoding="utf-8")
        (a.vorschau / "mail.txt").write_text(text, encoding="utf-8")
        print(f"{len(treffer)} Treffer, Vorschau in {a.vorschau}")
        return 0
    frisch_kaputt = set(ausfaelle) - set(stand["ausfaelle"])        # ein Ausfall allein wird nur einmal gemeldet
    if treffer or frisch_kaputt:
        try:
            post.sende(zugang, post.betreff(treffer, {n: 1 for n in ausfaelle if n in frisch_kaputt}), text, seite)
        except Exception as e:
            print(f"stellenmonitor: nicht verschickt: {type(e).__name__}: {e}", file=sys.stderr)
            return 1
    for s in stand["stellen"].values():
        s.pop("treffer", None)
    stand["ausfaelle"] = sorted(ausfaelle)
    schreib_stand(c["daten"], stand, heute)
    print(f"{len(treffer)} Treffer" + ("" if treffer or frisch_kaputt else ", keine Mail"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
