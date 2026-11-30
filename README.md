# Fragen an zwei amtliche Texte

Eine kleine Seite auf dem eigenen Rechner. Man stellt eine Frage. Die Seite sucht die Antwort nur in zwei amtlichen deutschen Texten und zeigt unter der Antwort die Fundstelle.

![Demo: zuerst die Frage, wer die KI-Taskforce leitet, mit Quelle, danach eine Frage, die in den Texten nicht steht](docs/demo.gif)

Die zwei Texte sind:

- das Onlinezugangsgesetz (OZG)
- der KI-Taskforce-Ergebnisbericht „Deutschland als KI-Nation 2030“ vom 2. November 2026

Der Bericht ist ein Strategiepapier der Bundesregierung, kein Gesetz. Die Seite vermischt die beiden Texte nicht zu einer gemeinsamen Aussage. Steht etwas in keinem der beiden Texte, sagt sie das. Sie ergänzt nichts aus anderem Wissen.

## Wer hat was gemacht

Den Code hat ein KI-Coding-Agent geschrieben. Hamza hat entschieden, welche Texte reinkommen und wie eine Antwort aussieht, und hat die Seite selbst lokal gestartet und die Testfragen geprüft, inkl. ob die Links zur richtigen Stelle führen.

Dieselben Fragen kann man mit `python pruefen.py` erneut laufen lassen:

1. Wer leitet die KI-Taskforce, und wann war die Auftaktsitzung?
2. Müssen Bund und Länder ihre Verwaltungsleistungen auch online anbieten?
3. Ab wann haben Nutzer einen Anspruch auf elektronischen Zugang zu den Verwaltungsleistungen des Bundes?
4. Was steht in Maßnahme 8?
5. Welches Ziel nennt Kennzahl I.1?
6. Ist KI in der Verwaltung gesetzlich Pflicht?
7. Was kostet das Deutschlandsemesterticket an der UDE? Und: Wie viele Urlaubstage stehen gesetzlich zu?

## Starten

Kein kostenpflichtiger Dienst, kein Konto, kein Schlüssel. Beim ersten `python indexieren.py` wird einmalig ein Suchmodell von etwa 250 MB geladen. Es bleibt auf dem Rechner und dient nur der Suche. Die Antwort schreibt kein Sprachmodell. Die Seite zeigt den Wortlaut aus dem Text.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python indexieren.py
python server.py
```

Danach im Browser öffnen: <http://127.0.0.1:47211>

`python indexieren.py` liest die beiden PDFs ein. Startet man nur `python server.py`, passiert das beim ersten Start von selbst, falls der Index noch fehlt.

Die Suche macht zwei Dinge und führt die Treffer zusammen: eine Stichwortsuche und eine Suche nach ähnlicher Bedeutung.

## Die Dokumente

Beide Dateien liegen unverändert im Ordner `dokumente/`.

**Onlinezugangsgesetz.** Amtliches Werk, frei nutzbar nach § 5 Abs. 1 UrhG. Quelle: <https://www.gesetze-im-internet.de/ozg/OZG.pdf>. Einzelne Paragrafen, zum Beispiel <https://www.gesetze-im-internet.de/ozg/__1a.html>.

**KI-Taskforce Ergebnisbericht „Deutschland als KI-Nation 2030“, 2. November 2026.** Veröffentlichung des Bundesministeriums für Digitales und Staatsmodernisierung. Texte der BMDS-Website stehen unter CC BY-ND 4.0, siehe <https://bmds.bund.de/impressum>. Die PDF-Datei ist unverändert. Quelle: <https://bmds.bund.de/fileadmin/BMDS/Dokumente/Publikationen/Deutschland_als_KI-Nation_2030_barrierefrei-Nov2026.pdf>. Publikationsseite: <https://bmds.bund.de/service/publikationen/ki-nation-deutschland-2030>.
