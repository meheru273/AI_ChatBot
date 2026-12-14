"""Supplier spec-sheet PDFs -> chunks.

Spec sheets are short (one or two pages), so each page becomes one chunk:
splitting further would separate an ingredient list from the product it
belongs to, which is exactly the link the recall responder needs later.
"""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader

from stream.ingest.publisher import Doc

DOC_TYPE = "supplier_doc"


def _clean(text: str) -> str:
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def supplier_docs(folder: Path, tenant_id: str) -> list[Doc]:
    docs = []
    for path in sorted(folder.glob("*.pdf")):
        reader = PdfReader(path)
        title = (reader.metadata.title if reader.metadata else None) or path.stem
        for page_no, page in enumerate(reader.pages):
            text = _clean(page.extract_text() or "")
            if not text:
                continue  # a scanned page would need OCR; skip rather than index nothing
            docs.append(
                Doc(
                    tenant_id=tenant_id,
                    doc_id=f"supplier:{path.name}#{page_no}",
                    doc_type=DOC_TYPE,
                    source=f"Supplier spec: {title}",
                    content=text,
                    metadata={"file": path.name, "page": str(page_no + 1)},
                )
            )
    return docs
