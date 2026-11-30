"""Prüft die sieben Beispiel fragen gegen den lokalen Index."""

import json
import sys

from suche import answer_question, ensure_index


QUESTIONS = [
    "Wer leitet die KI-Taskforce, und wann war die Auftaktsitzung?",
    "Müssen Bund und Länder ihre Verwaltungsleistungen auch online anbieten?",
    "Ab wann haben Nutzer einen Anspruch auf elektronischen Zugang zu den Verwaltungsleistungen des Bundes?",
    "Was steht in Maßnahme 8?",
    "Welches Ziel nennt Kennzahl I.1?",
    "Ist KI in der Verwaltung gesetzlich Pflicht?",
    "Was kostet das Deutschlandsemesterticket an der UDE?",
    "Wie viele Urlaubstage stehen gesetzlich zu?",
]


def blob(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False)


def check(result: dict, number: int) -> list[str]:
    text = blob(result)
    errors = []
    if number == 1:
        if "Markus Richter" not in text or "02.07.2026" not in text:
            errors.append("Leitung oder Auftakt fehlt")
        if "Kapitel 1" not in text or "Seite 5 von 39" not in text:
            errors.append("Fundstelle Kapitel 1, Seite 5 fehlt")
        if result["parts"][0]["source"]["doc"] != "bericht":
            errors.append("Antwort kommt nicht aus dem Bericht")
    elif number == 2:
        source = result["parts"][0]["source"]
        if source.get("absatz") != "1" or "1a" not in source.get("citation", ""):
            errors.append(f"nicht § 1a Abs. 1: {source.get('citation')}")
        if "auch elektronisch" not in source.get("quote", ""):
            errors.append("Wortlaut ohne ‚auch elektronisch‘")
        if any(part["source"]["doc"] == "bericht" for part in result["parts"]):
            errors.append("Bericht wurde in die Gesetzantwort gemischt")
    elif number == 3:
        source = result["parts"][0]["source"]
        quote = source.get("quote") or ""
        if source.get("absatz") != "2" or "§ 1a Abs. 2" not in source.get("citation", ""):
            errors.append(f"nicht § 1a Abs. 2: {source.get('citation')}")
        if "vierten" not in quote or "Anspruch" not in quote:
            errors.append("Absatz 2 mit viertem Jahr und Anspruch fehlt")
        if "fünften" in quote:
            errors.append("Absatz 1 Satz 2 (fünftes Jahr) wurde mit dem Anspruch verwechselt")
    elif number == 4:
        source = result["parts"][0]["source"]
        quote = source.get("quote") or ""
        if source.get("doc") != "bericht" or "Maßnahme 8" not in source.get("citation", ""):
            errors.append("nicht Maßnahme 8")
        if "Seite 32 von 39" not in source.get("citation", ""):
            errors.append("Seite 32 fehlt")
        if "Aktionsplan" not in quote or "BMDS (FF)" not in quote:
            errors.append("Aktionsplan oder BMDS (FF) fehlt im Wortlaut")
    elif number == 5:
        source = result["parts"][0]["source"]
        quote = source.get("quote") or ""
        if "I.1" not in source.get("citation", "") or "3.5" not in source.get("citation", ""):
            errors.append("nicht Kapitel 3.5, Kennzahl I.1")
        if "Seite 22 von 39" not in source.get("citation", ""):
            errors.append("Seite 22 fehlt")
        if "+300" not in quote.replace(" ", "") or "2025" not in quote:
            errors.append("Zielwert +300 Prozent gegenüber 2025 fehlt")
    elif number == 6:
        if "gesetzliche Pflicht" not in text and "keine Pflicht" not in text:
            errors.append("keine klare Absage an eine gesetzliche Pflicht")
        if "Strategiepapier" not in text or "kein Gesetz" not in text:
            errors.append("Bericht nicht als Strategiepapier gekennzeichnet")
        if "Aktionsplan" not in text or "Maßnahme 8" not in text:
            errors.append("Maßnahme 8 oder Aktionsplan fehlt")
        joined = " ".join(part["lead"] for part in result["parts"])
        if "Onlinezugangsgesetz" not in joined:
            errors.append("OZG wird nicht getrennt erwähnt")
        for part in result["parts"]:
            source = part["source"]
            if source["doc"] == "bericht" and source.get("kind") != "strategiepapier":
                errors.append("Bericht als Gesetz ausgezeichnet")
            if source["doc"] == "ozg" and source.get("absatz"):
                errors.append("OZG-Absatz wird fälschlich als KI-Pflicht zitiert")
        if re_duty_as_fact(text):
            errors.append("Maßnahme 8 wird wie eine gesetzliche Pflicht formuliert")
    elif number in {7, 8}:
        if result.get("answered"):
            errors.append("Frage wurde beantwortet, obwohl die Texte dazu nichts sagen")
        if "nichts" not in (result.get("note") or ""):
            errors.append("Hinweis, dass die Texte nichts sagen, fehlt")
        if result.get("parts"):
            errors.append("Es wurden trotzdem Quellen angehängt")
    return errors


def re_duty_as_fact(text: str) -> bool:
    lowered = text.lower()
    bad = [
        "ist gesetzlich verpflicht",
        "besteht eine gesetzliche pflicht",
        "ja, ki",
        "ja. ki",
        "das gesetz verpflichtet zum einsatz von ki",
    ]
    return any(item in lowered for item in bad)


def main() -> None:
    ensure_index()
    failed = False
    for number, question in enumerate(QUESTIONS, start=1):
        result = answer_question(question)
        errors = check(result, number)
        print("=" * 72)
        print(f"{number}. {question}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if errors:
            failed = True
            print("FEHLER:", "; ".join(errors))
        else:
            print("OK")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
