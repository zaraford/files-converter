import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from src.files_converter.ui import ConversionWindow, GLib, Gtk


@unittest.skipUnless(Gtk.init_check()[0], "GTK needs a display. Run under xvfb-run.")
class WindowTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        settings = patch.object(
            ConversionWindow, "get_settings_path", return_value=self.root / "settings.json"
        )
        settings.start()
        self.addCleanup(settings.stop)
        self.window = ConversionWindow()
        self.addCleanup(self.window.destroy)
        self.window.show_info_dialog = Mock()
        self.window.show_error_dialog = Mock()
        self.window.notifications_enabled = False

    def wait_for_idle(self):
        context = GLib.MainContext.default()
        deadline = time.monotonic() + 10
        while self.window.pending_scans or self.window.conversion_active:
            if time.monotonic() > deadline:
                self.fail("Window stayed busy")
            if not context.iteration(False):
                time.sleep(0.005)

    def photo(self, folder):
        path = self.root / folder / "photo.v2.PNG"
        path.parent.mkdir()
        Image.new("RGB", (8, 8), "green").save(path)
        return path

    def test_repeated_folder_scans_and_batch_selection(self):
        window = self.window
        first, second = self.photo("a"), self.photo("b")
        window.add_folder(first.parent)
        window.add_folder(second.parent)
        self.assertFalse(window.convert_button.get_sensitive())
        self.wait_for_idle()
        window.add_folder(self.root)
        self.wait_for_idle()
        self.assertEqual(window.added_files, {str(first), str(second)})
        self.assertTrue(window.batch_combo.get_visible())
        window.batch_combo.set_active_id("bmp")
        self.assertEqual([row.get_target_format() for row in window.file_list], ["bmp", "bmp"])
        window.on_convert_clicked(None)
        self.wait_for_idle()
        self.assertTrue(first.with_suffix(".bmp").exists())
        self.assertTrue(second.with_suffix(".bmp").exists())
        window.show_error_dialog.assert_not_called()

    def test_batch_recovery_removes_only_successful_rows(self):
        window = self.window
        window.autoremove_converted = True
        missing, valid = self.photo("a"), self.photo("b")
        window.add_file(missing)
        window.add_file(valid)
        missing.unlink()
        window.on_convert_clicked(None)
        self.wait_for_idle()
        self.assertEqual(window.added_files, {str(missing)})
        self.assertTrue(valid.with_suffix(".jpg").is_file())
        self.assertTrue(window.convert_button.get_sensitive())
        window.show_info_dialog.assert_not_called()
        window.show_error_dialog.assert_called_once()

    def test_stop_finishes_the_current_file_and_leaves_the_next(self):
        window = self.window
        first, second = self.photo("a"), self.photo("b")
        window.add_file(first)
        window.add_file(second)
        started, release = threading.Event(), threading.Event()
        convert = window.converter.convert_file

        def delayed(*args, **kwargs):
            started.set()
            release.wait(5)
            return convert(*args, **kwargs)

        with patch.object(window.converter, "convert_file", delayed):
            window.on_convert_clicked(None)
            self.assertTrue(started.wait(5))
            window.on_cancel_clicked(None)
            release.set()
            self.wait_for_idle()
        self.assertTrue(first.with_suffix(".jpg").is_file())
        self.assertFalse(second.with_suffix(".jpg").exists())
        self.assertTrue(window.convert_button.get_sensitive())
        window.show_info_dialog.assert_not_called()

    def test_zero_byte_input_failure_returns_to_idle(self):
        empty = self.root / "empty.png"
        empty.touch()
        window = self.window
        window.add_file(empty)
        window.on_convert_clicked(None)
        self.wait_for_idle()
        self.assertTrue(window.convert_button.get_sensitive())
        self.assertFalse(empty.with_suffix(".jpg").exists())
        window.show_error_dialog.assert_called_once()
        window.show_info_dialog.assert_not_called()

    def test_language_and_custom_location_survive_restart(self):
        self.window.settings.update(
            language="uk", output_directory="custom", custom_directory=str(self.root)
        )
        self.window.save_settings()
        window = ConversionWindow()
        self.addCleanup(window.destroy)
        self.assertEqual(window.custom_output_dir, str(self.root))
        self.assertEqual(window.empty_label.get_text(), "Перетягніть сюди файли або папки")
