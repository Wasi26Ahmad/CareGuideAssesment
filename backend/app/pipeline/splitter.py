import re
from dataclasses import dataclass
from app.pipeline.pdf import ExtractedPage


@dataclass
class PageGroup:
    page_start: int
    page_end: int
    text: str
    avg_ocr_confidence: float | None


_START_PATTERNS = [
    re.compile(r"\bpage\s+1\s+of\s+\d+\b", re.IGNORECASE),
    re.compile(r"\b(tax\s+)?invoice\s*(no\.?|number|#)\s*[:\-]?\s*[A-Z0-9\-/]+", re.IGNORECASE),
]


def split_pages_into_invoices(pages: list[ExtractedPage]) -> list[PageGroup]:
    """
    Group pages into logical invoices.
    Detects invoice start markers (e.g. 'Page 1 of N' or new 'Invoice No' header).
    Falls back to a single group if no clear split is found.
    """
    if not pages:
        return []
    if len(pages) == 1:
        return [
            PageGroup(
                page_start=pages[0].page_number,
                page_end=pages[0].page_number,
                text=pages[0].text,
                avg_ocr_confidence=pages[0].ocr_confidence,
            )
        ]

    split_indices: list[int] = [0]
    for idx in range(1, len(pages)):
        text_head = pages[idx].text[:600]
        is_page_one = bool(_START_PATTERNS[0].search(text_head))
        has_inv_header = bool(_START_PATTERNS[1].search(text_head))
        # Avoid splitting if previous page ended mid-table and this is "Page 2 of 3"
        is_continuation = bool(re.search(r"\bpage\s+[2-9]\d*\s+of\s+\d+\b", text_head, re.IGNORECASE))
        if (is_page_one or has_inv_header) and not is_continuation:
            split_indices.append(idx)

    groups: list[PageGroup] = []
    for i, start_idx in enumerate(split_indices):
        end_idx = (split_indices[i + 1] - 1) if i + 1 < len(split_indices) else (len(pages) - 1)
        slice_pages = pages[start_idx : end_idx + 1]
        confs = [p.ocr_confidence for p in slice_pages if p.ocr_confidence is not None]
        avg_conf = round(sum(confs) / len(confs), 4) if confs else None
        combined_text = "\n\n--- PAGE BREAK ---\n\n".join(
            f"[Page {p.page_number}]\n{p.text}" for p in slice_pages
        )
        groups.append(
            PageGroup(
                page_start=slice_pages[0].page_number,
                page_end=slice_pages[-1].page_number,
                text=combined_text,
                avg_ocr_confidence=avg_conf,
            )
        )
    return groups
