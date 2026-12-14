"""Resume text extraction. PyMuPDF for PDF, python-docx for DOCX, plain read
for text. Both binary parsers are optional imports -- the app still runs (and
still accepts .txt/.md) if neither is installed."""
from __future__ import annotations

import io

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

try:
    import docx  # python-docx
except ImportError:
    docx = None


class ParseError(Exception):
    pass


def extract_text(filename: str, data: bytes) -> str:
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        return _pdf(data)
    if name.endswith((".docx", ".doc")):
        return _docx(data)
    if name.endswith((".txt", ".md", ".text", "")):
        return data.decode("utf-8", errors="replace")
    # Unknown extension: sniff the magic bytes before giving up.
    if data[:4] == b"%PDF":
        return _pdf(data)
    if data[:2] == b"PK":
        return _docx(data)
    return data.decode("utf-8", errors="replace")


def _pdf(data: bytes) -> str:
    if fitz is None:
        raise ParseError("PDF support needs PyMuPDF: pip install pymupdf")
    with fitz.open(stream=data, filetype="pdf") as doc:
        pages = [page.get_text("text") for page in doc]
    text = "\n".join(pages).strip()
    if len(text) < 200:
        raise ParseError(
            "Almost no text layer found -- this looks like a scanned PDF. "
            "OCR (Tesseract) is the production fallback; for now, upload a "
            "text-based PDF or DOCX."
        )
    return text


def _docx(data: bytes) -> str:
    if docx is None:
        raise ParseError("DOCX support needs python-docx: pip install python-docx")
    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n".join(x for x in parts if x.strip()).strip()
