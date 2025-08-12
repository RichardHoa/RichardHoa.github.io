#!/usr/bin/env python3
"""Builds the page of every Piece, and the list on the Writing page, from the txt files in writing/."""

import html
import os
import re
import shutil
import string
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import quote

import pymupdf
from PIL import Image, ImageOps, UnidentifiedImageError

SITE_URL = "https://richardhoa.github.io"
PHOTO_MAX_EDGE = 1600
PHOTO_KEEP_BYTES = 500_000

LANGUAGES = {"english": "en", "vietnamese": "vi"}
LABELS = {
    "en": {
        "print": "Print or save as PDF",
        "open_pdf": "Open the PDF",
        "page": "Page {} of {}",
        "back": "Back",
        "note": "Note {}",
        "back_to": "Back to note {} in the text",
    },
    "vi": {
        "print": "In hoặc lưu PDF",
        "open_pdf": "Mở PDF",
        "page": "Trang {} trên {}",
        "back": "Quay lại",
        "note": "Chú thích {}",
        "back_to": "Quay lại chú thích {} trong bài",
    },
}
BIBLIOGRAPHY_HEADINGS = {"bibliography", "references", "works cited", "sources", "tài liệu tham khảo", "thư mục"}

REQUIRED_FIELDS = ("title", "language", "date", "introduction")
OPTIONAL_FIELDS = ("vietnamese", "english", "details", "search description", "pdf")

LIST_START = "<!-- pieces:start (written by scripts/build_writing.py) -->"
LIST_END = "<!-- pieces:end -->"


class SourceError(Exception):
    """A mistake in a txt file, worded for the person editing it."""


@dataclass
class Photo:
    file: str
    description: str
    caption: str


@dataclass
class Piece:
    slug: str
    fields: dict
    body: list  # (line number, text)
    lang: str
    published: date
    warnings: list = field(default_factory=list)

    @property
    def url(self):
        return f"{SITE_URL}/writing/{self.slug}.html"


# --- Reading the txt ---------------------------------------------------------


def read_piece(path):
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", path.stem):
        raise SourceError(f"{path.name}: use only small letters, numbers and single dashes in the file name")
    # Text copied out of a PDF often stores accents as separate characters, which then match nothing.
    text = unicodedata.normalize("NFC", path.read_text(encoding="utf-8-sig"))
    lines = text.splitlines()

    fields, current = {}, None
    for number, line in enumerate(lines, 1):
        if line.strip() == "---":
            break
        if not line.strip():
            continue
        if line[0].isspace() and current:
            fields[current] = f"{fields[current]} {line.strip()}".strip()
            continue
        name, colon, value = line.partition(":")
        current = name.strip().lower()
        if not colon or current not in REQUIRED_FIELDS + OPTIONAL_FIELDS:
            raise SourceError(
                f"{path.name} line {number}: \"{line.strip()[:40]}\" is not one of the lines allowed at the top: "
                + ", ".join(REQUIRED_FIELDS + OPTIONAL_FIELDS)
            )
        if current in fields:
            raise SourceError(f"{path.name} line {number}: \"{current}:\" appears twice")
        fields[current] = value.strip()
    else:
        raise SourceError(f"{path.name}: put a line with only --- between the top lines and the text")

    for name in REQUIRED_FIELDS:
        if not fields.get(name):
            raise SourceError(f"{path.name}: fill in the \"{name}:\" line at the top")
    language = fields["language"].lower()
    if language not in LANGUAGES:
        raise SourceError(f"{path.name}: \"language:\" must be English or Vietnamese")
    try:
        published = date.fromisoformat(fields["date"])
    except ValueError:
        raise SourceError(f"{path.name}: write \"date:\" as year-month-day, for example 2024-10-30") from None
    return Piece(path.stem, fields, list(enumerate(lines[number:], number + 1)), LANGUAGES[language], published)


# --- Inline text -------------------------------------------------------------

INLINE = re.compile(
    r"(?P<url>https?://[^\s<>]+)"
    r"|\[(?P<note>\d{1,3})\]"
    r"|\*\*(?P<bold>\S(?:.*?\S)?)\*\*"
    r"|\*(?P<italic>[^\s*](?:[^*]*[^\s*])?)\*"
)
VIETNAMESE_SYLLABLE = re.compile(
    r"(ngh|ng|nh|kh|ch|ph|th|tr|gh|gi|qu|[bcdghklmnprstvx])?[aeiouy]{1,3}(ch|ng|nh|[cmnpt])?"
)
WORD = re.compile(r"[^\W\d_]+")


def is_accented_vietnamese(word):
    word = word.lower()
    plain = re.sub(
        "[\u0300\u0301\u0302\u0303\u0306\u0309\u031b\u0323]", "", unicodedata.normalize("NFD", word)
    ).replace("đ", "d")
    return plain != word and bool(VIETNAMESE_SYLLABLE.fullmatch(plain))


def split_url(url):
    """Separates a link from the punctuation of the sentence around it."""
    end = len(url)
    while end and (url[end - 1] in ".,;:!?\"'”’»*" or (url[end - 1] == ")" and url[:end].count("(") < url[:end].count(")"))):
        end -= 1
    return url[:end], url[end:]


class Renderer:
    def __init__(self, piece, note_numbers=()):
        self.piece = piece
        self.note_numbers = set(note_numbers)
        self.references = {}
        self.unlisted = []
        self.phrases = {
            lang: self._phrase_pattern(piece.fields.get(name, "")) for name, lang in LANGUAGES.items()
        }

    @staticmethod
    def _phrase_pattern(value):
        phrases = sorted((p.strip() for p in value.split(";") if p.strip()), key=len, reverse=True)
        if not phrases:
            return None
        return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, phrases)) + r")(?!\w)", re.IGNORECASE)

    def words(self, text, lang):
        other = "vi" if lang == "en" else "en"
        pattern = self.phrases[other]
        out, position = [], 0
        for match in pattern.finditer(text) if pattern else ():
            out.append(self._plain(text[position:match.start()], lang))
            out.append(f'<span lang="{other}">{html.escape(match[0], quote=False)}</span>')
            position = match.end()
        out.append(self._plain(text[position:], lang))
        return "".join(out)

    def _plain(self, text, lang):
        if lang == "en":
            self.unlisted += [w for w in WORD.findall(text) if is_accented_vietnamese(w)]
        return html.escape(text, quote=False)

    def inline(self, text, line):
        lang = self.piece.lang
        out, position = [], 0
        for match in INLINE.finditer(text):
            out.append(self.words(text[position:match.start()], lang))
            position = match.end()
            if match["url"]:
                url, after = split_url(match["url"])
                position -= len(after)
                safe = html.escape(url)
                out.append(f'<a href="{safe}" target="_blank" rel="noopener noreferrer">{safe}</a>')
            elif match["note"]:
                out.append(self._reference(int(match["note"]), line))
            elif match["bold"]:
                out.append(f"<strong>{self.inline(match['bold'], line)}</strong>")
            else:
                out.append(f"<em>{self.inline(match['italic'], line)}</em>")
        out.append(self.words(text[position:], lang))
        return "".join(out)

    def _reference(self, number, line):
        if number not in self.note_numbers:
            raise SourceError(
                f"{self.piece.slug}.txt line {line}: the text points to note [{number}], but there is no line "
                f"starting with [{number}] in the notes"
            )
        count = self.references[number] = self.references.get(number, 0) + 1
        anchor = f"ref-{number}" if count == 1 else f"ref-{number}-{count}"
        label = LABELS[self.piece.lang]["note"].format(number)
        return f'<sup><a id="{anchor}" href="#note-{number}" aria-label="{label}">{number}</a></sup>'


# --- Blocks ------------------------------------------------------------------

PHOTO_LINE = re.compile(r"\[photo:(.*)\]\s*", re.IGNORECASE)
LINE_KINDS = [
    ("photo", re.compile(r"\[photo:", re.IGNORECASE)),
    ("heading", re.compile(r"#{2,3}\s+(?=\S)")),
    ("rule", re.compile(r"---\s*$")),
    ("note", re.compile(r"\[(\d{1,3})\]\s+")),
    ("bullet", re.compile(r"-\s+(?=\S)")),
    ("numbered", re.compile(r"(\d{1,2})\.\s+(?=\S)")),
    ("quote", re.compile(r">\s?")),
]
CONTINUES = {"note", "bullet", "numbered"}


def line_kind(text):
    for kind, pattern in LINE_KINDS:
        match = pattern.match(text)
        if match:
            return kind, match
    return "text", None


def split_blocks(piece):
    """Groups lines into (kind, [(line number, text, match)]) blocks."""
    blocks, after_blank = [], True
    for number, raw in piece.body:
        text = raw.strip()
        if not text:
            after_blank = True
            continue
        kind, match = line_kind(text)
        previous = blocks[-1] if blocks else None
        if kind == "text" and not after_blank and previous and previous[0] in CONTINUES:
            line, item, item_match = previous[1][-1]
            previous[1][-1] = (line, f"{item} {text}", item_match)
        else:
            joins = previous and previous[0] == kind and (not after_blank or kind in CONTINUES)
            if not joins or kind in ("heading", "rule"):
                previous = (kind, [])
                blocks.append(previous)
            previous[1].append((number, text, match))
        after_blank = False
    return blocks


def parse_photo(piece, number, text):
    where = f"{piece.slug}.txt line {number}"
    match = PHOTO_LINE.fullmatch(text)
    if not match:
        raise SourceError(f"{where}: a photo line must end with ]")
    parts = [part.strip() for part in match[1].split("|")]
    if len(parts) > 3:
        raise SourceError(f"{where}: a photo has at most three parts: file | description | caption")
    file, description, caption = parts + [""] * (3 - len(parts))
    if not file or Path(file).name != file:
        raise SourceError(f"{where}: give only the photo's file name, and put the file in public/images/{piece.slug}/")
    if not description:
        raise SourceError(f"{where}: describe the photo for blind readers: [photo: {file} | what it shows]")
    return Photo(file, description, caption)


def render_body(piece, photos):
    blocks = split_blocks(piece)
    notes = [int(match[1]) for kind, lines in blocks if kind == "note" for _, _, match in lines]
    if notes != list(range(1, len(notes) + 1)):
        raise SourceError(f"{piece.slug}.txt: number the notes 1, 2, 3... in order; found {', '.join(map(str, notes))}")
    renderer = Renderer(piece, notes)
    labels = LABELS[piece.lang]
    out, heading = [], ""

    for kind, lines in blocks:
        first_line, first_text, first_match = lines[0]
        content = [(n, text[match.end():] if match else text) for n, text, match in lines]
        if kind == "photo":
            figures = []
            for number, text, _ in lines:
                photo = parse_photo(piece, number, text)
                src, width, height = photos.publish(piece, photo.file, number)
                caption = f"<figcaption>{renderer.inline(photo.caption, number)}</figcaption>" if photo.caption else ""
                # Not lazy-loaded: photos the reader hasn't scrolled to yet would be missing from the printed copy.
                figures.append(
                    f'<figure class="piece-photo"><img src="{html.escape(src)}" width="{width}" height="{height}" '
                    f'alt="{html.escape(photo.description)}" />{caption}</figure>'
                )
            if len(figures) == 1:
                out += figures
            else:
                out += ['<div class="photo-group">', *(f"    {figure}" for figure in figures), "</div>"]
        elif kind == "heading":
            level = len(first_match[0].strip())
            heading = content[0][1].strip().lower()
            out.append(f"<h{level}>{renderer.inline(content[0][1], first_line)}</h{level}>")
        elif kind == "rule":
            out.append("<hr />")
        elif kind == "note":
            out.append('<ol class="citations">')
            for (number, text), (_, _, match) in zip(content, lines):
                note = int(match[1])
                item = renderer.inline(text, number)
                if note in renderer.references:
                    item += (
                        f' <a class="note-back" href="#ref-{note}" aria-label="{labels["back_to"].format(note)}">'
                        f"{labels['back']}</a>"
                    )
                else:
                    piece.warnings.append(f"nothing in the text points to note [{note}]")
                out.append(f'    <li id="note-{note}">{item}</li>')
            out.append("</ol>")
        elif kind in ("bullet", "numbered"):
            tag = "ul" if kind == "bullet" else "ol"
            attributes = ' class="citations"' if heading in BIBLIOGRAPHY_HEADINGS else ""
            if kind == "numbered" and int(first_match[1]) != 1:
                attributes += f' start="{int(first_match[1])}"'
            out.append(f"<{tag}{attributes}>")
            out += [f"    <li>{renderer.inline(text, number)}</li>" for number, text in content]
            out.append(f"</{tag}>")
        else:
            text = "<br />".join(renderer.inline(text, number) for number, text in content)
            out.append(f"<blockquote><p>{text}</p></blockquote>" if kind == "quote" else f"<p>{text}</p>")
    return out, renderer


def render_pdf(piece, photos):
    """Shows a PDF as pictures of its pages, because phone browsers show an embedded PDF badly or not at all."""
    where = f"{piece.slug}.txt"
    if any(text.strip() for _, text in piece.body):
        raise SourceError(f"{where}: a Piece with a \"pdf:\" line shows the PDF only; remove the text under ---")
    file = piece.fields["pdf"]
    if Path(file).name != file:
        raise SourceError(f"{where}: give only the PDF's file name, and put the file in public/pdf/")
    labels = LABELS[piece.lang]
    pages = photos.publish_pdf(piece, file)
    out = [f'<p class="piece-pdf"><a href="../public/pdf/{html.escape(quote(file))}">{labels["open_pdf"]}</a></p>']
    for number, (src, width, height) in enumerate(pages, 1):
        out.append(
            f'<figure class="piece-photo pdf-page"><img src="{html.escape(src)}" width="{width}" height="{height}" '
            f'alt="{labels["page"].format(number, len(pages))}" /></figure>'
        )
    return out, Renderer(piece)


# --- Photos ------------------------------------------------------------------


class PhotoShelf:
    """Turns originals in public/images/<piece>/ into the small copies in its web/ folder, which are what is published."""

    def __init__(self, root):
        self.root = root
        self.used = {}

    def publish(self, piece, file, line):
        folder = self.root / "public/images" / piece.slug
        original, copy = folder / file, folder / "web" / f"{Path(file).stem}.webp"
        where = f"{piece.slug}.txt line {line}"
        if self.used.setdefault(copy, file) != file:
            raise SourceError(f"{where}: {file} and {self.used[copy]} need different names, not just different endings")
        # Originals are kept out of git, so a fresh clone has only the web copy.
        if original.exists():
            # The copy carries its original's date, because a replacement photo can be older than the copy it replaces.
            taken = int(original.stat().st_mtime)
            if not copy.exists() or int(copy.stat().st_mtime) != taken:
                self._shrink(original, copy, where)
                os.utime(copy, (taken, taken))
        elif not copy.exists():
            raise SourceError(f"{where}: can't find the photo public/images/{piece.slug}/{file}")
        with Image.open(copy) as image:
            width, height = image.size
        return f"../public/images/{piece.slug}/web/{copy.name}", width, height

    def publish_pdf(self, piece, file):
        """Returns (address, width, height) for the picture of each page."""
        source, folder = self.root / "public/pdf" / file, self.root / "public/images" / piece.slug / "web"
        if not source.is_file():
            raise SourceError(f"{piece.slug}.txt: can't find the PDF public/pdf/{file}")
        try:
            document = pymupdf.open(source, filetype="pdf")
        except pymupdf.FileDataError:
            raise SourceError(f"{piece.slug}.txt: {file} is not a PDF this script can read") from None
        with document:
            if document.needs_pass:
                raise SourceError(f"{piece.slug}.txt: {file} has a password; export it without one")
            changed = int(source.stat().st_mtime)
            copies = [folder / f"page-{number}.webp" for number in range(1, len(document) + 1)]
            folder.mkdir(parents=True, exist_ok=True)
            for old in set(folder.glob("page-*.webp")) - set(copies):
                old.unlink()
            shown = []
            for page, copy in zip(document, copies):
                if not copy.exists() or int(copy.stat().st_mtime) != changed:
                    scale = PHOTO_MAX_EDGE / max(page.rect.width, page.rect.height)
                    picture = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                    Image.frombytes("RGB", (picture.width, picture.height), picture.samples).save(
                        copy, "WEBP", quality=82, method=6
                    )
                    os.utime(copy, (changed, changed))
                with Image.open(copy) as image:
                    shown.append((f"../public/images/{piece.slug}/web/{copy.name}", *image.size))
        return shown

    @staticmethod
    def _shrink(original, copy, where):
        copy.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as scratch:
            readable = original
            if original.suffix.lower() in (".heic", ".heif"):
                # Pillow can't open iPhone photos; sips ships with macOS.
                readable = Path(scratch) / "photo.jpg"
                if not shutil.which("sips") or subprocess.run(
                    ["sips", "-s", "format", "jpeg", str(original), "--out", str(readable)], capture_output=True
                ).returncode:
                    raise SourceError(f"{where}: can't convert {original.name}; export it as JPG first")
            try:
                with Image.open(readable) as image:
                    already_small = max(image.size) <= PHOTO_MAX_EDGE and original.stat().st_size <= PHOTO_KEEP_BYTES
                    # Phone photos can carry the GPS position in their metadata, so those are always re-saved without it.
                    private = image.getexif() or "xmp" in image.info
                    if image.format == "WEBP" and already_small and not private:
                        shutil.copyfile(original, copy)
                        return
                    image = ImageOps.exif_transpose(image)
                    profile = image.info.get("icc_profile")
                    image = image.convert("RGBA" if image.has_transparency_data else "RGB")
                    image.thumbnail((PHOTO_MAX_EDGE, PHOTO_MAX_EDGE))
                    image.save(copy, "WEBP", quality=82, method=6, exif=b"", xmp=b"", icc_profile=profile)
            except UnidentifiedImageError:
                raise SourceError(f"{where}: {original.name} is not a photo this script can read") from None


# --- Pages -------------------------------------------------------------------


def introduction_lang(piece):
    """An Introduction may be in either language, whatever the language of its Piece."""
    words = WORD.findall(piece.fields["introduction"])
    accented = sum(map(is_accented_vietnamese, words))
    return "vi" if piece.lang == "vi" and accented * 3 >= len(words) else "en"


def tagged(renderer, text, lang):
    inner = renderer.words(text, lang)
    return f'<span lang="vi">{inner}</span>' if lang == "vi" else inner


def indent(lines, spaces):
    return "\n".join(" " * spaces + line for line in lines)


def render_piece(piece, template, photos):
    body, renderer = (render_pdf if piece.fields.get("pdf") else render_body)(piece, photos)
    fields = piece.fields
    head = [f"<h1>{renderer.words(fields['title'], piece.lang)}</h1>"]
    if fields.get("details"):
        head.append(f'<p class="piece-meta">{renderer.words(fields["details"], piece.lang)}</p>')
    head.append(f'<p class="piece-address"><a href="{piece.url}">{piece.url}</a></p>')
    foot = [
        '<p class="piece-print"><button type="button" data-action="print" hidden>'
        f"{LABELS[piece.lang]['print']}</button></p>"
    ]
    page = template.substitute(
        title=html.escape(fields["title"]),
        description=html.escape(fields.get("search description") or fields["introduction"]),
        lang=piece.lang,
        content=indent(head + body + foot, 8),
    )
    intro_lang = introduction_lang(piece)
    entry = [
        f'<li id="{piece.slug}">',
        f'    <a href="writing/{piece.slug}.html">{tagged(renderer, fields["title"], piece.lang)}</a>',
        f"    <p>{tagged(renderer, fields['introduction'], intro_lang)}</p>",
        "</li>",
    ]
    if renderer.unlisted:
        words = ", ".join(dict.fromkeys(renderer.unlisted))
        piece.warnings.append(f"these look Vietnamese but are not in the \"vietnamese:\" list: {words}")
    return page, entry


def update_writing_page(page, entries):
    before, start, rest = page.partition(LIST_START)
    _, end, after = rest.partition(LIST_END)
    if not start or not end:
        raise SourceError(f"writing.html: the lines {LIST_START} and {LIST_END} are missing, so there is nowhere to put the list")
    lines = indent(entries, 12)
    return f"{before}{start}\n{lines}\n{' ' * 12}{end}{after}"


def build(root):
    """Builds everything, or changes no page at all if any txt has a mistake. Returns the lines to show."""
    folder = root / "writing"
    template = string.Template((folder / "_template.html").read_text(encoding="utf-8"))
    pieces = [read_piece(path) for path in sorted(folder.glob("*.txt"))]
    pieces.sort(key=lambda piece: piece.published, reverse=True)

    photos = PhotoShelf(root)
    pages, entries, report = {}, [], []
    for piece in pieces:
        pages[folder / f"{piece.slug}.html"], entry = render_piece(piece, template, photos)
        entries += entry
        report.append(f"writing/{piece.slug}.html")
        report += [f"  warning: {warning}" for warning in piece.warnings]
    writing_page = root / "writing.html"
    pages[writing_page] = update_writing_page(writing_page.read_text(encoding="utf-8"), entries)
    report.append("writing.html")

    for path in sorted(folder.glob("*.html")):
        if path not in pages and not path.name.startswith("_"):
            report.append(f"  warning: writing/{path.name} has no txt; delete it if you removed that Piece")
    for path, page in pages.items():
        path.write_text(page, encoding="utf-8")
    return report


if __name__ == "__main__":
    try:
        print("\n".join(build(Path(__file__).resolve().parent.parent)))
    except SourceError as error:
        sys.exit(f"Nothing was changed. {error}")
