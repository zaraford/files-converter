import errno
import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from src.files_converter.converter import FileConverter


class ConversionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.converter = FileConverter()

    def test_names_and_destinations(self):
        for name, fmt, category, target, result in (
            ("photo.v2.PNG", "png", "photos", "jpg", "photo.v2.jpg"),
            ("backup.01.TAR.GZ", "tar.gz", "archives", "tar.xz", "backup.01.tar.xz"),
            ("notes.final.TXT", "txt", "documents", "docx", "notes.final.docx"),
        ):
            with self.subTest(name=name):
                source = self.root / "nested" / name
                self.assertEqual(self.converter.get_current_format(source), fmt)
                self.assertEqual(self.converter.get_file_type(source), category)
                self.assertNotIn(fmt, self.converter.get_target_formats_for_file(source))
                self.assertEqual(self.converter.output_path(source, target), source.parent / result)
                self.assertEqual(
                    self.converter.output_path(source, target, self.root), self.root / result
                )
        self.assertIsNone(self.converter.get_file_type("not-a-tar.gz"))
        self.assertIsNone(self.converter.get_file_type("no-extension"))

    def test_conflict_preserves_existing_files_and_compound_suffix(self):
        source = self.root / "a.b.ZIP"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("docs/notes.txt", b"hello")
        output = self.root / "a.b.tar.gz"
        output.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            self.converter.convert_file(source, output, "tar.gz")
        with patch("os.link", side_effect=OSError(errno.EOPNOTSUPP, "no links")):
            saved = self.converter.convert_file(source, output, "tar.gz", rename_on_conflict=True)
        self.assertEqual(output.read_bytes(), b"existing")
        self.assertEqual(Path(saved).name, "a.b (1).tar.gz")
        with tarfile.open(saved) as archive:
            self.assertEqual(archive.extractfile("docs/notes.txt").read(), b"hello")

    def test_archive_rejects_unsafe_member_and_leaves_user_folder_alone(self):
        folder = self.root / "temp_extract"
        folder.mkdir()
        sentinel = folder / "keep.txt"
        sentinel.write_text("keep")
        source = self.root / "archive.tar"
        with tarfile.open(source, "w") as archive:
            member = tarfile.TarInfo("../../outside")
            member.size = 1
            archive.addfile(member, io.BytesIO(b"x"))
        with self.assertRaises(ValueError):
            self.converter.convert_file(source, self.root / "result.zip", "zip")
        self.assertEqual(sentinel.read_text(), "keep")
        self.assertEqual(set(self.root.iterdir()), {source, folder})

    def test_no_result_or_partial_result_is_not_published(self):
        def fail(source, output, fmt):
            Path(output).write_bytes(b"partial")
            raise OSError("interrupted")

        for effect, error in ((fail, OSError), (None, RuntimeError)):
            with self.subTest(error=error), patch.object(
                self.converter, "_convert_photo", side_effect=effect
            ):
                with self.assertRaises(error):
                    self.converter.convert_file("photo.jpg", self.root / "photo.png", "png")
                self.assertEqual(list(self.root.iterdir()), [])

    def test_alpha_on_grayscale_and_palette_images(self):
        for mode in ("LA", "P"):
            with self.subTest(mode=mode):
                source = self.root / f"{mode}.PNG"
                img = Image.new(mode, (4, 4))
                if mode == "P":
                    img.info["transparency"] = 0
                img.save(source)
                for target in ("jpg", "tiff"):
                    output = self.converter.output_path(source, target)
                    self.converter.convert_file(source, output, target)
                    with Image.open(output) as result:
                        if target == "jpg":
                            self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))
                        else:
                            self.assertEqual(result.getpixel((0, 0))[3], 0)

    def test_document_text_roundtrip(self):
        source = self.root / "intro.TXT"
        source.write_text("Привіт 🌐 {a} \\ text\nSecond line\n", encoding="utf-8")
        for target in ("odt", "rtf", "docx"):
            with self.subTest(target=target):
                document = self.root / f"intro.{target}"
                text = self.root / f"from-{target}.txt"
                self.converter.convert_file(source, document, target)
                self.converter.convert_file(document, text, "txt")
                self.assertEqual(
                    text.read_text(encoding="utf-8"), source.read_text(encoding="utf-8")
                )

    def test_shared_document_and_ebook_formats(self):
        targets = self.converter.get_target_formats_for_file("example.pdf")
        self.assertIn("docx", targets)
        self.assertIn("epub", targets)
        self.assertEqual(len(targets), len(set(targets)))
        with self.assertRaises(ValueError):
            self.converter.convert_file("example.pdf", self.root / "invalid.mp4", "mp4")

    def test_zip_traversal_cannot_replace_valid_entries(self):
        source = self.root / "bad.zip"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("notes.txt", b"keep")
            archive.writestr("../notes.txt", b"unwanted")
        with self.assertRaises(ValueError):
            self.converter.convert_file(source, self.root / "bad.tar", "tar")
        self.assertEqual(list(self.root.iterdir()), [source])
