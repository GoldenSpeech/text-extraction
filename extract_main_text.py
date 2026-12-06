#!/usr/bin/env python3

from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

# "<!-- page 12 of 340 -->"
PAGE_MARKER_RE = re.compile(r"<!--\s*page\s+(\d+)\s*(?:of\s*\d+\s*)?-->", re.I)

# Footnote blocks wrapped in HTML (what the docvortex pipeline produces).
HTML_NOTE_RE = re.compile(
    r"<(small|aside|sup)\b[^>]*>.*?</\1\s*>",
    re.I | re.S,
)
# A whole HTML element that carries the footnote class.
HTML_NOTE_CLASS_RE = re.compile(
    r"<(span|div|p|section)\b[^>]*class\s*=\s*[\"'][^\"']*footnote[^\"']*[\"'][^>]*>"
    r".*?</\1\s*>",
    re.I | re.S,
)
# Markdown / Pandoc footnote definitions:  [^1]: text
MD_NOTE_RE = re.compile(r"^[ \t]*\[\^[^\]]+\]:.*(?:\n[ \t]+\S.*)*", re.M)

# A footnote that was flattened to plain text: "(1) ...", "[3] ...", "4. ..."
NOTE_MARK_RE = re.compile(
    r"^[ \t]*(?:[\(\[]\s*(?:\d{1,3}|[a-zA-Z]{1,2})\s*[\)\]]|"
    r"\d{1,3}[.)])\s+\S"
)

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
HTML_TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")

# Page numbers, including OCR-garbled ones ("IO" for "10", "l2" for "12").
ROMAN_RE = re.compile(r"^[IVXLCDM]+$", re.I)
OCR_DIGIT_MAP = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "L": "1"})

# OCR artefacts.
HYPHEN_SPACE_RE = re.compile(
    r"(?P<head>[A-Za-zÀ-ÖØ-öø-ÿŒœ]+['’]?)"
    r"(?P<dash>[-‐‑])"
    r"[ \u00a0]"
    r"(?P<word>[A-Za-zÀ-ÖØ-öø-ÿŒœ])"
)
DIGIT_SPACE_RE = re.compile(r"(?<=\d)[  ](?=\d{3}(?!\d))")
OCR_YEAR_RE = re.compile(r"\b1[6-9][0-9OoIlSsB]{2}\b")
OCR_YEAR_MAP = str.maketrans(
    {"O": "0", "o": "0", "I": "1", "l": "1", "S": "5", "B": "8"}
)

# Characters that can end a paragraph.
TERMINAL_PUNCT = ".!?…»”\"')"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def is_page_number(text: str) -> bool:
    """True for a standalone page number, including OCR-garbled forms."""
    s = text.strip().rstrip(".")
    if not s or len(s) > 6:
        return False
    if s.isdigit() or ROMAN_RE.match(s):
        return True
    return s.translate(OCR_DIGIT_MAP).isdigit()


def normalize_key(text: str) -> str:
    """Canonical form of a running head, used to match across pages.

    Punctuation, dashes and spacing differences (OCR noise) are ignored, so
    "L'ENFANCE. - LA RÉVOLUTION. — LA TERREUR" and
    "L'ENFANCE.  LA RÉVOLUTION. — LA TERREUR" share the same key.
    """
    s = re.sub(r"[^0-9A-Za-zÀ-ÖØ-öø-ÿŒœ]+", "", text)
    return s.upper()


def is_heading(block: str) -> bool:
    return bool(re.match(r"^[ \t]*#{1,6}[ \t]+\S", block))


def strip_html(text: str) -> str:
    text = HTML_COMMENT_RE.sub("", text)
    text = HTML_TAG_RE.sub("", text)
    return html.unescape(text)


def split_pages(text: str) -> list[tuple[int, str]]:
    """Split the file into (page_number, page_body) pairs."""
    parts = PAGE_MARKER_RE.split(text)
    pages: list[tuple[int, str]] = []
    if len(parts) == 1:                       # no page markers at all
        return [(1, text)]
    # parts == [pre, num, body, num, body, ...]
    for i in range(1, len(parts), 2):
        num = int(parts[i]) if parts[i].isdigit() else len(pages) + 1
        body = parts[i + 1] if i + 1 < len(parts) else ""
        pages.append((num, body))
    return pages


def split_blocks(page_text: str) -> list[str]:
    """Split a page into blank-line-separated blocks (paragraphs)."""
    blocks = [b.strip() for b in re.split(r"\n[ \t]*\n", page_text)]
    return [b for b in blocks if b]


def drop_note_blocks(blocks: list[str]) -> list[str]:
    """Remove footnote blocks (HTML-wrapped or flattened to plain text)."""
    kept: list[str] = []
    for block in blocks:
        if HTML_NOTE_RE.search(block) or HTML_NOTE_CLASS_RE.search(block):
            continue
        # Markdown / Pandoc footnote definitions: "[^1]: the note text"
        block = MD_NOTE_RE.sub("", block).strip()
        if not block:
            continue
        kept.append(block)
    # Plain-text footnotes always sit at the very end of a page.
    end = len(kept)
    while end > 0 and NOTE_MARK_RE.match(kept[end - 1]):
        end -= 1
    return kept[:end]


# ---------------------------------------------------------------------------
# Running heads and feet
# ---------------------------------------------------------------------------

def collect_running_heads(pages: list[list[str]]) -> set[str]:
    """Find the texts repeated at the top of several pages (running titles)."""
    counts: dict[str, set[int]] = {}
    for idx, blocks in enumerate(pages):
        if idx == 0:
            continue                     # page 1 may be a title page
        for block in blocks[:2]:
            key = normalize_key(block)
            if len(key) >= 4:
                counts.setdefault(key, set()).add(idx)
    # A running head appears on at least two pages.
    return {k for k, p in counts.items() if len(p) >= 2}


def strip_running_heads(blocks: list[str], heads: set[str], is_first_page: bool) -> list[str]:
    """Remove the running head at the top of a page.

    On a title page (one that carries markdown headings) the title block is
    kept as it is; everywhere else the repeated titles and the page number
    go away.
    """
    if not blocks:
        return blocks

    def is_head(block: str) -> bool:
        return is_page_number(block) or normalize_key(block) in heads

    if is_first_page and any(is_heading(b) for b in blocks[:3]):
        # Title page: keep the headings and their immediate subtitle lines,
        # but drop a plain running title or page number that precedes them.
        i = 0
        while i < len(blocks) and not is_heading(blocks[i]):
            if is_head(blocks[i]):
                i += 1
                continue
            break
        return blocks[i:]

    i = 0
    while i < len(blocks) and is_head(blocks[i]):
        i += 1
    return blocks[i:]


def strip_running_foot(blocks: list[str]) -> list[str]:
    """Remove a trailing page number (the running foot)."""
    end = len(blocks)
    while end > 0 and is_page_number(blocks[end - 1]):
        end -= 1
    return blocks[:end]


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def remove_ref_markers(text: str) -> str:
    """Remove the inline footnote markers from the body text.

    A marker is a parenthesised label made only of digits or of a few Roman
    letters — "(1)", "(4)", "(I)", "(i)" — that follows a word or a dotted
    gap.  The marker is deleted together with the space that precedes it, so
    that "le..... (4), et" becomes "le....., et" and not "le..... , et".

    A parenthetical that contains anything else ("(1783-1794)", "(Mlle
    Tascher)") is left untouched.
    """
    # The marker and the space that precedes it are removed together; the
    # space is only consumed when it directly links the marker to the word
    # before it, so that French spacing before a colon ("dire :") survives.
    text = re.sub(
        r"(?<=[\w»”\"'.])[  ]?[\(\[][  ]*"
        r"(?:\d{1,3}|[IVXivx]{1,3})[  ]*[\)\]]",
        "",
        text,
    )
    return text


def extract(text: str) -> list[str]:
    """Return the main text of every page, headers/feet/footnotes removed."""
    raw_pages = split_pages(text)
    page_blocks = [drop_note_blocks(split_blocks(body)) for _, body in raw_pages]
    heads = collect_running_heads(page_blocks)

    out: list[str] = []
    for idx, blocks in enumerate(page_blocks):
        blocks = strip_running_heads(blocks, heads, idx == 0)
        blocks = strip_running_foot(blocks)

        pieces: list[str] = []
        for block in blocks:
            block = strip_html(block)
            block = re.sub(r"^[ \t]*#{1,6}[ \t]*", "", block)   # keep heading text
            if repair_ocr:
                block = join_soft_hyphens(block)
            block = re.sub(r"[ \t]+", " ", block).strip()
            if block:
                pieces.append(block)

        page = "\n\n".join(pieces)
        page = remove_ref_markers(page)
        out.append(page)
    return out


def join_pages(pages: list[str]) -> str:
    """Merge the pages into one continuous text.

    A page that starts with a lower-case letter continues the previous
    paragraph; a word broken by a page break ("possé-" / "dait") is rejoined.
    """
    chunks: list[str] = []
    for page in pages:
        if not page.strip():
            continue
        if not chunks:
            chunks.append(page)
            continue
        prev = chunks[-1]
        prev_paras = prev.split("\n\n")
        last = prev_paras[-1]
        first_paras = page.split("\n\n")
        first = first_paras[0]
        if last.endswith("-") and first[:1].islower():
            last = last[:-1] + first
            first_paras[0] = ""
            prev_paras[-1] = last
            chunks[-1] = "\n\n".join(prev_paras)
            page = "\n\n".join(p for p in first_paras if p)
        elif last and last.rstrip()[-1:] not in TERMINAL_PUNCT and first[:1].islower():
            prev_paras[-1] = last.rstrip() + " " + first
            chunks[-1] = "\n\n".join(prev_paras)
            page = "\n\n".join(first_paras[1:])
        chunks.append(page)
    return "\n\n".join(c for c in chunks if c.strip())


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output")
    args = ap.parse_args(argv)

    text = Path(args.input).read_text(encoding="utf-8")
    pages = extract(text)
    result = join_pages(pages)

    Path(args.output).write_text(result.rstrip() + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
