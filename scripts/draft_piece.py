#!/usr/bin/env python3
"""Turns a PDF into a first draft of a Piece's txt. PDFs lose spaces, paragraphs and links, so a draft needs fixing by hand."""

import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

import pymupdf

HEADER = """title: {title}
language: 
date: 
introduction: 
details: 
vietnamese: 
---

"""
SUPERSCRIPT = 1
SENTENCE_END = re.compile(r"[.!?:…][\"'”’)\]\d]*$")


def read_line(line):
    """Returns the line's text with raised numbers written as [n]."""
    out = []
    largest = max(span["size"] for span in line["spans"])
    for span in line["spans"]:
        text = span["text"]
        raised = span["flags"] & SUPERSCRIPT or span["size"] < largest * 0.8
        if raised and text.strip().isdigit():
            text = f"[{text.strip()}]" + (" " if text.endswith(" ") else "")
        out.append(text)
    return re.sub(r"\s+", " ", "".join(out).replace("\u200b", "")).strip()


def join(first, second):
    # A link cut at the end of a line continues without a space.
    cut_link = re.search(r"https?://\S*$", first) and (first[-1] in "/-" or re.match(r"\S*[/.]\S*(html|/)", second))
    return first + ("" if cut_link else " ") + second


def draft(pdf_path, slug, root):
    target = root / "writing" / f"{slug}.txt"
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        raise SystemExit("Use only small letters, numbers and single dashes in the name, for example ca-men")
    if target.exists():
        raise SystemExit(f"writing/{slug}.txt already exists. It was left as it is.")

    document = pymupdf.open(pdf_path)
    pages = [page.get_text("dict", sort=True) for page in document]
    sizes = Counter()
    for page in pages:
        for block in page["blocks"]:
            for line in block.get("lines", ()):
                for span in line["spans"]:
                    sizes[round(span["size"])] += len(span["text"].strip())
    if not sum(sizes.values()):
        raise SystemExit("This PDF has no text in it (it may be a scan), so there is nothing to convert.")
    body_size = sizes.most_common(1)[0][0]

    paragraphs, notes, photos = [], {}, 0
    images = root / "public/images" / slug
    for page in pages:
        note, bottom, new_page = None, None, True
        for block in page["blocks"]:
            if block["type"] == 1:
                photos += 1
                images.mkdir(parents=True, exist_ok=True)
                name = f"photo-{photos}.{block['ext']}"
                if not (images / name).exists():
                    (images / name).write_bytes(block["image"])
                paragraphs.append(f"[photo: {name} | ]")
                bottom = None
                continue
            for line in block["lines"]:
                text = read_line(line)
                top, height = line["bbox"][1], line["bbox"][3] - line["bbox"][1]
                if not text or (text.isdigit() and top > page["height"] * 0.88):
                    continue
                size = max(span["size"] for span in line["spans"] if span["text"].strip())
                starts_note = re.match(r"\[(\d{1,3})\]\s*(.*)", text)
                if size < body_size * 0.9 and (starts_note or note):
                    if starts_note:
                        note = int(starts_note[1])
                        notes[note] = starts_note[2]
                    else:
                        notes[note] = join(notes[note], text)
                    continue
                note = None
                same = paragraphs and not paragraphs[-1].startswith("[photo:")
                if new_page:
                    same = same and not SENTENCE_END.search(paragraphs[-1])
                else:
                    same = same and bottom is not None and top - bottom < height * 0.5
                if same:
                    paragraphs[-1] = join(paragraphs[-1], text)
                else:
                    paragraphs.append(text)
                bottom, new_page = line["bbox"][3], False

    text = HEADER.format(title=(document.metadata or {}).get("title") or "") + "\n\n".join(paragraphs) + "\n"
    if notes:
        text += "\n## Notes\n\n" + "\n".join(f"[{number}] {notes[number]}" for number in sorted(notes)) + "\n"
    target.write_text(unicodedata.normalize("NFC", text), encoding="utf-8")
    return target, photos


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python3 scripts/draft_piece.py path/to/file.pdf name-of-piece")
    root = Path(__file__).resolve().parent.parent
    target, photos = draft(sys.argv[1], sys.argv[2], root)
    print(f"Draft written to {target.relative_to(root)}, with {photos} photo(s).")
    print("Fix the text by hand, fill in the top lines and photo descriptions, then run: python3 scripts/build_writing.py")
