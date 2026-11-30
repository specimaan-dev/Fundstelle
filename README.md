# Fragen an zwei amtliche Texte

Eine kleine Seite zum Ausprobieren auf dem eigenen Rechner. Man stellt eine Frage. Die Seite sucht die Antwort nur in zwei amtlichen deutschen Texten und zeigt unter der Antwort die Fundstelle: welches Dokument, welcher Abschnitt, welcher Paragraf oder welche Seite, dazu ein Link und den passenden Wortlaut.

Die zwei Texte sind:

- das Onlinezugangsgesetz (OZG)
- der KI-Taskforce-Ergebnisbericht „Deutschland als KI-Nation 2030“ vom 2. November 2026

Der Bericht ist ein Strategiepapier der Bundesregierung, kein Gesetz. Die Seite vermischt die beiden Texte nicht zu einer gemeinsamen Aussage. Steht etwas in keinem der beiden Texte, sagt sie das. Sie ergänzt nichts aus anderem Wissen.

Den Programmcode hat ein KI-Coding-Agent geschrieben.

Hamza hat selbst entschieden, welche Texte die Seite benutzt und wie eine Antwort aussehen soll: nur aus diesen Texten, unter jeder Antwort die Quelle, und eine klare Ansage, wenn die Texte die Frage nicht beantworten.

Der KI-Coding-Agent hat die Seite lokal mit diesen Fragen geprüft:

1. Wer leitet die KI-Taskforce, und wann war die Auftaktsitzung?
2. Müssen Bund und Länder ihre Verwaltungsleistungen auch online anbieten?
3. Ab wann haben Nutzer einen Anspruch auf elektronischen Zugang zu den Verwaltungsleistungen des Bundes?
4. Was steht in Maßnahme 8?
5. Welches Ziel nennt Kennzahl I.1?
6. Ist KI in der Verwaltung gesetzlich Pflicht?
7. Was kostet das Deutschlandsemesterticket an der UDE? Und: Wie viele Urlaubstage stehen gesetzlich zu?

Dieselben Fragen kann man mit `python pruefen.py` erneut laufen lassen.

## Starten

Kein kostenpflichtiger Dienst, kein Konto, kein Schlüssel. Beim ersten Mal wird ein kleines kostenloses Sprachmodell heruntergeladen. Es bleibt auf dem Rechner und dient nur der Suche. Die Antwort schreibt kein Sprachmodell. Die Seite zeigt den Wortlaut aus dem Text.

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
