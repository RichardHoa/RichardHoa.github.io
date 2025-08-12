"""Run with: python3 -m unittest discover tests"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf
from PIL import Image

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import build_writing  # noqa: E402
import draft_piece  # noqa: E402

TOP = "title: {title}\nlanguage: {language}\ndate: {date}\nintroduction: {introduction}\n{extra}---\n"


class WritingCase(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "writing").mkdir()
        for name in ("writing.html", "writing/_template.html"):
            (self.root / name).write_text((REPO / name).read_text("utf-8"), "utf-8")

    def piece(self, body, slug="test", title="A title", language="English", date="2024-01-01", introduction="Hi", extra=""):
        top = TOP.format(title=title, language=language, date=date, introduction=introduction, extra=extra)
        (self.root / f"writing/{slug}.txt").write_text(top + body, "utf-8")

    def photo(self, name, size=(300, 200), slug="test", **options):
        folder = self.root / "public/images" / slug
        folder.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", size, "red").save(folder / name, **options)

    def build(self):
        return "\n".join(build_writing.build(self.root))

    def page(self, slug="test"):
        self.build()
        return (self.root / f"writing/{slug}.html").read_text("utf-8")

    def assert_mistake(self, message):
        before = {p: p.read_bytes() for p in self.root.rglob("*.html")}
        with self.assertRaisesRegex(build_writing.SourceError, message):
            self.build()
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*.html")})


class Text(WritingCase):
    def test_blank_line_starts_a_paragraph_and_a_single_break_is_kept(self):
        self.piece("One\ntwo\n\nThree")
        page = self.page()
        self.assertIn("<p>One<br />two</p>", page)
        self.assertIn("<p>Three</p>", page)

    def test_emphasis_and_special_characters(self):
        self.piece("**Bold** and *slanted* & 2 < 3")
        self.assertIn("<p><strong>Bold</strong> and <em>slanted</em> &amp; 2 &lt; 3</p>", self.page())

    def test_link_excludes_the_sentence_punctuation(self):
        self.piece("See (https://example.com/a_(b)?x=1&y=2).")
        self.assertIn('(<a href="https://example.com/a_(b)?x=1&amp;y=2" ', self.page())
        self.assertIn("y=2</a>).</p>", self.page())

    def test_lists_quotes_and_rules(self):
        self.piece("- a\n- b\n\n1. c\n2. d\n\n> said\n\n---\n\n## Part")
        page = "".join(line.strip() for line in self.page().splitlines())
        self.assertIn(
            "<ul><li>a</li><li>b</li></ul><ol><li>c</li><li>d</li></ol>"
            "<blockquote><p>said</p></blockquote><hr /><h2>Part</h2>",
            page,
        )

    def test_notes_link_both_ways(self):
        self.piece("Fact[1]. Again[1].\n\n## Notes\n\n[1] Source")
        page = self.page()
        self.assertIn('<a id="ref-1" href="#note-1" aria-label="Note 1">1</a>', page)
        self.assertIn('id="ref-1-2"', page)
        self.assertIn('<li id="note-1">Source <a class="note-back" href="#ref-1"', page)

    def test_missing_note_stops_the_build(self):
        self.piece("Fact[2].\n\n## Notes\n\n[1] Source")
        self.assert_mistake(r"test.txt line 6: the text points to note \[2\]")

    def test_misspelt_top_line_stops_the_build(self):
        self.piece("x", extra="langage: English\n")
        self.assert_mistake("test.txt line 5")

    def test_printed_copy_carries_the_address(self):
        self.piece("x")
        self.assertIn("https://richardhoa.github.io/writing/test.html</a>", self.page())


class Languages(WritingCase):
    def test_listed_phrases_are_tagged_in_any_case_and_only_as_whole_words(self):
        self.piece("Cà mèn, not cà mènh.", extra="vietnamese: mèn; cà mèn\n")
        self.assertIn('<p><span lang="vi">Cà mèn</span>, not cà mènh.</p>', self.page())

    def test_unlisted_vietnamese_is_reported_but_french_is_not(self):
        self.piece("The cặp lồng and a café by Émile.")
        report = self.build()
        self.assertIn("cặp, lồng", report)
        self.assertNotIn("café", report)

    def test_accents_stored_as_separate_characters_still_match(self):
        self.piece("ca\u0300 me\u0300n", extra="vietnamese: cà mèn\n")
        self.assertIn('<span lang="vi">cà mèn</span>', self.page())

    def test_vietnamese_piece(self):
        self.piece(
            "Đây là object history[1].\n\n## Chú thích\n\n[1] Nguồn",
            title="Cái cà mèn", language="Vietnamese", introduction="A story from home", extra="english: object history\n",
        )
        page = self.page()
        self.assertIn('class="piece" lang="vi"', page)
        self.assertIn('<span lang="en">object history</span>', page)
        self.assertIn("In hoặc lưu PDF", page)
        self.assertIn("Quay lại</a>", page)
        listing = (self.root / "writing.html").read_text("utf-8")
        self.assertIn('<span lang="vi">Cái cà mèn</span></a>', listing)
        self.assertIn("<p>A story from home</p>", listing)

    def test_vietnamese_introduction(self):
        self.piece("x", language="Vietnamese", introduction="Một câu chuyện ở nhà")
        self.build()
        self.assertIn('<p><span lang="vi">Một câu chuyện ở nhà</span></p>', (self.root / "writing.html").read_text("utf-8"))


class Photos(WritingCase):
    def test_neighbouring_photos_form_a_group_and_lone_ones_do_not(self):
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            self.photo(name)
        self.piece("[photo: a.jpg | A]\n\nText\n\n[photo: b.jpg | B]\n[photo: c.jpg | C | *Seen* in 2024]")
        page = self.page()
        self.assertEqual(page.count('class="photo-group"'), 1)
        self.assertLess(page.index("a.webp"), page.index("photo-group"))
        self.assertIn("<figcaption><em>Seen</em> in 2024</figcaption>", page)

    def test_large_photo_is_shrunk_turned_upright_and_stripped_of_location(self):
        exif = Image.Exif()
        exif[0x0112] = 6
        exif.get_ifd(0x8825)[1] = "N"
        self.photo("big.jpg", (4000, 3000), exif=exif)
        self.piece("[photo: big.jpg | Big]")
        self.assertIn('width="1200" height="1600"', self.page())
        with Image.open(self.root / "public/images/test/web/big.webp") as copy:
            self.assertFalse(copy.getexif())

    def test_published_copy_is_enough_without_the_original(self):
        self.photo("a.jpg")
        self.piece("[photo: a.jpg | A]")
        self.build()
        (self.root / "public/images/test/a.jpg").unlink()
        self.assertIn("web/a.webp", self.page())

    def test_replacing_a_photo_with_an_older_file_updates_the_copy(self):
        self.photo("a.jpg")
        self.piece("[photo: a.jpg | A]")
        self.build()
        self.photo("a.jpg", (100, 50))
        os.utime(self.root / "public/images/test/a.jpg", (1, 1))
        self.assertIn('width="100" height="50"', self.page())

    def test_mistakes_stop_the_build(self):
        self.photo("a.jpg")
        self.photo("a.png")
        for body, message in {
            "[photo: a.jpg]": "describe the photo",
            "[photo: gone.jpg | Gone]": "can't find the photo",
            "[photo: a.jpg | A]\n[photo: a.png | A]": "need different names",
        }.items():
            with self.subTest(body):
                self.piece(body)
                self.assert_mistake(message)


class Pdf(WritingCase):
    def pdf(self, pages, name="book.pdf"):
        folder = self.root / "public/pdf"
        folder.mkdir(parents=True, exist_ok=True)
        document = pymupdf.open()
        for number in range(pages):
            document.new_page().insert_text((72, 100), f"Page {number + 1}")
        document.save(folder / name)

    def test_every_page_is_shown_and_the_pdf_is_linked(self):
        self.pdf(2)
        self.piece("\n", extra="pdf: book.pdf\n")
        page = self.page()
        self.assertIn('<a href="../public/pdf/book.pdf">Open the PDF</a>', page)
        self.assertIn('src="../public/images/test/web/page-1.webp"', page)
        self.assertIn('alt="Page 2 of 2"', page)

    def test_pages_that_are_gone_from_the_pdf_are_removed(self):
        self.piece("", extra="pdf: book.pdf\n")
        self.pdf(3)
        self.build()
        self.pdf(1)
        self.assertNotIn("page-2.webp", self.page())
        self.assertEqual(["page-1.webp"], [p.name for p in (self.root / "public/images/test/web").iterdir()])

    def test_mistakes_stop_the_build(self):
        self.piece("", extra="pdf: missing.pdf\n")
        self.assert_mistake("can't find the PDF")
        self.pdf(1)
        self.piece("Text", extra="pdf: book.pdf\n")
        self.assert_mistake("remove the text under ---")
        (self.root / "public/pdf/book.pdf").write_text("not a pdf")
        self.piece("", extra="pdf: book.pdf\n")
        self.assert_mistake("not a PDF")


class WritingPage(WritingCase):
    def test_newest_piece_comes_first_and_rebuilding_changes_nothing(self):
        self.piece("x", slug="old", date="2023-05-01")
        self.piece("x", slug="new", date="2025-05-01")
        self.build()
        first = (self.root / "writing.html").read_text("utf-8")
        self.assertLess(first.index('id="new"'), first.index('id="old"'))
        self.assertIn("<h1>Writings</h1>", first)
        self.build()
        self.assertEqual(first, (self.root / "writing.html").read_text("utf-8"))


class Draft(WritingCase):
    def make_pdf(self):
        document = pymupdf.open()
        page = document.new_page()
        page.insert_text((72, 100), "First line of a paragraph", fontsize=12)
        page.insert_text((72, 114), "and its second line.", fontsize=12)
        page.insert_text((72, 160), "Another paragraph.", fontsize=12)
        page.insert_text((72, 700), "1", fontsize=6)
        page.insert_text((76, 703), "A footnote.", fontsize=10)
        picture = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50), False)
        page.insert_image(pymupdf.Rect(72, 300, 172, 400), pixmap=picture)
        path = self.root / "essay.pdf"
        document.save(path)
        return path

    def test_draft_has_paragraphs_and_photos_and_cannot_be_published_unfinished(self):
        draft_piece.draft(self.make_pdf(), "essay", self.root)
        text = (self.root / "writing/essay.txt").read_text("utf-8")
        self.assertIn("First line of a paragraph and its second line.\n\nAnother paragraph.", text)
        self.assertIn("[photo: photo-1.", text)
        self.assertIn("## Notes\n\n[1] A footnote.", text)
        self.assert_mistake("essay.txt: fill in")

    def test_existing_txt_is_never_overwritten(self):
        self.piece("Mine", slug="essay")
        before = (self.root / "writing/essay.txt").read_bytes()
        with self.assertRaisesRegex(SystemExit, "already exists"):
            draft_piece.draft(self.make_pdf(), "essay", self.root)
        self.assertEqual(before, (self.root / "writing/essay.txt").read_bytes())


if __name__ == "__main__":
    unittest.main()
