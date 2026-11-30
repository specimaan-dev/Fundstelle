"""Liest die beiden PDFs ein und baut den lokalen Suchindex.

Beim ersten Mal wird ein kleines Sprachmodell heruntergeladen.
Dafür ist kein Konto und kein Schlüssel nötig. Danach läuft die Suche offline.
"""

from suche import ensure_index


def main() -> None:
    index = ensure_index(force=True)
    print(f"Index fertig: {len(index.chunks)} Textstellen.")


if __name__ == "__main__":
    main()
