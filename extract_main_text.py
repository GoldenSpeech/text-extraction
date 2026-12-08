#!/usr/bin/env python3

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


def strip_footnotes(text: str) -> str:
    """Remove footnote blocks."""
    text = re.sub(r"\n\((.*)\n", "", text)
    return re.sub(r"<small>(.*)</small>", "", text)
    

def strip_headers(text: str) -> str:
    """Remove header blocks."""
    text = '\n'.join(text.splitlines()[2:])
    text = re.sub(r"\n(.*)\. (-|—)(.*)\n\n(.*)\. (-|—)(.*)\n", "", text)
    text = re.sub(
        r"(\n\n)<!--\s*page\s+(\d+)\s*(?:of\s*\d+\s*)?-->\n\n(.*)(\n\n)(.*)",
        "\n              "+"-"*107+"\n",
        text
    )
    return re.sub(r"\n+(\b(.){1,2}\b)+\n", "", text)


def remove_ref_markers(text: str) -> str:
    """Remove the inline footnote markers from the body text."""
    return re.sub(
        r"(?<=[\w»”\"'.])[  ]?[\(\[][  ]*"
        r"(?:\d{1,3}|[IVXirvx]{1,3})[  ]*[\)\]]",
        "",
        text
    )

def extract(text: str) -> list[str]:
    """Return the main text of every page, headers/footnotes removed."""
    return remove_ref_markers(strip_footnotes(strip_headers(text)))



def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output")
    args = ap.parse_args(argv)

    text = Path(args.input).read_text(encoding="utf-8")
    result = extract(text)

    Path(args.output).write_text(result + "\n", encoding="utf-8") # result.rstrip()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
