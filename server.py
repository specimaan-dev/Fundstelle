"""Kleine lokale Webseite für Fragen an die zwei hinterlegten PDFs."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

import suche

ROOT = Path(__file__).resolve().parent
PAGE = ROOT / "static" / "index.html"
PORT = 47211


@asynccontextmanager
async def lifespan(_app: FastAPI):
    suche.ensure_index()
    yield


app = FastAPI(title="Fragen an zwei amtliche Texte", lifespan=lifespan)


class Frage(BaseModel):
    frage: str


@app.get("/")
def home() -> FileResponse:
    return FileResponse(PAGE)


@app.get("/api/status")
def status() -> dict:
    index = suche.ensure_index()
    return {
        "bereit": True,
        "stellen": len(index.chunks),
        "modell": suche.MODEL_NAME,
        "dokumente": [
            {
                "titel": "Onlinezugangsgesetz",
                "art": "Gesetz",
                "url": suche.OZG_PDF_URL,
            },
            {
                "titel": suche.REPORT_TITLE,
                "art": "Strategiepapier der Bundesregierung, 02.11.2026",
                "url": suche.REPORT_PDF_URL,
                "seite": suche.REPORT_PAGE_URL,
            },
        ],
    }


@app.post("/api/frage")
def frage(body: Frage) -> dict:
    return suche.answer_question(body.frage)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=PORT)
