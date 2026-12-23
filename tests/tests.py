import unittest
import os
import tempfile

from src.files_converter.converter import FileConverter


class TestFileConverter(unittest.TestCase):
    def setUp(self):
        self.converter = FileConverter()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_files_dir = os.path.join(os.path.dirname(__file__), "test_files")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_get_file_type(self):
        self.assertEqual(self.converter.get_file_type("example.jpg"), "photos")
        self.assertEqual(self.converter.get_file_type("example.mp4"), "videos")
        self.assertEqual(self.converter.get_file_type("example.svg"), "vectors")
        self.assertEqual(self.converter.get_file_type("example.mp3"), "audio")
        self.assertEqual(self.converter.get_file_type("example.docx"), "documents")
        self.assertEqual(self.converter.get_file_type("example.zip"), "archives")
        self.assertEqual(self.converter.get_file_type("example.epub"), "ebooks")
        self.assertIsNone(self.converter.get_file_type("example.unknown"))

    def test_get_target_formats(self):
        self.assertIn("jpg", self.converter.get_target_formats("photos"))
        self.assertIn("png", self.converter.get_target_formats("photos"))
        self.assertIn("mp4", self.converter.get_target_formats("videos"))
        self.assertIn("avi", self.converter.get_target_formats("videos"))
        self.assertIn("svg", self.converter.get_target_formats("vectors"))
        self.assertIn("eps", self.converter.get_target_formats("vectors"))
        self.assertIn("mp3", self.converter.get_target_formats("audio"))
        self.assertIn("wav", self.converter.get_target_formats("audio"))
        self.assertIn("pdf", self.converter.get_target_formats("documents"))
        self.assertIn("txt", self.converter.get_target_formats("documents"))
        self.assertIn("zip", self.converter.get_target_formats("archives"))
        self.assertIn("tar", self.converter.get_target_formats("archives"))
        self.assertIn("epub", self.converter.get_target_formats("ebooks"))
        self.assertIn("mobi", self.converter.get_target_formats("ebooks"))

    def check_conversions(self, category):
        formats = self.converter.get_target_formats(category)
        for source in formats:
            for target in formats:
                if source == target:
                    continue
                with self.subTest(source=source, target=target):
                    input_path = os.path.join(self.test_files_dir, f"input.{source}")
                    output_path = os.path.join(self.temp_dir.name, f"from-{source}.{target}")
                    self.converter.convert_file(input_path, output_path, target)
                    self.assertGreater(os.path.getsize(output_path), 0)
                    if target == "pdf":
                        from PyPDF2 import PdfReader

                        with open(output_path, "rb") as pdf:
                            self.assertGreater(len(PdfReader(pdf).pages), 0)

    def test_convert_audio_files(self):
        self.check_conversions("audio")

    def test_convert_video_files(self):
        self.check_conversions("videos")

    def test_convert_image_files(self):
        self.check_conversions("photos")

    def test_convert_vector_files(self):
        self.check_conversions("vectors")

    def test_convert_document_files(self):
        self.check_conversions("documents")

    def test_convert_archive_files(self):
        self.check_conversions("archives")

    def test_convert_ebook_files(self):
        self.check_conversions("ebooks")

    def test_unsupported_conversion(self):
        input_path = os.path.join(self.test_files_dir, "input.txt")
        output_path = os.path.join(self.temp_dir.name, "output.unknown")
        with self.assertRaises(ValueError):
            self.converter.convert_file(input_path, output_path, "unknown")

    def test_invalid_input_path(self):
        input_path = os.path.join(self.test_files_dir, "non-existent.jpg")
        output_path = os.path.join(self.temp_dir.name, "output.png")
        with self.assertRaises(Exception):
            self.converter._convert_photo(input_path, output_path, "png")

    def test_invalid_output_path(self):
        input_path = os.path.join(self.test_files_dir, "input.jpg")
        output_path = os.path.join("/non-existent-dir", "output.png")
        with self.assertRaises(Exception):
            self.converter._convert_photo(input_path, output_path, "png")

    def test_progress_callback(self):
        input_path = os.path.join(self.test_files_dir, "input.mp4")
        output_path = os.path.join(self.temp_dir.name, "output.avi")
        progress = []
        self.converter.convert_file(input_path, output_path, "avi", progress.append)
        self.assertTrue(all(0 <= value <= 1 for value in progress))
        self.assertEqual(progress[-1], 1.0)
        self.assertTrue(os.path.exists(output_path))


if __name__ == "__main__":
    unittest.main()
