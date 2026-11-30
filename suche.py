"""Lokale Suche über die zwei hinterlegten PDFs.

Stichwortsuche (BM25) und Suche nach ähnlicher Bedeutung (lokales Modell),
zusammengeführt mit Reciprocal Rank Fusion. Antworten sind Auszüge aus
den Texten, keine freie Generierung.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

import numpy as np
import pymupdf
from rank_bm25 import BM25Okapi

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "dokumente"
DATA = ROOT / "daten"
MODEL_DIR = ROOT / "modelle"
OZG_PDF = DOCS / "ozg.pdf"
REPORT_PDF = DOCS / "ki-nation-amtlich.pdf"

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

OZG_PDF_URL = "https://www.gesetze-im-internet.de/ozg/OZG.pdf"
OZG_HOME_URL = "https://www.gesetze-im-internet.de/ozg/"
REPORT_PDF_URL = (
    "https://bmds.bund.de/fileadmin/BMDS/Dokumente/Publikationen/"
    "Deutschland_als_KI-Nation_2030_barrierefrei-Nov2026.pdf"
)
REPORT_PAGE_URL = "https://bmds.bund.de/service/publikationen/ki-nation-deutschland-2030"

REPORT_TITLE = "KI-Taskforce Ergebnisbericht „Deutschland als KI-Nation 2030“"

_LOCK = threading.Lock()
_INDEX: "Index | None" = None


def ozg_paragraph_url(section_id: str) -> str:
    return f"https://www.gesetze-im-internet.de/ozg/__{section_id}.html"


def report_pdf_page_url(page: int | None) -> str:
    if page:
        return f"{REPORT_PDF_URL}#page={page}"
    return REPORT_PDF_URL


# --- Text helpers -----------------------------------------------------------

_WS = re.compile(r"\s+")
_ABSATZ_LINE = re.compile(r"^\((\d+[a-z]?)\)\s*(.*)$")
_OZG_HEADING = re.compile(r"^§\s*(\d+[a-z]?)\s+(.+)$")
_OZG_FALSE_HEADING = re.compile(r"^§\s*\d+[a-z]?\s+Absatz\b")
_MEASURE_LINE = re.compile(r"^Maßnahme\s+(\d+)\s*\|\s*(.*)$")
# Nur echte Gliederungsnummern. Jahreszahlen wie 2030 am Satzanfang sind keine Kapitel.
_NUMBERED_HEADING = re.compile(r"^([1-9](?:\.\d{1,2})?)\s+([A-ZÄÖÜ].{2,80})$")
_PAGE_FOOTER = re.compile(r"^-?\s*Seite\s+(\d+)\s+von\s+(\d+)\s*-?$")
_KENNZAHL_ID = re.compile(r"^([A-Z]\.\d+)$")
_ZIELWERT = re.compile(r"^(?:\*|[-+≤≥]\s*\d+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)$")

_REPORT_PLAIN_HEADINGS = {
    "Management Summary",
    "Warum jetzt gehandelt werden muss",
    "Worüber Deutschland jetzt entscheidet",
    "Worauf Deutschland aufbauen kann",
    "Zielbild, Handlungsbedarfe und Maßnahmen",
    "Internationale Position und Governance",
    "Wirkungsmessung und Kennzahlen",
    "Kennzahlen und Zielwerte",
    "Steuerungsbedarfe",
    "Empfehlung nächster Schritte",
}


def _clean_line(line: str) -> str:
    return _WS.sub(" ", line.replace("\xa0", " ").replace("\u00ad", "")).strip()


def _stitch(previous: str, line: str) -> str:
    """Bindestrich am Zeilenende: Kleinbuchstabe setzt das Wort fort, Großbuchstabe behält den Bindestrich (KI-Einsatz)."""
    if previous.endswith("-") and line[:1].isalpha():
        if line[:1].islower():
            return previous[:-1] + line
        return previous + line
    return previous + " " + line


def _join_lines(lines: list[str]) -> str:
    text = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if not text:
            text = line
            continue
        if text.endswith("-") and line[:1].isalpha():
            text = _stitch(text, line)
        else:
            text = text + " " + line
    return _WS.sub(" ", text).strip()


def _dehyphenate_keep_lines(lines: list[str]) -> list[str]:
    out: list[str] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if out and out[-1].endswith("-") and line[:1].isalpha():
            out[-1] = _stitch(out[-1], line)
        else:
            out.append(line)
    return out


# --- PDF reading ------------------------------------------------------------

def _page_lines(page: pymupdf.Page, kind: str) -> tuple[int | None, int | None, list[str]]:
    raw = page.get_text()
    printed = None
    total = None
    match = re.search(r"Seite\s+(\d+)\s+von\s+(\d+)", raw)
    if match:
        printed = int(match.group(1))
        total = int(match.group(2))
    lines: list[str] = []
    for line in raw.splitlines():
        text = _clean_line(line)
        if not text:
            lines.append("")
            continue
        if kind == "ozg":
            if text.startswith("Ein Service des Bundesministerium"):
                continue
            if text.startswith("sowie des Bundesamts für Justiz"):
                continue
        else:
            if text.startswith("Deutschland als KI-Nation 2030"):
                continue
        if _PAGE_FOOTER.match(text):
            continue
        lines.append(text)
    return printed, total, lines


# --- Chunk builders ---------------------------------------------------------

def _chunk(**kwargs) -> dict:
    base = {
        "absatz": None,
        "chapter_id": None,
        "chapter_title": None,
        "measure": None,
        "measure_title": None,
        "kennzahl": None,
        "page_start": None,
        "page_end": None,
        "pages_total": None,
    }
    base.update(kwargs)
    base["search_text"] = _search_text(base)
    return base


def _search_text(chunk: dict) -> str:
    bits = [chunk.get("citation") or "", chunk.get("section") or "", chunk.get("text") or ""]
    return _WS.sub(" ", " ".join(b for b in bits if b)).strip()


def chunk_ozg(path: Path = OZG_PDF) -> list[dict]:
    doc = pymupdf.open(path)
    stream: list[tuple[int | None, str]] = []
    pages_total = doc.page_count
    for page in doc:
        printed, total, lines = _page_lines(page, "ozg")
        if total:
            pages_total = total
        for line in lines:
            stream.append((printed, line))
    doc.close()

    sections: list[dict] = []
    current: dict | None = None

    def start_section(section_id: str, title: str, page: int | None) -> None:
        nonlocal current
        current = {
            "section_id": section_id,
            "title": title.strip(" ;"),
            "page": page,
            "lines": [],
        }
        sections.append(current)

    for page, line in stream:
        if not line:
            if current is not None:
                current["lines"].append((page, ""))
            continue
        heading = _OZG_HEADING.match(line)
        if heading and not _OZG_FALSE_HEADING.match(line):
            section_id, title = heading.group(1), heading.group(2).strip()
            start_section(section_id, title, page)
            continue
        if current is None:
            continue
        # Title of § 13 wraps onto a short second line before Absatz 1.
        if (
            not current["lines"]
            and not _ABSATZ_LINE.match(line)
            and len(line) < 40
            and not line.endswith(".")
        ):
            current["title"] = (current["title"] + " " + line).strip()
            continue
        current["lines"].append((page, line))

    chunks: list[dict] = []
    for section in sections:
        absatz_blocks: list[dict] = []
        current_abs: dict | None = None
        for page, line in section["lines"]:
            if not line:
                if current_abs is not None:
                    current_abs["lines"].append("")
                continue
            absatz = _ABSATZ_LINE.match(line)
            if absatz:
                current_abs = {
                    "n": absatz.group(1),
                    "page": page,
                    "lines": [absatz.group(2)] if absatz.group(2) else [],
                }
                absatz_blocks.append(current_abs)
                continue
            if current_abs is None:
                current_abs = {"n": None, "page": page, "lines": [line]}
                absatz_blocks.append(current_abs)
            else:
                current_abs["lines"].append(line)
                if current_abs["page"] is None:
                    current_abs["page"] = page

        if not absatz_blocks:
            continue
        for block in absatz_blocks:
            text = _join_lines(block["lines"])
            if len(text) < 20:
                continue
            section_label = f"§ {section['section_id']} {section['title']}".strip()
            if block["n"]:
                citation = f"Onlinezugangsgesetz, § {section['section_id']} Abs. {block['n']}"
                locator = f"Absatz {block['n']}"
            else:
                citation = f"Onlinezugangsgesetz, § {section['section_id']}"
                locator = "Paragraf ohne nummerierten Absatz"
            page = block["page"] or section["page"]
            chunks.append(
                _chunk(
                    id=f"ozg-{section['section_id']}-{block['n'] or 'ganz'}",
                    doc="ozg",
                    kind="gesetz",
                    doc_title="Onlinezugangsgesetz",
                    section=section_label,
                    section_id=section["section_id"],
                    absatz=block["n"],
                    locator=locator,
                    page_start=page,
                    page_end=page,
                    pages_total=pages_total,
                    page_label=f"Seite {page} von {pages_total}" if page else None,
                    citation=citation,
                    url=ozg_paragraph_url(section["section_id"]),
                    url_label="Paragraf auf gesetze-im-internet.de",
                    text=text,
                )
            )
    return chunks


def chunk_report(path: Path = REPORT_PDF) -> list[dict]:
    doc = pymupdf.open(path)
    stream: list[tuple[int | None, str]] = []
    pages_total = 39
    for index, page in enumerate(doc):
        printed, total, lines = _page_lines(page, "bericht")
        if total:
            pages_total = total
        # Titelseite mit Inhaltsverzeichnis hat keine gedruckte Seitenzahl.
        # Sie wird nicht indexiert, damit das Verzeichnis die echten Kapitel nicht verdrängt.
        if printed is None and index == 0:
            continue
        for line in lines:
            stream.append((printed, line))
    doc.close()

    blocks: list[dict] = []

    def flush(buf: list[tuple[int | None, str]]) -> None:
        if not buf:
            return
        pages = [p for p, _ in buf if p]
        text_lines = [line for _, line in buf]
        blocks.append(
            {
                "page_start": pages[0] if pages else None,
                "page_end": pages[-1] if pages else None,
                "lines": text_lines,
                "text": _join_lines(text_lines),
            }
        )

    buf: list[tuple[int | None, str]] = []
    for page, line in stream:
        if line == "":
            flush(buf)
            buf = []
            continue
        if _is_report_heading(line) or _MEASURE_LINE.match(line):
            flush(buf)
            buf = []
            blocks.append(
                {
                    "page_start": page,
                    "page_end": page,
                    "lines": [line],
                    "text": line,
                    "marker": True,
                }
            )
            continue
        buf.append((page, line))
    flush(buf)

    chunks: list[dict] = []
    chapter_id = None
    chapter_title = None
    index = 0
    while index < len(blocks):
        block = blocks[index]
        text = block["text"]
        measure = _MEASURE_LINE.match(text)
        if measure:
            parts = [block]
            index += 1
            while index < len(blocks):
                nxt = blocks[index]["text"]
                if _MEASURE_LINE.match(nxt) or _NUMBERED_HEADING.match(nxt):
                    break
                parts.append(blocks[index])
                index += 1
            chunks.extend(
                _measure_chunks(parts, chapter_id, chapter_title, pages_total)
            )
            continue
        numbered = _NUMBERED_HEADING.match(text)
        if numbered and len(text) < 100 and not text.endswith("."):
            chapter_id = numbered.group(1)
            chapter_title = numbered.group(2).strip()
            index += 1
            continue
        if text in _REPORT_PLAIN_HEADINGS:
            index += 1
            continue
        row_chunks = _kennzahl_chunks(block, chapter_id, chapter_title, pages_total)
        if row_chunks:
            chunks.extend(row_chunks)
            index += 1
            continue
        if len(text) >= 80:
            chunks.extend(
                _prose_chunks(block, chapter_id, chapter_title, pages_total)
            )
        index += 1
    return chunks


def _is_report_heading(line: str) -> bool:
    if line in _REPORT_PLAIN_HEADINGS:
        return True
    numbered = _NUMBERED_HEADING.match(line)
    if numbered and len(line) < 100 and not line.endswith("."):
        return True
    return False


def _page_label(start: int | None, end: int | None, total: int) -> str | None:
    if not start:
        return None
    if end and end != start:
        return f"Seite {start}–{end} von {total}"
    return f"Seite {start} von {total}"


def _chapter_label(chapter_id: str | None, chapter_title: str | None) -> str | None:
    if not chapter_id:
        return None
    if chapter_title:
        return f"Kapitel {chapter_id} „{chapter_title}“"
    return f"Kapitel {chapter_id}"


def _measure_chunks(parts: list[dict], chapter_id, chapter_title, pages_total: int) -> list[dict]:
    first = parts[0]["text"]
    match = _MEASURE_LINE.match(first)
    number = match.group(1)
    title = _clean_measure_title(match.group(2))
    if title.endswith("-"):
        title = title  # wird mit der Fortsetzungszeile verbunden
    # Titel kann auf der nächsten kurzen Zeile weitergehen.
    body_parts = parts[1:]
    if body_parts:
        first_body = body_parts[0]["text"]
        if (
            len(first_body) < 80
            and not first_body.startswith("Wir ")
            and not first_body.startswith("Beteiligte")
            and not first_body.endswith(".")
        ):
            extra = _clean_measure_title(first_body)
            if extra:
                title = (title + " " + extra).strip()
            body_parts = body_parts[1:]
    body = " ".join(part["text"] for part in body_parts if part["text"]).strip()
    full = body
    pages = [p for part in parts for p in (part["page_start"], part["page_end"]) if p]
    page_start = min(pages) if pages else None
    page_end = max(pages) if pages else None
    section = f"Maßnahme {number}" + (f" „{title}“" if title else "")
    citation_core = section
    chapter = _chapter_label(chapter_id, chapter_title)
    citation = f"{REPORT_TITLE}, {citation_core}"
    if page_start:
        citation += f", {_page_label(page_start, page_end, pages_total)}"
    text = full if full else title
    if title and not text.startswith(title):
        display = text
    else:
        display = text
    return [
        _chunk(
            id=f"bericht-massnahme-{number}",
            doc="bericht",
            kind="strategiepapier",
            doc_title=REPORT_TITLE,
            section=section,
            chapter_id=chapter_id,
            chapter_title=chapter_title,
            chapter_label=chapter,
            measure=number,
            measure_title=title,
            locator=section,
            page_start=page_start,
            page_end=page_end,
            pages_total=pages_total,
            page_label=_page_label(page_start, page_end, pages_total),
            citation=citation,
            url=report_pdf_page_url(page_start),
            url_label="Amtliches PDF, an der genannten Seite",
            text=display,
        )
    ]


def _clean_measure_title(title: str) -> str:
    title = _WS.sub(" ", title).strip(" |–-")
    letters = re.sub(r"[^A-Za-zÄÖÜäöüß]", "", title)
    if len(letters) < 8:
        return ""
    return title


def _kennzahl_chunks(block: dict, chapter_id, chapter_title, pages_total: int) -> list[dict]:
    lines = _dehyphenate_keep_lines(block["lines"])
    ids = [i for i, line in enumerate(lines) if _KENNZAHL_ID.match(line)]
    if len(ids) < 2:
        return []
    chunks = []
    for pos, start in enumerate(ids):
        end = ids[pos + 1] if pos + 1 < len(ids) else len(lines)
        kid = _KENNZAHL_ID.match(lines[start]).group(1)
        row_lines = lines[start + 1 : end]
        row_lines = [ln for ln in row_lines if ln not in {"ID", "Wirkdimension", "Kennzahl", "Zielwert", "Einheit"}]
        parsed = _parse_kennzahl_row(kid, row_lines)
        if not parsed:
            continue
        chapter = _chapter_label(chapter_id, chapter_title)
        page = block["page_start"]
        section = f"Kennzahl {kid}"
        if chapter:
            section = f"{chapter}, Kennzahl {kid}"
        citation = f"{REPORT_TITLE}, {section}"
        if page:
            citation += f", Seite {page} von {pages_total}"
        chunks.append(
            _chunk(
                id=f"bericht-kennzahl-{kid}",
                doc="bericht",
                kind="strategiepapier",
                doc_title=REPORT_TITLE,
                section=section,
                chapter_id=chapter_id,
                chapter_title=chapter_title,
                chapter_label=chapter,
                kennzahl=kid,
                locator=f"Kennzahl {kid}",
                page_start=page,
                page_end=block["page_end"],
                pages_total=pages_total,
                page_label=_page_label(page, block["page_end"], pages_total),
                citation=citation,
                url=report_pdf_page_url(page),
                url_label="Amtliches PDF, an der genannten Seite",
                text=parsed,
            )
        )
    return chunks


def _parse_kennzahl_row(kid: str, lines: list[str]) -> str | None:
    lines = [ln.strip() for ln in lines if ln.strip() and ln.strip() != "*noch zu definieren"]
    if not lines:
        return None
    einheit = ""
    ziel = ""
    if lines and not _ZIELWERT.match(lines[-1].replace(" ", "")) and len(lines[-1]) < 18 and re.fullmatch(r"[A-Za-zÄÖÜäöüß\-]+", lines[-1]):
        einheit = lines.pop().replace("-", "")
    if lines and (_ZIELWERT.match(lines[-1].replace(" ", "")) or lines[-1].strip() == "*"):
        ziel = re.sub(r"\s+", "", lines.pop().strip())
    description_lines: list[str] = []
    dimension_lines: list[str] = []
    for line in lines:
        if len(line) > 28 or description_lines:
            description_lines.append(line)
        else:
            dimension_lines.append(line)
    if not description_lines:
        description_lines = dimension_lines
        dimension_lines = []
    description = " ".join(description_lines).strip()
    dimension = " ".join(dimension_lines).strip()
    if not description:
        return None
    ziel_text = ""
    if ziel or einheit:
        ziel_text = f" Zielwert: {ziel} {einheit}".replace("  ", " ").strip()
        if dimension:
            return f"Kennzahl {kid} ({dimension}): {description}. {ziel_text}."
        return f"Kennzahl {kid}: {description}. {ziel_text}."
    return f"Kennzahl {kid}: {description}."


def _prose_chunks(block: dict, chapter_id, chapter_title, pages_total: int) -> list[dict]:
    text = block["text"]
    pieces = _split_prose(text)
    chapter = _chapter_label(chapter_id, chapter_title)
    chunks = []
    for offset, piece in enumerate(pieces):
        page = block["page_start"]
        locator = chapter or "Textstelle"
        citation = f"{REPORT_TITLE}, {locator}" if chapter else REPORT_TITLE
        if page:
            citation += f", Seite {page} von {pages_total}"
        chunks.append(
            _chunk(
                id=f"bericht-absatz-{chapter_id or 'x'}-{page or 0}-{offset}-{abs(hash(piece)) % 100000}",
                doc="bericht",
                kind="strategiepapier",
                doc_title=REPORT_TITLE,
                section=locator,
                chapter_id=chapter_id,
                chapter_title=chapter_title,
                chapter_label=chapter,
                locator=locator,
                page_start=page,
                page_end=block["page_end"],
                pages_total=pages_total,
                page_label=_page_label(page, block["page_end"], pages_total),
                citation=citation,
                url=report_pdf_page_url(page),
                url_label="Amtliches PDF, an der genannten Seite",
                text=piece,
            )
        )
    return chunks


def _split_prose(text: str, limit: int = 900) -> list[str]:
    if len(text) <= limit:
        return [text]
    sentences = re.split(r"(?<=[.!?])\s+", text)
    pieces: list[str] = []
    buf = ""
    for sentence in sentences:
        if buf and len(buf) + len(sentence) + 1 > limit:
            pieces.append(buf.strip())
            buf = sentence
        else:
            buf = (buf + " " + sentence).strip()
    if buf.strip():
        pieces.append(buf.strip())
    return pieces or [text]


def build_chunks() -> list[dict]:
    if not OZG_PDF.is_file() or not REPORT_PDF.is_file():
        raise FileNotFoundError(
            "Die beiden PDFs fehlen in dokumente/. Erwartet werden ozg.pdf und ki-nation-amtlich.pdf."
        )
    chunks = chunk_ozg() + chunk_report()
    if len(chunks) < 20:
        raise RuntimeError("Aus den PDFs wurden zu wenige Textstellen gelesen.")
    return chunks


# --- Tokenisierung ----------------------------------------------------------

_TOKEN = re.compile(
    r"\d{1,2}\.\d{1,2}\.\d{4}|[a-zäöüß]\.\d+|\d+[a-z]?|[a-zäöüß]{2,}|§",
    re.IGNORECASE,
)

_STOP = {
    "der", "die", "das", "dem", "den", "des", "ein", "eine", "einer", "eines", "einem", "einen",
    "und", "oder", "aber", "auch", "als", "am", "an", "auf", "aus", "bei", "bis", "durch", "fuer",
    "für", "gegen", "im", "in", "ist", "sind", "war", "mit", "nach", "von", "vom", "zu", "zum",
    "zur", "sich", "nicht", "nur", "noch", "wie", "was", "wer", "wann", "wo", "welche", "welcher",
    "welches", "warum", "wieso", "weshalb", "ueber", "über", "unter", "zwischen", "sowie", "bzw",
    "ihre", "ihrer", "ihrem", "ihren", "seine", "seiner", "sein", "es", "er", "sie", "wir", "ihr",
    "man", "dies", "diese", "dieser", "diesem", "dieses", "dazu", "dafuer", "dafür", "hier", "dort",
    "dann", "schon", "sehr", "mehr", "viel", "viele", "wird", "werden", "kann", "koennen", "können",
    "soll", "sollen", "hat", "haben", "hatte", "beim", "dass", "daß", "wenn", "weil", "doch", "ohne",
    "eines", "einer", "steht", "stehen", "gibt", "geben", "wurde", "wurden", "sein", "seine",
    "einem", "einen", "einer", "eines", "vom", "zum", "zur", "ins", "ans", "dem", "den",
    "kosten", "kostet", "kostete",
}

_WEAK = {
    "deutschland", "gesetz", "gesetzlich", "bund", "laender", "land", "staat", "verwaltung",
    "jahr", "jahre", "texte", "text", "dokument", "dokumente", "bericht", "frage", "ziel",
    "kapitel", "seite", "absatz", "paragraf", "artikel", "bundes", "laender",
}


def _fold(token: str) -> str:
    return (
        token.lower()
        .replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )


def _extras(token: str) -> list[str]:
    extra = []
    if "anbiet" in token or token.endswith("bieten") or "angebot" in token:
        extra.append("anbiet")
    if token in {"online", "elektronisch", "elektronische", "elektronischen", "elektronischer", "elektronisches"} or token.startswith("elektron"):
        extra.append("elektron")
    if token in {"leitet", "leiten", "leitung", "leiter", "leiterin"}:
        extra.append("leitung")
    if "auftakt" in token:
        extra.append("auftakt")
    if token in {"ki"} or token.startswith("kuenstlich") or token == "intelligenz":
        extra.append("ki")
    if token in {"pflicht", "verpflichtet", "verpflichtung", "verpflichten", "muessen", "muss"}:
        extra.append("pflicht")
    return extra


def tokenize(text: str, keep_stop: bool = False) -> list[str]:
    folded = _fold(text)
    # Wort „KI“ bleibt als eigenes Token erhalten.
    folded = re.sub(r"\bki\b", " ki ", folded)
    tokens: list[str] = []
    for raw in _TOKEN.findall(folded):
        token = raw.lower()
        if token in {"paragraph"}:
            continue
        if not keep_stop and token in _STOP and token not in {"ki"}:
            continue
        tokens.append(token)
        tokens.extend(_extras(token))
    return tokens


def match_tokens(text: str) -> list[str]:
    """Inhaltliche Suchwörter inklusive kleiner Gleichsetzungen (online/elektronisch)."""
    seen = []
    for token in tokenize(text):
        if token in _STOP or token in _WEAK:
            continue
        if token not in seen:
            seen.append(token)
    return seen


def distinctive_tokens(text: str) -> list[str]:
    seen = []
    for token in match_tokens(text):
        if token in {"elektron", "anbiet", "leitung", "auftakt", "pflicht"}:
            continue
        if token not in seen:
            seen.append(token)
    return seen


# --- Index ------------------------------------------------------------------

class Index:
    def __init__(self, chunks: list[dict], embeddings: np.ndarray, model) -> None:
        self.chunks = chunks
        self.embeddings = embeddings
        self.model = model
        self.by_id = {chunk["id"]: chunk for chunk in chunks}
        corpus = [tokenize(chunk["search_text"]) for chunk in chunks]
        self.bm25 = BM25Okapi(corpus)
        self.ozg_mentions_ki = any(
            re.search(r"\bKI\b|Künstliche Intelligenz", chunk["text"], re.I)
            for chunk in chunks
            if chunk["doc"] == "ozg"
        )

    def search(self, question: str, limit: int = 8) -> list[dict]:
        tokens = tokenize(question)
        if not tokens:
            tokens = tokenize(question, keep_stop=True)
        bm25_scores = self.bm25.get_scores(tokens)
        bm25_rank = list(np.argsort(bm25_scores)[::-1][:40])
        query_vec = self._embed([question])[0]
        sims = self.embeddings @ query_vec
        sem_rank = list(np.argsort(sims)[::-1][:40])
        fused: dict[int, float] = {}
        for rank, idx in enumerate(bm25_rank, start=1):
            if bm25_scores[idx] <= 0:
                continue
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (60 + rank)
        for rank, idx in enumerate(sem_rank, start=1):
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (60 + rank)
        ordered = sorted(fused, key=lambda i: fused[i], reverse=True)
        results = []
        for idx in ordered[: limit * 3]:
            chunk = self.chunks[idx]
            results.append(
                {
                    "chunk": chunk,
                    "rrf": fused[idx],
                    "bm25": float(bm25_scores[idx]),
                    "semantic": float(sims[idx]),
                }
            )
        return results

    def _embed(self, texts: list[str]) -> np.ndarray:
        vectors = [np.asarray(vector, dtype=np.float32) for vector in self.model.embed(texts)]
        matrix = np.vstack(vectors)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0] = 1
        return matrix / norms


def _embed_chunks(model, chunks: list[dict]) -> np.ndarray:
    texts = []
    for chunk in chunks:
        heading = " ".join(
            part
            for part in (
                chunk.get("doc_title"),
                chunk.get("section"),
                chunk.get("citation"),
            )
            if part
        )
        texts.append((heading + "\n" + chunk["text"])[:1400])
    vectors = []
    batch = 32
    for start in range(0, len(texts), batch):
        piece = texts[start : start + batch]
        vectors.extend(np.asarray(vector, dtype=np.float32) for vector in model.embed(piece))
    matrix = np.vstack(vectors)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1
    return matrix / norms


def _load_model():
    from fastembed import TextEmbedding

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    return TextEmbedding(model_name=MODEL_NAME, cache_dir=str(MODEL_DIR))


def ensure_index(force: bool = False) -> Index:
    global _INDEX
    with _LOCK:
        if _INDEX is not None and not force:
            return _INDEX
        DATA.mkdir(parents=True, exist_ok=True)
        meta_path = DATA / "meta.json"
        chunks_path = DATA / "chunks.json"
        emb_path = DATA / "embeddings.npy"
        fresh = force
        if not (meta_path.is_file() and chunks_path.is_file() and emb_path.is_file()):
            fresh = True
        else:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("model") != MODEL_NAME:
                fresh = True
            pdf_mtime = max(OZG_PDF.stat().st_mtime, REPORT_PDF.stat().st_mtime)
            if meta.get("pdf_mtime", 0) < pdf_mtime:
                fresh = True
        model = _load_model()
        if fresh:
            chunks = build_chunks()
            embeddings = _embed_chunks(model, chunks)
            chunks_path.write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
            np.save(emb_path, embeddings)
            meta_path.write_text(
                json.dumps(
                    {
                        "model": MODEL_NAME,
                        "chunks": len(chunks),
                        "pdf_mtime": max(OZG_PDF.stat().st_mtime, REPORT_PDF.stat().st_mtime),
                    }
                ),
                encoding="utf-8",
            )
        else:
            chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
            embeddings = np.load(emb_path)
        _INDEX = Index(chunks, embeddings, model)
        return _INDEX


# --- Antworten --------------------------------------------------------------

_LEGAL_DUTY = re.compile(
    r"gesetzlich\w*|"
    r"rechtliche[rsn]?\s+pflicht|"
    r"\bpflicht\b|"
    r"ist\s+.+\s+verpflicht\w*",
    re.IGNORECASE,
)
_MEASURE_Q = re.compile(r"maßnahme\s+(\d+)", re.IGNORECASE)
_KENNZAHL_Q = re.compile(r"kennzahl\s+([A-Za-z]\.\d+)|\b([A-Za-z]\.\d+)\b", re.IGNORECASE)
_PARAGRAPH_Q = re.compile(
    r"§\s*(\d+[a-z]?)(?:\s*abs(?:atz|\.)?\.?\s*(\d+))?",
    re.IGNORECASE,
)
_CHAPTER_Q = re.compile(r"kapitel\s+(\d+(?:\.\d+)?)", re.IGNORECASE)


def _asks_legal_duty(question: str) -> bool:
    if not _LEGAL_DUTY.search(question):
        return False
    # „Müssen Bund und Länder … anbieten?“ ist eine Inhaltsfrage, keine Ja/Nein-Pflichtfrage.
    if re.match(r"^\s*müssen\b", question, re.I) and "pflicht" not in question.lower() and "gesetzlich" not in question.lower():
        return False
    return bool(re.search(r"\b(ist|sind|gilt|besteht|gibt|muss|müssen|pflicht)\b", question, re.I))


def _question_wants_ki(question: str) -> bool:
    return bool(re.search(r"\bKI\b|Künstliche Intelligenz", question, re.I))


def _structural_chunks(index: Index, question: str) -> list[dict]:
    found: list[dict] = []
    seen = set()

    def add(chunk: dict) -> None:
        if chunk["id"] not in seen:
            seen.add(chunk["id"])
            found.append(chunk)

    measure = _MEASURE_Q.search(question)
    if measure:
        number = measure.group(1)
        for chunk in index.chunks:
            if chunk.get("measure") == number:
                add(chunk)
    kennzahl = _KENNZAHL_Q.search(question)
    if kennzahl and re.search(r"kennzahl", question, re.I):
        kid = (kennzahl.group(1) or kennzahl.group(2)).upper()
        kid = kid[0] + kid[1:]
        for chunk in index.chunks:
            if (chunk.get("kennzahl") or "").upper() == kid.upper():
                add(chunk)
    paragraph = _PARAGRAPH_Q.search(question)
    if paragraph:
        section_id = paragraph.group(1).lower()
        absatz = paragraph.group(2)
        for chunk in index.chunks:
            if chunk["doc"] != "ozg" or chunk.get("section_id", "").lower() != section_id:
                continue
            if absatz and chunk.get("absatz") != absatz:
                continue
            add(chunk)
    chapter = _CHAPTER_Q.search(question)
    if chapter and not measure and not kennzahl:
        chapter_id = chapter.group(1)
        for chunk in index.chunks:
            if chunk.get("chapter_id") == chapter_id and chunk["doc"] == "bericht":
                add(chunk)
    return found


_CANON = {
    "online": "elektron",
    "elektronisch": "elektron",
    "elektronische": "elektron",
    "elektronischen": "elektron",
    "elektronischer": "elektron",
    "elektronisches": "elektron",
    "anbieten": "anbiet",
    "anzubieten": "anbiet",
    "angeboten": "anbiet",
    "angebot": "anbiet",
    "angebote": "anbiet",
    "leitet": "leitung",
    "leiten": "leitung",
    "leiter": "leitung",
    "auftaktsitzung": "auftakt",
    "auftaktsitz": "auftakt",
}


def _canon_tokens(text: str) -> set[str]:
    out = set()
    for token in tokenize(text):
        if token in _STOP or token in _WEAK:
            continue
        out.add(_CANON.get(token, token))
    return out


def _covered_text(question: str, text: str) -> int:
    return len(_canon_tokens(question) & _canon_tokens(text))


def _accept(hit: dict, question: str, structural_ids: set[str]) -> bool:
    chunk = hit["chunk"]
    if chunk["id"] in structural_ids:
        return True
    overlap = _covered_text(question, chunk["search_text"])
    semantic = hit["semantic"]
    if _question_wants_ki(question):
        if not re.search(r"\bKI\b|Künstliche Intelligenz", chunk["text"], re.I):
            return False
    if not _canon_tokens(question):
        return semantic >= 0.55 and hit["bm25"] > 0
    if overlap >= 2 and (hit["bm25"] > 0 or semantic >= 0.30):
        return True
    if overlap >= 1 and semantic >= 0.48:
        return True
    if overlap >= 1 and hit["bm25"] >= 3.5 and semantic >= 0.34:
        return True
    return False


def _sentences(text: str) -> list[str]:
    """Sätze trennen, ohne Abkürzungen wie Dr. oder Nr. zu zerschneiden."""
    protected = text
    for abbr in (
        "Dr", "Prof", "Abs", "Nr", "Art", "S", "z", "B", "bzw", "u", "ggf", "bspw",
        "BGBl", "ABl", "ff", "usw", "etc", "bzw", "ca", "Mio", "Mrd",
    ):
        protected = re.sub(rf"\b{abbr}\.", abbr + "∯", protected)
    protected = protected.replace("z∯ B∯", "z∯ B∯")
    # „19. Juli“ ist kein Satzende.
    protected = re.sub(r"(\d)\.(\s+)", r"\1∯\2", protected)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ])", protected)
    return [part.replace("∯", ".").strip() for part in parts if part.strip()]


def _best_excerpt(chunk: dict, question: str, focus: str | None = None) -> str:
    text = chunk["text"]
    if chunk.get("kennzahl"):
        return text
    if chunk.get("measure") and not re.search(r"was steht|worum geht|inhalt", question, re.I):
        sentences = _sentences(text)
        bits: list[str] = []
        if sentences:
            bits.append(sentences[0])
        if focus and focus not in bits:
            bits.append(focus)
        excerpt = " ".join(bits).strip()
        line = re.search(r"Beteiligte Ressorts:[^.]+", text)
        if line and line.group(0) not in excerpt:
            excerpt = excerpt + " " + line.group(0).strip() + "."
        return excerpt
    if chunk.get("measure") and (
        re.search(r"was steht|worum geht|inhalt", question, re.I) or focus is None and chunk["id"].startswith("bericht-massnahme")
    ):
        if re.search(r"was steht|worum geht|inhalt", question, re.I):
            return _measure_excerpt(text)
    sentences = _sentences(text)
    if not sentences:
        return text[:700]
    question_terms = _canon_tokens(question)
    scored = [(index, _covered_text(question, sentence)) for index, sentence in enumerate(sentences)]
    if focus:
        start = next((index for index, sentence in enumerate(sentences) if sentence == focus), None)
    else:
        start = None
    if start is None:
        start = max(scored, key=lambda item: item[1])[0]
    have: set[str] = set()
    picked: list[int] = []
    order = [start] + [index for index, _ in scored if index != start]
    for index in order:
        sentence_terms = _canon_tokens(sentences[index]) & question_terms
        if index != start and not (sentence_terms - have):
            continue
        if index != start and not sentence_terms:
            continue
        picked.append(index)
        have |= sentence_terms
        if len(picked) >= 3:
            break
    excerpt = " ".join(sentences[index] for index in sorted(picked)).strip()
    if chunk.get("measure") and "Beteiligte Ressorts:" in text and "Beteiligte Ressorts:" not in excerpt:
        line = re.search(r"Beteiligte Ressorts:[^.]+", text)
        if line:
            excerpt = excerpt + " " + line.group(0).strip() + "."
    return excerpt or text[:700]


def _measure_excerpt(text: str) -> str:
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text) if part.strip()]
    head = " ".join(sentences[:3])
    line = re.search(r"Beteiligte Ressorts:[^.]+", text)
    if line and line.group(0) not in head:
        head = head + " " + line.group(0).strip() + "."
    return head.strip()


def _public_chunk(chunk: dict, quote: str) -> dict:
    return {
        "doc": chunk["doc"],
        "kind": chunk["kind"],
        "doc_title": chunk["doc_title"],
        "citation": chunk["citation"],
        "section": chunk.get("section"),
        "locator": chunk.get("locator"),
        "absatz": chunk.get("absatz"),
        "page_label": chunk.get("page_label"),
        "url": chunk.get("url"),
        "url_label": chunk.get("url_label"),
        "quote": quote,
    }


def _choose_by_sentence(
    index: Index,
    question: str,
    accepted: list[dict],
    structural_ids: set[str],
    ki_duty: bool,
) -> dict[str, dict]:
    pool: list[dict] = []
    for hit in accepted:
        chunk = hit["chunk"]
        if ki_duty and chunk["doc"] == "ozg":
            if not re.search(r"\bKI\b|Künstliche Intelligenz", chunk["text"], re.I):
                continue
        pool.append(hit)
    if not pool:
        return {}

    named = [
        hit
        for hit in pool
        if hit["chunk"]["id"] in structural_ids
        and (hit["chunk"].get("measure") or hit["chunk"].get("kennzahl"))
    ]
    if named and (_MEASURE_Q.search(question) or re.search(r"kennzahl", question, re.I)):
        chosen: dict[str, dict] = {}
        for hit in named:
            chosen[hit["chunk"]["doc"]] = hit
        return chosen

    if ki_duty and re.search(r"Verwaltung", question):
        admin_measures = [
            hit
            for hit in pool
            if hit["chunk"].get("measure")
            and re.search(r"Verwaltung", hit["chunk"]["text"])
            and re.search(r"\bKI\b|Künstliche Intelligenz", hit["chunk"]["text"])
        ]
        if admin_measures:
            pool = admin_measures

    pairs: list[tuple[dict, str]] = []
    for hit in pool[:18]:
        sentences = [sentence for sentence in _sentences(hit["chunk"]["text"]) if len(sentence) > 40]
        if not sentences:
            continue
        for sentence in sentences[:8]:
            if hit["chunk"]["id"] not in structural_ids and _covered_text(question, sentence) == 0:
                continue
            pairs.append((hit, sentence))
    if not pairs:
        return {}

    matrix = index._embed([sentence for _, sentence in pairs])
    query = index._embed([question])[0]
    sims = matrix @ query
    wants_admin = bool(re.search(r"Verwaltung", question))
    best: dict[str, tuple] = {}
    for (hit, sentence), sim in zip(pairs, sims):
        covered = _covered_text(question, sentence)
        structural = hit["chunk"]["id"] in structural_ids
        if not structural and covered < 1:
            continue
        if not structural and float(sim) < 0.40 and covered < 2:
            continue
        score = float(sim) + 0.08 * covered
        if ki_duty and hit["chunk"].get("measure") and wants_admin and re.search(r"Verwaltung", sentence):
            score += 0.07
        doc = hit["chunk"]["doc"]
        current = best.get(doc)
        if current is None or score > current[0]:
            best[doc] = (score, hit, sentence, float(sim))

    if len(best) == 2:
        top = max(item[0] for item in best.values())
        for doc, item in list(best.items()):
            if item[1]["chunk"]["id"] in structural_ids:
                continue
            if top - item[0] > 0.12 and item[3] < 0.62:
                del best[doc]

    chosen = {}
    for doc, (_score, hit, sentence, sim) in best.items():
        picked = dict(hit)
        picked["focus"] = sentence
        picked["sentence_sim"] = sim
        chosen[doc] = picked
    return chosen


def answer_question(question: str) -> dict:
    question = (question or "").strip()
    if not question:
        return {
            "answered": False,
            "question": question,
            "parts": [],
            "note": "Bitte eine Frage eingeben.",
        }
    index = ensure_index()
    structural = _structural_chunks(index, question)
    structural_ids = {chunk["id"] for chunk in structural}
    hits = index.search(question)
    # Strukturelle Treffer nach vorn, damit „Maßnahme 8“ nicht von einem ähnlichen Absatz verdrängt wird.
    merged: list[dict] = []
    seen = set()
    for chunk in structural:
        merged.append({"chunk": chunk, "rrf": 1.0, "bm25": 99.0, "semantic": 1.0})
        seen.add(chunk["id"])
    for hit in hits:
        if hit["chunk"]["id"] in seen:
            continue
        merged.append(hit)
        seen.add(hit["chunk"]["id"])

    accepted = [hit for hit in merged if _accept(hit, question, structural_ids)]
    legal = _asks_legal_duty(question)
    wants_ki = _question_wants_ki(question)

    chosen = _choose_by_sentence(index, question, accepted, structural_ids, legal and wants_ki)

    if legal and wants_ki:
        return _answer_ki_duty(question, index, chosen.get("bericht"))

    if not chosen:
        return {
            "answered": False,
            "question": question,
            "parts": [],
            "note": (
                "Dazu steht in den beiden Dokumenten nichts. "
                "Es wird nichts ergänzt, was dort nicht steht."
            ),
        }

    parts = []
    for doc in ("ozg", "bericht"):
        hit = chosen.get(doc)
        if not hit:
            continue
        chunk = hit["chunk"]
        quote = _best_excerpt(chunk, question, hit.get("focus"))
        lead = _lead_for(chunk, question)
        parts.append(
            {
                "lead": lead,
                "source": _public_chunk(chunk, quote),
            }
        )
    return {"answered": True, "question": question, "parts": parts, "note": None}


def _lead_for(chunk: dict, question: str) -> str:
    if chunk["doc"] == "ozg":
        if chunk.get("absatz"):
            return (
                f"Im Onlinezugangsgesetz, § {chunk['section_id']} Absatz {chunk['absatz']}, steht:"
            )
        return f"Im Onlinezugangsgesetz, § {chunk['section_id']}, steht:"
    if chunk.get("measure"):
        title = chunk.get("measure_title") or ""
        if title:
            return f"Im Ergebnisbericht steht in Maßnahme {chunk['measure']} „{title}“:"
        return f"Im Ergebnisbericht steht in Maßnahme {chunk['measure']}:"
    if chunk.get("kennzahl"):
        where = chunk.get("chapter_label") or "im Ergebnisbericht"
        page = chunk.get("page_label") or ""
        return f"In {where}" + (f", {page}," if page else "") + " steht:"
    where = chunk.get("chapter_label") or "im Ergebnisbericht"
    page = chunk.get("page_label") or ""
    return f"In {where}" + (f", {page}," if page else "") + " steht:"


def _answer_ki_duty(question: str, index: Index, report_hit: dict | None) -> dict:
    parts = []
    if index.ozg_mentions_ki:
        ozg_lead = "Im Onlinezugangsgesetz gibt es Stellen, die Künstliche Intelligenz nennen. Sie werden getrennt vom Strategiepapier zitiert."
    else:
        ozg_lead = (
            "Im Onlinezugangsgesetz steht keine Pflicht, KI in der Verwaltung einzusetzen. "
            "Künstliche Intelligenz kommt in diesem Gesetz nicht vor."
        )
    parts.append(
        {
            "lead": ozg_lead,
            "source": {
                "doc": "ozg",
                "kind": "gesetz",
                "doc_title": "Onlinezugangsgesetz",
                "citation": "Onlinezugangsgesetz (durchsucht, keine Stelle zu KI)",
                "section": "Gesamtes Gesetz",
                "locator": "keine passende Stelle",
                "absatz": None,
                "page_label": "10 Seiten, durchsucht",
                "url": OZG_HOME_URL,
                "url_label": "Gesetz auf gesetze-im-internet.de",
                "quote": None,
            },
        }
    )
    if report_hit:
        chunk = report_hit["chunk"]
        quote = _best_excerpt(chunk, question, report_hit.get("focus"))
        mentions_plan = "Aktionsplan" in (chunk["text"] or "")
        if mentions_plan:
            plan = "Dort ist von einem Aktionsplan die Rede, nicht von einer gesetzlichen Pflicht."
        else:
            plan = "Die Stelle beschreibt eine Maßnahme in einem Strategiepapier, nicht eine gesetzliche Pflicht."
        lead = (
            "Der Ergebnisbericht ist ein Strategiepapier der Bundesregierung und kein Gesetz. "
            + plan
        )
        parts.append({"lead": lead, "source": _public_chunk(chunk, quote)})
    else:
        parts.append(
            {
                "lead": (
                    "Auch der Ergebnisbericht „Deutschland als KI-Nation 2030“ ist ein Strategiepapier "
                    "und kein Gesetz. Eine gesetzliche Pflicht zum KI-Einsatz steht dort in den "
                    "gefundenen Stellen nicht."
                ),
                "source": {
                    "doc": "bericht",
                    "kind": "strategiepapier",
                    "doc_title": REPORT_TITLE,
                    "citation": f"{REPORT_TITLE} (keine Stelle, die eine gesetzliche Pflicht ausspricht)",
                    "section": None,
                    "locator": "keine passende Stelle",
                    "absatz": None,
                    "page_label": None,
                    "url": REPORT_PDF_URL,
                    "url_label": "Amtliches PDF",
                    "quote": None,
                },
            }
        )
    return {
        "answered": True,
        "question": question,
        "parts": parts,
        "note": "Die beiden Dokumente werden getrennt wiedergegeben und nicht zu einer gemeinsamen Pflicht zusammengezogen.",
    }
