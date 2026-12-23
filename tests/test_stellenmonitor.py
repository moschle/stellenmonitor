import json
from datetime import date
from pathlib import Path

import pytest

import stellenmonitor.__main__ as m
from stellenmonitor import auswahl, claude, netz, post, quellen
from stellenmonitor.konfig import KonfigFehler, begriff, lade

WURZEL = Path(__file__).parent.parent
HEUTE = date(2027, 1, 5)


@pytest.fixture(autouse=True)
def ruhe(monkeypatch):
    monkeypatch.setattr(netz, "PAUSE", 0)
    netz._regeln.clear()
    for name in ("ANTHROPIC_API_KEY", "STELLEN_AN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MAIL_NAME", "ich@example.org")
    monkeypatch.setenv("MAIL_PASSWORT", "x")


@pytest.fixture
def versandt(monkeypatch):
    liste = []
    monkeypatch.setattr(post, "sende", lambda z, betreff, text, seite: liste.append((betreff, text, seite)))
    return liste


def rss(*eintraege):
    teile = "".join(f"<item><title>{t}</title><link>{l}</link><description>{d}</description></item>" for t, l, d in eintraege)
    return f'<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel>{teile}</channel></rss>'.encode()


@pytest.fixture
def konfig(tmp_path, web):
    def schreib(mehr=""):
        p = tmp_path / "stellenmonitor.toml"
        p.write_text(f'''profil = "Historikerin, sucht Museum"
ausschluss = ["praktik*"]
{mehr}
[[stichwort]]
punkte = 3
begriffe = ["museum*"]
[[quelle]]
name = "Feed"
art = "feed"
url = "{web.url}/feed"
[mail]
smtp = "example.org"
''')
        return p
    web.pages["/feed"] = rss(("Leitung Museum", f"{web.url}/a", "Haus am See"), ("Koch", f"{web.url}/b", ""),
                             ("Praktikum Museum", f"{web.url}/c", ""))
    for s in "abc":
        web.pages[f"/{s}"] = (200, f"<nav>Menü</nav><p>Ausschreibung {s}. Ihre Aufgaben: vieles.</p>".encode())
    return schreib


def stelle(titel, text="", quelle="A", kennung=None, **mehr):
    return {"id": kennung or titel + quelle, "titel": titel, "text": text, "quelle": quelle, "url": "https://example.org/" + quelle, **mehr}


def test_beispiel_ist_gueltig_und_fehler_sind_verstaendlich(tmp_path):
    assert len(lade(WURZEL / "stellenmonitor.beispiel.toml")["quelle"]) == 4
    p = tmp_path / "x.toml"
    for text, wort in (("", "quelle"), ("[[quelle]]\nname='a'\nart='fax'", "feed"), ("[[quelle]]\nname='a'\nart='seite'\nurl='x'", "muster"),
                       ("[[quelle]]\nname='a'\nart='seite'\nurl='x'\nmuster='('", "muster"), ("minimum=3", "minimum")):
        p.write_text(text)
        with pytest.raises(KonfigFehler, match=wort):
            lade(p)


def test_begriffe():
    assert begriff("lektor*").search("Lektorat (m/w/d)") and not begriff("lektor*").search("Kollektorat")
    assert begriff("*pädagog*").search("Sozialpädagogin") and not begriff("art").search("Artikel")
    assert begriff("c++").search("Kenntnisse in C++.") and begriff("digital humanities").search("Digital  Humanities")


# --- Quellen ---

def test_feed(web):
    web.pages["/feed"] = rss(("Leitung &amp;amp; Archiv", "/a", "&lt;p&gt;Text&lt;/p&gt;"))
    s = quellen.hole({"name": "F", "art": "feed", "url": web.url + "/feed"}, HEUTE)
    assert [(x["titel"], x["url"], x["text"]) for x in s] == [("Leitung & Archiv", web.url + "/a", "Text")]


def test_seite_blaettert_und_findet_titel(web):
    def seiten(_):
        n = int(web.requests[-1][0].partition("page=")[2] or 1)
        links = {1: '<a href="/job/eins#x"><img></a><a href="/job/eins">Lesen Sie den Artikel: <b>Leitung</b> des Archivs mehr</a><a href="/impressum">Impressum und mehr</a>',
                 2: '<a href="/job/zwei-tolle-stelle.pdf">PDF</a>'}.get(n, '<a href="/job/eins">Leitung des Archivs</a>')
        return 200, links.encode()
    web.pages["/jobs"] = seiten
    q = {"name": "S", "art": "seite", "url": web.url + "/jobs", "muster": "/job/", "seiten": 9}
    assert {x["titel"] for x in quellen.hole(q, HEUTE)} == {"Leitung des Archivs", "zwei tolle stelle"}
    assert sum(r[0].startswith("/jobs") for r in web.requests) == 3
    with pytest.raises(quellen.NichtsGefunden):
        quellen.hole({**q, "muster": "/gibtsnicht/"}, HEUTE)


def test_robots(web):
    web.pages["/jobs"] = (200, b'<a href="/job/1">Leitung des Archivs</a>')
    q = {"name": "S", "art": "seite", "url": web.url + "/jobs", "muster": "/job/"}
    assert quellen.hole(q, HEUTE)
    netz._regeln.clear()
    regeln = netz.urllib.robotparser.RobotFileParser()
    regeln.parse(["User-agent: *", "Disallow: /jobs"])
    netz._regeln[web.url] = regeln
    with pytest.raises(netz.Gesperrt):
        quellen.hole(q, HEUTE)


def test_arbeitsagentur(web, monkeypatch):
    monkeypatch.setenv("ARBEITSAGENTUR_URL", web.url)
    web.pages["/pc/v6/jobs"] = {"ergebnisliste": [
        {"referenznummer": "1-2", "stellenangebotsTitel": "Archivar", "firma": "Stadt", "datumErsteVeroeffentlichung": "2027-01-01",
         "stellenlokationen": [{"adresse": {"ort": "Berlin"}}, {"adresse": None}], "arbeitszeitVollzeit": True},
        {"referenznummer": "alt", "stellenangebotsTitel": "Alt", "datumErsteVeroeffentlichung": "2026-01-01"}]}
    web.pages["/pc/v4/jobdetails/MS0y"] = {"stelle": {"stellenangebotsBeschreibung": "<p>Sie ordnen Akten im Magazin und beraten.</p>"}}
    s, = quellen.hole({"name": "BA", "art": "arbeitsagentur", "suche": ["Archiv"], "ort": "Berlin"}, HEUTE)
    assert (s["id"], s["text"]) == ("arbeitsagentur:1-2", "Stadt · Berlin · Vollzeit") and "umkreis=25" in web.requests[-1][0]
    quellen.lies_ganz(s)
    assert s["text"] == "Stadt · Berlin · Vollzeit | Sie ordnen Akten im Magazin und beraten."


def test_ganzer_text(web):
    angaben = {"@graph": [{"@type": "JobPosting", "validThrough": "2027-02-01T00:00", "description": "&lt;p&gt;" + "Aufgabe. " * 60}]}
    web.pages["/a"] = (200, f'<script type="application/ld+json">{json.dumps(angaben)}</script><p>Drumherum</p>'.encode())
    web.pages["/b"] = (200, "<nav>Menü</nav><p>Aufgaben für Köche</p>".encode("cp1252"))
    a, b, weg = stelle("a", url=web.url + "/a"), stelle("b", url=web.url + "/b"), stelle("c", "kurz", url=web.url + "/c")
    for s in (a, b, weg):
        quellen.lies_ganz(s)
    assert a["text"].startswith("Aufgabe. Aufgabe.") and a["frist"] == "2027-02-01"
    assert (b["text"], weg["text"]) == ("Aufgaben für Köche", "kurz")


# --- Auswahl ---

def test_dubletten():
    lang = "Wissenschaftliche Mitarbeit in der Provenienzforschung"
    r = auswahl.ohne_dubletten([stelle("Job: " + lang + " (m/w/d)", quelle="A"), stelle(lang, "mehr Text", quelle="B"),
                                stelle("Volontariat", quelle="A"), stelle("Volontariat", quelle="B"),
                                stelle(lang, quelle="A", kennung="andere Stadt")])
    assert [s["quellen"] for s in r] == [["A", "B"], ["A"], ["B"], ["A"]] and r[0]["text"] == "mehr Text"


def test_abgelaufen():
    def alt(text, **mehr):
        return auswahl.abgelaufen(stelle("x", text, **mehr), HEUTE)
    assert alt("Bewerbungsfrist: 04.01.2027") and alt("Bewerbungsschluss ist der 3. Januar 2027") and alt("", frist="2026-12-31")
    assert not alt("Bewerbungsfrist: 05.01.2027") and not alt("befristet bis 31.12.2026") and not alt("Bewerbungsfrist 31.02.2026")
    assert not alt("Bewerbungsfrist 01.12.2026, verlängert, neue Bewerbungsfrist 10.01.2027")


# --- Ablauf ---

def bewertung(nr, punkte):
    return {"nr": nr, "punkte": punkte, "grund": f"Grund {nr}", "luecken": "", "ort": "Berlin", "umfang": "20 h", "verguetung": "", "frist": ""}


@pytest.fixture
def heute(monkeypatch):
    class Uhr:
        @staticmethod
        def now(tz):
            from datetime import datetime
            return datetime(2027, 1, 5)
    monkeypatch.setattr(m, "datetime", Uhr)


def test_mit_claude(konfig, web, claude_api, versandt, heute):
    p = konfig()
    claude_api.answers["bewertungen"] = {"bewertungen": [bewertung(1, 8), bewertung(2, 1), bewertung(7, 10)]}
    assert m.main(["-c", str(p)]) == 0
    (betreff, text, seite), = versandt
    assert betreff == "1 neue Stelle: Leitung Museum"
    assert "8/10  Leitung Museum\nBerlin · 20 h · Feed\nGrund 1" in text and "Koch" not in text
    frage = next(r[1] for r in web.requests if r[0].startswith("/v1"))["messages"][0]["content"]
    assert "Historikerin" in frage and "Ausschreibung a" in frage and "Menü" not in frage and "Praktikum" not in frage
    vorher = len(web.requests)
    assert m.main(["-c", str(p)]) == 0 and len(versandt) == 1
    assert [r[0] for r in web.requests[vorher:]] == ["/feed"]           # nichts wird zweimal gelesen oder bezahlt


def test_versand_scheitert(konfig, claude_api, versandt, heute, monkeypatch, web):
    p, sende = konfig(), post.sende
    claude_api.answers["bewertungen"] = {"bewertungen": [bewertung(1, 8), bewertung(2, 1)]}

    def kaputt(*a):
        raise OSError("kein Server")
    monkeypatch.setattr(post, "sende", kaputt)
    assert m.main(["-c", str(p)]) == 1
    monkeypatch.setattr(post, "sende", sende)
    assert m.main(["-c", str(p)]) == 0 and "Grund 1" in versandt[0][1]
    assert sum(r[0].startswith("/v1") for r in web.requests) == 1
    assert m.main(["-c", str(p)]) == 0 and len(versandt) == 1


def test_claude_faellt_aus(konfig, claude_api, versandt, heute):
    p = konfig()
    claude_api.answers["bewertungen"], claude_api.stop = {"bewertungen": [bewertung(1, 8), bewertung(2, 1)]}, "max_tokens"
    assert m.main(["-c", str(p)]) == 0 and not versandt
    claude_api.stop = "end_turn"
    assert m.main(["-c", str(p)]) == 0 and len(versandt) == 1


def test_nur_stichworte(konfig, versandt, heute):
    p = konfig()
    assert m.main(["-c", str(p)]) == 0 and m.main(["-c", str(p)]) == 0
    assert len(versandt) == 1 and "Leitung Museum" in versandt[0][1] and "ANTHROPIC_API_KEY" in versandt[0][1]
    assert "Koch" not in versandt[0][1] and "Praktikum" not in versandt[0][1]


def test_ausfall_wird_einmal_gemeldet(konfig, web, versandt, heute):
    p = konfig()
    m.main(["-c", str(p)])
    web.pages["/feed"] = (404, b"")
    for _ in range(3):
        assert m.main(["-c", str(p)]) == 0
    assert [v[0] for v in versandt][1:] == ["Stellenmonitor: Feed liefert nichts mehr"]


def test_vorschau_merkt_nichts(konfig, versandt, heute, tmp_path):
    p = konfig()
    assert m.main(["-c", str(p), "--vorschau", str(tmp_path / "v")]) == 0
    assert "Leitung Museum" in (tmp_path / "v" / "mail.html").read_text() and not versandt and not (tmp_path / "daten").exists()


def test_boeser_titel():
    s = {**stelle("<script>x</script>", "a"), "quellen": ["Q"], "stichworte": [], "url": 'https://x/"onclick="'}
    assert "<script>" not in post.seite([s], []) and '"onclick' not in post.seite([s], [])
