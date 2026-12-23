"""Die Mail: wie sie aussieht und wie sie verschickt wird."""
from __future__ import annotations

import html
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from .konfig import KonfigFehler, geheim


def betreff(treffer: list[dict], ausfaelle: dict) -> str:
    if treffer:
        return f"{len(treffer)} neue Stelle{'n' if len(treffer) > 1 else ''}: {treffer[0]['titel'][:70]}"
    return f"Stellenmonitor: {', '.join(ausfaelle)} liefert nichts mehr"


def _zeilen(s: dict) -> tuple[str, str, str]:
    b = s.get("bewertung")
    if not b:
        return " · ".join(s["quellen"]), s["text"][:300], ", ".join(s["stichworte"])
    lage = [b["ort"], b["umfang"], b["verguetung"], f"bis {b['frist']}" if b["frist"] else "", *s["quellen"]]
    return " · ".join(x for x in lage if x), b["grund"], f"Lücken: {b['luecken']}" if b["luecken"] else ""


def text(treffer: list[dict], hinweise: list[str]) -> str:
    teile = []
    for s in treffer:
        kopf = f"{s['punkte']}/10  {s['titel']}" if s.get("bewertung") else s["titel"]
        teile.append("\n".join(x for x in (kopf, *_zeilen(s), s["url"]) if x))
    return "\n\n".join(teile + hinweise) + "\n"


def seite(treffer: list[dict], hinweise: list[str]) -> str:
    e, teile = html.escape, []
    for s in treffer:
        lage, grund, rest = map(e, _zeilen(s))
        punkte = f'<span style="color:#666">{s["punkte"]}/10</span> ' if s.get("bewertung") else ""
        teile.append(f'<div style="margin:0 0 26px">{punkte}<a href="{e(s["url"], quote=True)}" style="color:#1a1a1a;'
                     f'font-weight:bold">{e(s["titel"])}</a><br><span style="color:#666;font-size:14px">{lage}</span>'
                     f'<br>{grund}' + (f'<br><span style="color:#8a3a2a;font-size:14px">{rest}</span>' if rest else "") + "</div>")
    teile += [f'<p style="color:#666;font-size:14px;margin:0 0 8px">{e(h)}</p>' for h in hinweise]
    return ('<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '</head><body style="margin:0;background:#fff"><div style="max-width:640px;margin:0 auto;padding:24px 16px;'
            'font:16px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;color:#1a1a1a">\n' + "\n".join(teile) + "\n</div></body></html>")


def zugang(c: dict) -> dict:
    """Alles, was zum Verschicken nötig ist, geprüft, bevor Arbeit anfällt."""
    m = c["mail"]
    if not m.get("smtp"):
        raise KonfigFehler("[mail] braucht smtp, den Server zum Verschicken")
    z = {"smtp": m["smtp"], "port": m.get("smtp_port", 465), "name": geheim("MAIL_NAME"), "passwort": geheim("MAIL_PASSWORT")}
    z["absender"] = m.get("absender") or z["name"]
    z["an"] = m.get("an") or os.environ.get("STELLEN_AN", "").strip() or z["absender"]
    return z


def sende(z: dict, betreff: str, text: str, seite: str) -> None:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = z["absender"], z["an"], " ".join(betreff.split())
    m["Date"], m["Message-ID"] = formatdate(localtime=True), make_msgid("stellenmonitor")
    m.set_content(text, cte="base64")
    m.add_alternative(seite, subtype="html", cte="base64")
    sicher = ssl.create_default_context()
    if z["port"] == 465:
        server = smtplib.SMTP_SSL(z["smtp"], z["port"], timeout=60, context=sicher)
    else:
        server = smtplib.SMTP(z["smtp"], z["port"], timeout=60)
    with server:
        if z["port"] != 465:
            server.starttls(context=sicher)
        server.login(z["name"], z["passwort"])
        server.send_message(m)
