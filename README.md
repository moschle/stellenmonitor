# Stellenmonitor

*Fetches job ads from feeds, web pages and the German employment agency every morning, rates them against your own
profile and mails you the few that fit. Works with any RSS feed; settings and mails are in German.*

Wer in einem kleinen Fach sucht, kennt das: zwölf Portale, jeden Tag dieselben Anzeigen, und die eine passende steht auf
der Seite, die man heute ausgelassen hat. Der Stellenmonitor geht die Portale jeden Morgen durch, liest neue
Ausschreibungen ganz und schickt eine Mail mit denen, die passen. Passt nichts, kommt keine Mail.

<img src="docs/mail.png" width="560" alt="Mail mit zwei Stellen, jeweils Punktzahl, Ort, Umfang, Frist, ein Satz Begründung und fehlende Voraussetzungen">

*Stellen und Bewertungen in diesem Beispiel sind erfunden.*

## Wie er auswählt

1. **Einsammeln.** Aus RSS-Feeds, aus der Jobsuche der Arbeitsagentur und aus gewöhnlichen Webseiten mit einer Stellenliste. Dieselbe Stelle aus zwei Quellen wird eine.
2. **Aussortieren.** Weg ist, was einen ausgeschlossenen Begriff im Titel hat („Werkstudent“) oder dessen Bewerbungsfrist vorbei ist.
3. **Sortieren.** Eigene Stichwörter bringen die aussichtsreichen Stellen nach vorn.
4. **Lesen.** Claude liest die Ausschreibung, vergleicht sie mit dem Profil, das man selbst in ein paar Sätzen geschrieben hat, und vergibt 0 bis 10 Punkte. Dazu kommen ein Satz Begründung und die Voraussetzungen, die fehlen.

Der vierte Schritt ist der, der den Unterschied macht. Ein Stichwort findet „Archiv“ auch in der Stelle für den
IT-Administrator des Archivs, und es übersieht „abgeschlossene Promotion erforderlich“. Es geht aber auch ohne: Fehlt der
Schlüssel für Claude, entscheiden die Stichwörter allein.

Die Bewertung kann danebenliegen. Wer nichts verpassen will, setzt `ab` niedriger. Bewerben muss man sich selbst, der
Stellenmonitor schreibt niemanden an.

## Einrichten

Nötig sind Python ab 3.11 und ein Mailkonto, das per SMTP verschicken kann.

    git clone https://github.com/moschle/stellenmonitor
    cd stellenmonitor
    python3 -m venv .venv && .venv/bin/pip install .
    cp stellenmonitor.beispiel.toml stellenmonitor.toml
    cp .env.example .env && chmod 600 .env

In `stellenmonitor.toml` kommen Profil, Stichwörter und Quellen, in `.env` die Zugangsdaten. Viele Anbieter verlangen ein
App-Passwort statt des normalen (Gmail: Google-Konto, Sicherheit, App-Passwörter). Der Schlüssel für Claude kommt von
[platform.claude.com](https://platform.claude.com).

    .venv/bin/stellenmonitor --quellen             # was liefert jede Quelle?
    .venv/bin/stellenmonitor --vorschau out        # nur ansehen: out/mail.html
    .venv/bin/stellenmonitor                       # verschickt die Mail

### Das Profil

Es sind Sätze, keine Felder. Am meisten bringt, was eine Stelle ausschließt: Orte, Stunden, fehlende Abschlüsse und
Sprachen. „Keine Promotion“ spart jeden Tag mehrere falsche Treffer.

### Eigene Quellen

| `art` | wofür | nötig |
|---|---|---|
| `feed` | RSS und Atom | `url` |
| `arbeitsagentur` | Jobsuche der Bundesagentur für Arbeit | `suche`, dazu `ort`, `umkreis`, `tage` |
| `seite` | jede Webseite, die Stellen verlinkt | `url` und `muster` |

Für `seite` öffnet man die Stellenliste, vergleicht die Adressen von zwei, drei Anzeigen und schreibt das Gemeinsame als
`muster`. Führen alle nach `/stellenangebote/irgendein-titel`, reicht `"/stellenangebote/[a-z0-9-]{12,}"`. Danach zeigt
`--quellen`, ob es stimmt.

Mit `nur` lässt sich jede Quelle auf passende Titel eingrenzen. Beim Feed von service.bund.de ist das
nötig, dort stehen rund 9.000 Stellen auf einmal. Er antwortet auch nicht immer und ist im Beispiel deshalb
auskommentiert.

Nicht erreichbar sind Seiten, die ihre Liste erst im Browser zusammenbauen, darunter Interamt und viele Landesportale.
Dort hilft der Suchauftrag, den die Portale selbst anbieten. Der Stellenmonitor meldet sich mit eigenem Namen, wartet
zwischen zwei Abrufen und hält sich bei Webseiten an `robots.txt`.

Findet eine Quelle plötzlich nichts mehr, hat sich meist die Seite geändert. Das steht dann in der Mail.

### Jeden Morgen

Auf einem Rechner, der immer läuft, mit `crontab -e`:

    30 6 * * * cd /pfad/zu/stellenmonitor && .venv/bin/stellenmonitor >> stellen.log 2>&1

Oder bei GitHub, ohne eigenen Rechner:

1. Ein neues **privates** Repository anlegen und eine Kopie von diesem hineinschieben. Es muss privat bleiben, denn im Profil steht, wer man ist und dass man sucht. In einem öffentlichen startet der Ablauf nicht.
2. Die letzten zwei Zeilen in `.gitignore` löschen und `stellenmonitor.toml` einchecken.
3. Unter Settings > Secrets and variables > Actions die Werte aus `.env` als Secrets anlegen, dazu die Variable `STELLENMONITOR` = `an`.
4. „Stellenmonitor“ unter Actions einmal von Hand starten.

## Gut zu wissen

- **Der erste Lauf** findet alles auf einmal. Claude liest höchstens 60 Stellen je Lauf (`hoechstens`), der Rest folgt an den nächsten Tagen, die mit den meisten Stichwortpunkten zuerst.
- **Kosten.** Jede Stelle wird einmal bewertet. Mit dem voreingestellten kleinen Modell sind das geschätzt wenige Cent am Tag.
- **Was Claude sieht.** Das Profil und die öffentlichen Ausschreibungen. Name und Adresse gehören nicht ins Profil, sie ändern nichts am Ergebnis.
- **Was er sich merkt.** `daten/stand.json` hält fest, welche Stellen erledigt sind. Ohne die Datei beginnt alles von vorn.

## Verwandtes

[jobsuche-agent](https://github.com/philippolis/jobsuche-agent) und [JobSuche-Py](https://github.com/vlzware/JobSuche-Py)
bewerten ebenfalls Stellen mit einem Sprachmodell, beide nur aus der Arbeitsagentur.

## Entwicklung

    pip install -e ".[test]" && pytest

Geänderte Seiten und neue Quellen gern als [Issue](https://github.com/moschle/stellenmonitor/issues).

## Spenden

Wer mag: [Liberapay](https://liberapay.com/moschle) · [Ko-fi](https://ko-fi.com/moschle)

## Lizenz

[MIT](LICENSE). Gebaut mit Claude Code.
