import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, Gio, Pango, GLib, GdkPixbuf, GObject
import gettext
import locale
import queue
import json
import os
from pathlib import Path
import sys
import threading
import time
import requests
from packaging import version
from datetime import datetime, timedelta
import mimetypes

if __package__:
    from .converter import FileConverter
else:
    from converter import FileConverter


APP_VERSION = "0.2.0"


class FileCard(Gtk.ListBoxRow):
    def __init__(self, file_path, converter, parent_window):
        super().__init__()
        self.file_path = file_path
        self.converter = converter
        self.parent_window = parent_window
        self.targets = converter.get_target_formats_for_file(file_path)
        self.build_ui()

    def build_ui(self):
        self.set_activatable(False)
        card = Gtk.Box(spacing=12, margin=10)
        card.pack_start(
            Gtk.Image.new_from_icon_name(self.get_file_icon(), Gtk.IconSize.DND), False, False, 0
        )
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.file_name_label = Gtk.Label(label=os.path.basename(self.file_path), xalign=0)
        self.file_name_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.file_name_label.set_tooltip_text(self.file_path)
        info.pack_start(self.file_name_label, True, True, 0)
        self.metadata_label = Gtk.Label(xalign=0)
        self.metadata_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.metadata_label.get_style_context().add_class("dim-label")
        info.pack_start(self.metadata_label, True, True, 0)
        card.pack_start(info, True, True, 0)

        self.to_combo = Gtk.ComboBoxText(valign=Gtk.Align.CENTER)
        for fmt in self.targets:
            self.to_combo.append(fmt, fmt.upper())
        self.to_combo.set_active(0)
        self.to_combo.connect("changed", self.on_format_changed)
        card.pack_start(self.to_combo, False, False, 0)

        self.remove_button = Gtk.Button.new_from_icon_name(
            "window-close-symbolic", Gtk.IconSize.BUTTON
        )
        self.remove_button.set_valign(Gtk.Align.CENTER)
        self.remove_button.set_relief(Gtk.ReliefStyle.NONE)
        self.remove_button.connect("clicked", lambda button: self.parent_window.remove_file(self))
        card.pack_start(self.remove_button, False, False, 0)
        self.add(card)
        self.update_text()
        self.reset_metadata()

    def get_file_icon(self):
        mime_type, _ = mimetypes.guess_type(self.file_path)
        if mime_type:
            if mime_type.startswith("image/"):
                return "image-x-generic"
            elif mime_type.startswith("video/"):
                return "video-x-generic"
            elif mime_type.startswith("audio/"):
                return "audio-x-generic"
            elif mime_type.startswith("text/"):
                return "text-x-generic"
            elif "pdf" in mime_type:
                return "application-pdf"
            elif "msword" in mime_type or "officedocument" in mime_type:
                return "x-office-document"
        return "application-x-generic"

    def on_format_changed(self, combo):
        self.reset_metadata()
        self.parent_window.progress_bar.hide()

    def get_file_path(self):
        return self.file_path

    def get_target_format(self):
        return self.to_combo.get_active_id()

    def set_result(self, message, detail, failed=False):
        self.metadata_label.set_text(message)
        self.metadata_label.set_tooltip_text(detail)
        style = self.metadata_label.get_style_context()
        if failed:
            style.add_class("error")
        else:
            style.remove_class("error")

    def update_text(self):
        self.to_combo.set_tooltip_text(_("Convert to:"))
        self.remove_button.set_tooltip_text(_("Remove from list"))

    def reset_metadata(self):
        try:
            stat = os.stat(self.file_path)
            size = GLib.format_size(stat.st_size)
            fmt = self.converter.get_current_format(self.file_path).upper()
            modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
            self.set_result(f"{fmt}  ·  {size}", f"{self.file_path}\n{size}  ·  {modified}")
        except OSError as error:
            self.set_result(_("Error retrieving metadata: {}").format(error), str(error), True)


class ConversionWindow(Gtk.Window):
    def __init__(self):
        Gtk.Window.__init__(self, title="Files Converter")
        self.set_default_size(610, 520)
        self.set_size_request(440, 340)
        self.connect("delete-event", self.on_close)
        self.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.drag_dest_add_uri_targets()
        self.connect("drag-data-received", self.on_files_dropped)
        self.converter = FileConverter()
        self.start_time = None
        self.current_progress = 0
        self.conversion_active = False
        self.stop_requested = threading.Event()
        self.file_queue = queue.Queue()
        self.pending_scans = 0
        self.scan_start_time = None
        self.scan_added = 0
        self.added_files = set()
        self.conversion_weights = {
            "photos": 1,
            "videos": 5,
            "vectors": 2,
            "audio": 1.5,
            "documents": 1,
            "archives": 3,
            "ebooks": 1.2,
        }
        self.settings = self.load_settings()
        self.build_ui()
        self.apply_settings()

    def build_ui(self):
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        # Add menu bar
        menubar = Gtk.MenuBar()

        # File menu
        filemenu = Gtk.Menu()
        self.filem = Gtk.MenuItem(label=_("File"))
        self.filem.set_submenu(filemenu)

        self.add_files = Gtk.MenuItem(label=_("Add files"))
        self.add_files.connect("activate", self.on_select_files_clicked)
        filemenu.append(self.add_files)

        self.open_folder = Gtk.MenuItem(label=_("Open folder"))
        self.open_folder.connect("activate", self.on_open_folder_clicked)
        filemenu.append(self.open_folder)

        # Settings menu
        settingsmenu = Gtk.Menu()
        self.settingsm = Gtk.MenuItem(label=_("Settings"))
        self.settingsm.set_submenu(settingsmenu)

        self.settings_item = Gtk.MenuItem(label=_("Preferences"))
        self.settings_item.connect("activate", self.open_settings)
        settingsmenu.append(self.settings_item)

        # Help menu
        helpmenu = Gtk.Menu()
        self.helpm = Gtk.MenuItem(label=_("Help"))
        self.helpm.set_submenu(helpmenu)

        self.about_item = Gtk.MenuItem(label=_("About"))
        self.about_item.connect("activate", self.open_about_dialog)
        helpmenu.append(self.about_item)

        self.report_bug = Gtk.MenuItem(label=_("Report a bug"))
        self.report_bug.connect("activate", self.open_report_bug)
        helpmenu.append(self.report_bug)

        self.check_updates = Gtk.MenuItem(label=_("Check for Updates"))
        self.check_updates.connect("activate", self.check_for_updates)
        helpmenu.append(self.check_updates)

        self.donate = Gtk.MenuItem(label=_("Support"))
        self.donate.connect("activate", self.open_donate)
        helpmenu.append(self.donate)

        menubar.append(self.filem)
        menubar.append(self.settingsm)
        menubar.append(self.helpm)

        main_box.pack_start(menubar, False, False, 0)

        toolbar = Gtk.Box(spacing=8, margin_start=16, margin_end=16)
        self.add_button = Gtk.Button(label=_("Add files"))
        self.add_button.set_image(
            Gtk.Image.new_from_icon_name("list-add-symbolic", Gtk.IconSize.BUTTON)
        )
        self.add_button.set_always_show_image(True)
        self.add_button.connect("clicked", self.on_select_files_clicked)
        self.folder_button = Gtk.Button(label=_("Open folder"))
        self.folder_button.connect("clicked", self.on_open_folder_clicked)
        self.clear_all_button = Gtk.Button(label=_("Clear All"))
        self.clear_all_button.connect("clicked", self.on_clear_all_clicked)
        toolbar.pack_start(self.add_button, False, False, 0)
        toolbar.pack_start(self.folder_button, False, False, 0)
        toolbar.pack_end(self.clear_all_button, False, False, 0)
        main_box.pack_start(toolbar, False, False, 0)

        header = Gtk.Box(spacing=8, margin_start=16, margin_end=16)
        self.header_label = Gtk.Label(xalign=0)
        header.pack_start(self.header_label, True, True, 0)
        self.batch_combo = Gtk.ComboBoxText()
        self.batch_combo.set_no_show_all(True)
        self.batch_combo.connect("changed", self.on_batch_changed)
        header.pack_end(self.batch_combo, False, False, 0)
        main_box.pack_start(header, False, False, 0)

        scrolled = Gtk.ScrolledWindow(margin_start=16, margin_end=16)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_shadow_type(Gtk.ShadowType.IN)
        self.file_list = Gtk.ListBox()
        self.file_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.file_list.set_header_func(self.row_separator)
        self.empty_label = Gtk.Label()
        self.empty_label.get_style_context().add_class("dim-label")
        self.empty_label.show()
        self.file_list.set_placeholder(self.empty_label)
        scrolled.add(self.file_list)
        main_box.pack_start(scrolled, True, True, 0)

        self.progress_bar = Gtk.ProgressBar(margin_start=16, margin_end=16, show_text=True)
        self.progress_bar.set_no_show_all(True)
        self.progress_bar.set_ellipsize(Pango.EllipsizeMode.END)
        main_box.pack_start(self.progress_bar, False, False, 0)

        footer = Gtk.Box(spacing=8, margin_start=16, margin_end=16, margin_bottom=16)
        self.output_button = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
        self.output_button.connect("clicked", self.open_settings)
        self.output_label = Gtk.Label(xalign=0)
        self.output_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.output_button.add(self.output_label)
        footer.pack_start(self.output_button, True, True, 0)
        self.convert_button = Gtk.Button(label=_("Convert"))
        self.convert_button.get_style_context().add_class("suggested-action")
        self.convert_button.connect("clicked", self.on_convert_clicked)
        self.cancel_button = Gtk.Button(label=_("Cancel"))
        self.cancel_button.connect("clicked", self.on_cancel_clicked)
        footer.pack_end(self.convert_button, False, False, 0)
        footer.pack_end(self.cancel_button, False, False, 0)
        main_box.pack_end(footer, False, False, 0)
        self.add(main_box)

    @staticmethod
    def row_separator(row, previous):
        row.set_header(Gtk.Separator() if previous else None)

    def on_files_dropped(self, widget, context, x, y, data, info, timestamp):
        accepted = False
        if not self.conversion_active:
            for uri in data.get_uris():
                path = Gio.File.new_for_uri(uri).get_path()
                if path and self.add_file_or_folder(path):
                    accepted = True
        Gtk.drag_finish(context, accepted, False, timestamp)

    def on_batch_changed(self, combo):
        target = combo.get_active_id()
        if not target:
            return
        for card in self.file_list.get_children():
            card.to_combo.set_active_id(target)
        combo.set_active(0)

    def update_queue_controls(self):
        size = len(self.added_files)
        self.header_label.set_text(f"{_('Selected files:')} {size}")
        ready = bool(size) and not self.pending_scans and not self.conversion_active
        self.convert_button.set_sensitive(ready)
        self.clear_all_button.set_sensitive(ready)
        if self.pending_scans or size < 2:
            self.batch_combo.hide()
            return
        cards = self.file_list.get_children()
        self.batch_combo.remove_all()
        self.batch_combo.append_text(_("Convert all to…"))
        self.batch_combo.set_active(0)
        common = set(cards[0].targets)
        for card in cards[1:]:
            common.intersection_update(card.targets)
        for fmt in sorted(common):
            self.batch_combo.append(fmt, fmt.upper())
        self.batch_combo.set_visible(bool(common))

    def on_select_files_clicked(self, widget):
        dialog = Gtk.FileChooserDialog(
            title=_("Please choose files"), parent=self, action=Gtk.FileChooserAction.OPEN
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK
        )
        dialog.set_select_multiple(True)

        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            file_paths = dialog.get_filenames()
            for file_path in file_paths:
                self.add_file(file_path, refresh=False)
            self.update_queue_controls()

        dialog.destroy()

    def on_convert_clicked(self, widget):
        if self.conversion_active or self.pending_scans:
            return
        files_to_convert = self.file_list.get_children()
        if not files_to_convert:
            self.show_error_dialog(_("No files selected for conversion."))
            return

        if self.default_output_dir == "ask":
            output_dir = self.choose_output_directory()
            if not output_dir:
                return
        elif self.default_output_dir == "custom":
            if self.custom_output_dir:
                output_dir = self.custom_output_dir
            else:
                self.show_error_dialog(
                    _(
                        "No custom directory has been selected for conversion. Please select a directory to proceed."
                    )
                )
                return
        else:  # "Same as input"
            output_dir = None  # Will be set per file in the conversion process

        jobs = [(card.get_file_path(), card.get_target_format()) for card in files_to_convert]
        for card in files_to_convert:
            card.reset_metadata()
        self.stop_requested.clear()
        self.set_busy(True)
        self.progress_bar.show()
        self.start_time = time.monotonic()
        self.set_progress(0, 1, len(jobs))
        self.progress_timer = GLib.timeout_add(1000, self.update_progress_bar)
        threading.Thread(target=self.convert_files, args=(jobs, output_dir), daemon=True).start()

    def set_busy(self, busy):
        self.conversion_active = busy
        for control in (
            self.add_button,
            self.folder_button,
            self.filem,
            self.settingsm,
            self.output_button,
            self.batch_combo,
            self.file_list,
        ):
            control.set_sensitive(not busy)
        self.cancel_button.set_sensitive(True)
        self.cancel_button.set_label(_("Stop after current file") if busy else _("Cancel"))
        self.update_queue_controls()

    def job_weight(self, path):
        try:
            size = max(os.path.getsize(path), 1)
        except OSError:
            # A missing input is reported by its own job. Keep processing the rest.
            size = 1
        return size * self.conversion_weights.get(self.converter.get_file_type(path), 1)

    def convert_files(self, jobs, output_dir):
        weights = [self.job_weight(path) for path, target in jobs]
        total = sum(weights)
        processed = 0
        results = []
        for index, (path, target) in enumerate(jobs):
            if self.stop_requested.is_set():
                break

            def report(fraction):
                progress = (processed + weights[index] * fraction) / total
                GLib.idle_add(self.set_progress, progress, index + 1, len(jobs))

            report(0)
            try:
                output = self.converter.output_path(path, target, output_dir)
                saved = self.converter.convert_file(
                    path, output, target, report, rename_on_conflict=True
                )
                results.append((saved, None))
            except Exception as error:
                results.append((None, str(error) or type(error).__name__))
                report(1)
            processed += weights[index]
        GLib.idle_add(self.conversion_completed, results)

    def set_progress(self, progress, current, total):
        self.current_progress = progress
        self.current_item = f"{current}/{total}"
        self.progress_bar.set_fraction(progress)
        self.update_progress_bar()

    def update_progress_bar(self):
        progress_text = f"{self.current_item}  ·  {self.current_progress:.1%}"
        if 0 < self.current_progress < 1:
            elapsed = time.monotonic() - self.start_time
            seconds = elapsed * (1 - self.current_progress) / self.current_progress
            if 1 <= seconds < 86400 * 365:
                progress_text += "  " + _("(Est. {} remaining)").format(
                    str(timedelta(seconds=int(seconds)))
                )
        self.progress_bar.set_text(progress_text)
        return True

    def conversion_completed(self, results):
        GLib.source_remove(self.progress_timer)
        cards = self.file_list.get_children()
        errors = []
        for card, (saved, error) in zip(cards, results):
            if error:
                card.set_result(error, error, failed=True)
                errors.append(
                    _("Error converting {}: {}").format(os.path.basename(card.file_path), error)
                )
            elif self.autoremove_converted:
                self.file_list.remove(card)
                self.added_files.discard(card.file_path)
            else:
                card.set_result("✓  " + os.path.basename(saved), saved)

        succeeded = len(results) - len(errors)
        summary = _("Converted {done} of {total}").format(done=succeeded, total=len(cards))
        if len(results) < len(cards):
            summary += "  ·  " + _("Stopped")
        self.set_busy(False)
        self.progress_bar.set_text(summary)
        if errors:
            # Keep the dialog bounded. Each failed row retains its own details.
            self.show_error_dialog(summary + "\n\n" + "\n".join(errors[:3])[:500])
        elif succeeded == len(cards):
            self.show_info_dialog(_("Conversion completed successfully!"))

    def on_close(self, widget, event):
        if self.conversion_active:
            self.on_cancel_clicked(widget)
            return True
        return False

    def on_cancel_clicked(self, widget):
        if self.conversion_active:
            self.stop_requested.set()
            self.cancel_button.set_sensitive(False)
        else:
            self.destroy()

    def remove_file(self, file_card):
        self.file_list.remove(file_card)
        self.added_files.discard(file_card.get_file_path())
        self.update_queue_controls()
        self.progress_bar.hide()

    def on_clear_all_clicked(self, button):
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text=_("Clear all files?"),
        )
        dialog.format_secondary_text(_("Are you sure you want to remove all files from the list?"))
        response = dialog.run()
        if response == Gtk.ResponseType.YES:
            self.clear_all_files()
        dialog.destroy()

    def clear_all_files(self):
        for child in self.file_list.get_children():
            self.file_list.remove(child)
        self.added_files.clear()
        self.progress_bar.hide()
        self.update_queue_controls()

    def choose_output_directory(self):
        dialog = Gtk.FileChooserDialog(
            title=_("Select Output Directory"),
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK
        )
        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            output_dir = dialog.get_filename()
            dialog.destroy()
            return output_dir
        dialog.destroy()
        return None

    def show_error_dialog(self, message):
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            text=_("Error"),
        )
        dialog.format_secondary_text(message)
        dialog.run()
        dialog.destroy()

    def show_info_dialog(self, message):
        if self.notifications_enabled:
            dialog = Gtk.MessageDialog(
                transient_for=self,
                flags=0,
                message_type=Gtk.MessageType.INFO,
                buttons=Gtk.ButtonsType.OK,
                text=_("Information"),
            )
            dialog.format_secondary_text(message)
            dialog.run()
            dialog.destroy()

    def on_open_folder_clicked(self, widget):
        dialog = Gtk.FileChooserDialog(
            title=_("Please choose a folder"),
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK
        )

        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            folder_path = dialog.get_filename()
            self.add_folder(folder_path)

        dialog.destroy()

    def open_about_dialog(self, widget):
        about_dialog = Gtk.AboutDialog()
        about_dialog.set_transient_for(self)
        about_dialog.set_modal(True)

        about_dialog.set_program_name("Files Converter")
        about_dialog.set_version(APP_VERSION)
        about_dialog.set_copyright("© 2024 Vladyslav Lodzhuk")
        about_dialog.set_comments(_("A file conversion utility with context menu integration"))
        about_dialog.set_website("https://github.com/zaraford/files-converter")
        about_dialog.set_website_label(_("GitHub Repository"))
        about_dialog.set_license_type(Gtk.License.MIT_X11)

        # Add the logo
        icon_path = "/usr/share/icons/hicolor/96x96/apps/files-converter.png"
        if os.path.exists(icon_path):
            logo = GdkPixbuf.Pixbuf.new_from_file(icon_path)
            about_dialog.set_logo(logo)
        else:
            print(_("Warning: Icon file not found at {icon_path}").format(icon_path=icon_path))

        about_dialog.run()
        about_dialog.destroy()

    def open_report_bug(self, widget):
        Gtk.show_uri_on_window(
            self, "https://github.com/zaraford/files-converter/issues", Gdk.CURRENT_TIME
        )

    def open_donate(self, widget):
        Gtk.show_uri_on_window(self, "https://ko-fi.com/zaraford", Gdk.CURRENT_TIME)

    def get_settings_path(self):
        return Path(GLib.get_user_config_dir()) / "files-converter" / "settings.json"

    def open_settings(self, widget):
        dialog = SettingsDialog(self, self.settings)
        dialog.run()
        dialog.destroy()

    def save_settings(self):
        settings_path = self.get_settings_path()
        try:
            settings_path.parent.mkdir(parents=True, exist_ok=True)
            with settings_path.open("w", encoding="utf-8") as f:
                json.dump(self.settings, f, indent=2)
        except OSError as error:
            self.show_error_dialog(str(error))

    def load_settings(self):
        settings_path = self.get_settings_path()
        language = (locale.getlocale()[0] or "en")[:2]
        lang_code = (
            language if language in ["en", "cs", "de", "es", "fr", "it", "pl", "uk"] else "en"
        )
        self.load_translations(lang_code)
        default_settings = {
            "language": lang_code,
            "theme": "system",
            "output_directory": "same",
            "custom_directory": "",
            "notifications_enabled": True,
            "autoremove_converted": False,
        }

        try:
            loaded = json.loads(settings_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default_settings
        except (OSError, ValueError):
            print(_("Error reading settings file. Using default settings."))
            return default_settings

        choices = {
            "language": ("en", "cs", "de", "es", "fr", "it", "pl", "uk"),
            "theme": ("system", "light", "dark"),
            "output_directory": ("ask", "same", "custom"),
        }
        if isinstance(loaded, dict):
            for key, default in default_settings.items():
                value = loaded.get(key)
                if not isinstance(value, type(default)):
                    continue
                if key in choices and value not in choices[key]:
                    continue
                default_settings[key] = value
        return default_settings

    def apply_settings(self):
        # Apply language
        lang_code = self.settings["language"]
        self.load_translations(lang_code)

        # Apply theme
        self.set_theme(self.settings["theme"])

        # Apply output directory setting
        self.default_output_dir = self.settings["output_directory"]
        if self.default_output_dir == "custom":
            self.custom_output_dir = self.settings["custom_directory"]
        else:
            self.custom_output_dir = None

        # Apply notifications setting
        self.notifications_enabled = self.settings["notifications_enabled"]

        # Apply autoremove setting
        self.autoremove_converted = self.settings["autoremove_converted"]
        self.update_interface_text()

    def load_translations(self, lang_code):
        global _
        # Prefer the checkout or per-user catalogs over older system packages.
        locations = [
            Path(__file__).resolve().parents[2] / "locale",
            Path(GLib.get_user_data_dir()) / "locale",
            Path(sys.prefix) / "share" / "locale",
        ]
        localedir = next(
            (path for path in locations if gettext.find("files-converter", path, [lang_code])),
            "/usr/share/locale",
        )
        lang = gettext.translation(
            "files-converter", localedir=localedir, languages=[lang_code], fallback=True
        )
        _ = lang.gettext
        self.converter.translate = _

    def update_interface_text(self):
        # Update menu items
        self.filem.set_label(_("File"))
        self.settingsm.set_label(_("Settings"))
        self.helpm.set_label(_("Help"))
        self.add_files.set_label(_("Add files"))
        self.open_folder.set_label(_("Open folder"))
        self.settings_item.set_label(_("Preferences"))
        self.about_item.set_label(_("About"))
        self.report_bug.set_label(_("Report a bug"))
        self.check_updates.set_label(_("Check for Updates"))
        self.donate.set_label(_("Support"))

        self.add_button.set_label(_("Add files"))
        self.folder_button.set_label(_("Open folder"))
        self.clear_all_button.set_label(_("Clear All"))
        self.empty_label.set_text(_("Drop files or folders here"))
        location = {
            "same": _("Same as input"),
            "ask": _("Ask each time"),
            "custom": self.custom_output_dir or _("Not selected"),
        }[self.default_output_dir]
        self.output_label.set_text("→  " + location)
        self.output_button.set_tooltip_text(_("Default output directory:") + " " + location)
        self.update_queue_controls()

        # Update convert button
        self.convert_button.set_label(_("Convert"))
        self.cancel_button.set_label(_("Cancel"))

        # Update file cards
        for child in self.file_list.get_children():
            if isinstance(child, FileCard):
                child.update_text()

    def set_theme(self, theme):
        settings = Gtk.Settings.get_default()
        if theme == "system":
            # Reset to system default
            settings.reset_property("gtk-application-prefer-dark-theme")
        elif theme == "light":
            settings.set_property("gtk-application-prefer-dark-theme", False)
        elif theme == "dark":
            settings.set_property("gtk-application-prefer-dark-theme", True)

        # Force theme update
        self.queue_draw()
        for widget in self.get_children():
            widget.queue_draw()

    def add_file_or_folder(self, path):
        if os.path.isdir(path):
            self.add_folder(path)
            return True
        return self.add_file(path)

    def add_folder(self, folder_path):
        if not self.pending_scans:
            self.scan_start_time = time.monotonic()
            self.scan_added = 0
            self.show_progress_dialog(_("Processing folder"), _("Scanning for supported files..."))
            GLib.timeout_add(50, self.update_ui_from_queue)
        self.pending_scans += 1
        self.update_queue_controls()
        threading.Thread(target=self.process_folder, args=(folder_path,), daemon=True).start()

    def process_folder(self, folder_path):
        try:
            for root, dirs, files in os.walk(folder_path):
                for name in sorted(files):
                    if self.converter.get_file_type(name):
                        self.file_queue.put(os.path.join(root, name))
        finally:
            self.file_queue.put(None)

    def update_ui_from_queue(self):
        deadline = time.monotonic() + 0.035
        while time.monotonic() < deadline:
            try:
                path = self.file_queue.get_nowait()
            except queue.Empty:
                break
            if path is None:
                self.pending_scans -= 1
            elif self.add_file(path, refresh=False):
                self.scan_added += 1
        self.update_queue_controls()
        if self.pending_scans:
            return True

        self.hide_progress_dialog()
        if self.scan_added:
            message = _(
                "Added {total_files} supported files.\nScan completed in {formatted_time}."
            ).format(
                total_files=self.scan_added,
                formatted_time=self.format_time(time.monotonic() - self.scan_start_time),
            )
            self.show_info_dialog(message)
        else:
            self.show_info_dialog(_("No supported files found in the selected folder."))
        return False

    def format_time(self, seconds):
        if seconds < 60:
            return f"{seconds:.2f} " + _("seconds")
        else:
            minutes, seconds = divmod(seconds, 60)
            return _("{} minutes and").format(int(minutes)) + f" {seconds:.2f} " + _("seconds")

    def add_file(self, file_path, refresh=True):
        file_path = os.path.abspath(file_path)
        if (
            file_path in self.added_files
            or not self.converter.get_file_type(file_path)
            or not os.path.isfile(file_path)
        ):
            return False
        file_card = FileCard(file_path, self.converter, self)
        self.file_list.add(file_card)
        file_card.show_all()
        self.added_files.add(file_path)
        self.progress_bar.hide()
        if refresh:
            self.update_queue_controls()
        return True

    def show_progress_dialog(self, title, message):
        if self.notifications_enabled:
            self.progress_dialog = Gtk.MessageDialog(
                transient_for=self,
                flags=0,
                message_type=Gtk.MessageType.INFO,
                buttons=Gtk.ButtonsType.NONE,
                text=title,
            )
            self.progress_dialog.format_secondary_text(message)
            self.progress_dialog.show_all()

    def hide_progress_dialog(self):
        if hasattr(self, "progress_dialog"):
            self.progress_dialog.destroy()
            del self.progress_dialog

    def check_for_updates(self, widget):
        try:
            response = requests.get(
                "https://api.github.com/repos/zaraford/files-converter/releases/latest", timeout=10
            )
            response.raise_for_status()
            latest_release = response.json()
            latest_version = latest_release["tag_name"].lstrip("v")

            if version.parse(latest_version) > version.parse(APP_VERSION):
                message = _(
                    "A new version ({}) is available. Would you like to open the download page?"
                ).format(latest_version)
                dialog = Gtk.MessageDialog(
                    transient_for=self,
                    flags=0,
                    message_type=Gtk.MessageType.QUESTION,
                    buttons=Gtk.ButtonsType.YES_NO,
                    text=_("Update Available"),
                )
                dialog.format_secondary_text(message)
                response = dialog.run()
                if response == Gtk.ResponseType.YES:
                    Gtk.show_uri_on_window(
                        self,
                        "https://github.com/zaraford/files-converter/releases",
                        Gdk.CURRENT_TIME,
                    )
                dialog.destroy()
            else:
                self.show_info_dialog(_("You are using the latest version."))
        except Exception as e:
            self.show_error_dialog(_("Failed to check for updates: {}").format(str(e)))


class SettingsDialog(Gtk.Dialog):
    __gsignals__ = {"language-changed": (GObject.SignalFlags.RUN_FIRST, None, (str,))}

    def __init__(self, parent, current_settings):
        super().__init__(title=_("Preferences"), transient_for=parent, flags=0)
        self.set_default_size(400, 250)
        self.set_border_width(10)

        self.parent = parent
        self.current_settings = current_settings

        box = self.get_content_area()
        box.set_spacing(10)

        # Create a grid to organize the settings
        self.grid = Gtk.Grid()
        self.grid.set_column_spacing(20)
        self.grid.set_row_spacing(10)
        box.pack_start(self.grid, True, True, 0)

        # Language setting
        self.lang_label = Gtk.Label(label=_("Language:"))
        self.lang_label.set_halign(Gtk.Align.START)
        self.lang_combo = Gtk.ComboBoxText()
        self.lang_combo.set_hexpand(True)
        languages = [
            ("en", "English"),
            ("cs", "Čeština"),
            ("de", "Deutsch"),
            ("es", "Español"),
            ("fr", "Français"),
            ("it", "Italiano"),
            ("pl", "Polski"),
            ("uk", "Українська"),
        ]
        for lang_code, lang_name in languages:
            self.lang_combo.append(lang_code, lang_name)
        self.lang_combo.set_active_id(current_settings["language"])
        self.lang_combo.connect("changed", self.on_setting_changed)

        # Theme setting
        self.theme_label = Gtk.Label(label=_("Theme:"))
        self.theme_label.set_halign(Gtk.Align.START)
        self.theme_combo = Gtk.ComboBoxText()
        self.theme_combo.set_hexpand(True)
        themes = [("system", _("System default")), ("light", _("Light")), ("dark", _("Dark"))]
        for theme_id, theme_name in themes:
            self.theme_combo.append(theme_id, theme_name)
        self.theme_combo.set_active_id(current_settings["theme"])
        self.theme_combo.connect("changed", self.on_setting_changed)

        # Create a box for the theme combo and icon
        theme_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        theme_box.pack_start(self.theme_combo, True, True, 0)

        # Add exclamation mark icon
        self.theme_icon = Gtk.Image.new_from_icon_name("dialog-info-symbolic", Gtk.IconSize.BUTTON)
        self.theme_icon.set_tooltip_text("")
        theme_box.pack_start(self.theme_icon, False, False, 0)

        # Output directory setting
        self.dir_label = Gtk.Label(label=_("Default output directory:"))
        self.dir_label.set_halign(Gtk.Align.START)
        self.dir_combo = Gtk.ComboBoxText()
        self.dir_combo.set_hexpand(True)
        dir_options = [
            ("same", _("Same as input")),
            ("custom", _("Choose directory")),
            ("ask", _("Ask each time")),
        ]
        for dir_id, dir_name in dir_options:
            self.dir_combo.append(dir_id, dir_name)
        self.dir_combo.set_active_id(current_settings["output_directory"])
        self.dir_combo.connect("changed", self.on_dir_combo_changed)

        # Custom directory options
        self.custom_dir_button = Gtk.Button(label=_("Choose custom directory"))
        self.custom_dir_button.connect("clicked", self.on_custom_dir_clicked)
        self.custom_dir = current_settings["custom_directory"]
        self.custom_dir_label = Gtk.Label(label=self.custom_dir or _("Not selected"))
        self.custom_dir_label.set_halign(Gtk.Align.START)
        self.custom_dir_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.custom_dir_label.set_max_width_chars(30)

        # Add widgets to the grid
        self.grid.attach(self.lang_label, 0, 0, 1, 1)
        self.grid.attach(self.lang_combo, 1, 0, 1, 1)
        self.grid.attach(self.theme_label, 0, 1, 1, 1)
        self.grid.attach(theme_box, 1, 1, 1, 1)
        self.grid.attach(self.dir_label, 0, 2, 1, 1)
        self.grid.attach(self.dir_combo, 1, 2, 1, 1)

        # Add a separator
        separator = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        box.pack_start(separator, False, False, 10)

        # Add a switch for enabling/disabling notifications
        notifications_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
        self.notifications_label = Gtk.Label(label=_("Enable notifications:"))
        self.notifications_label.set_halign(Gtk.Align.START)
        self.notifications_switch = Gtk.Switch()
        self.notifications_switch.set_active(current_settings["notifications_enabled"])
        self.notifications_switch.connect("notify::active", self.on_setting_changed)
        notifications_box.pack_start(self.notifications_label, False, False, 0)
        notifications_box.pack_end(self.notifications_switch, False, False, 0)
        box.pack_start(notifications_box, False, False, 0)

        # Add a switch for auto-removing converted files
        autoremove_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
        self.autoremove_label = Gtk.Label(label=_("Auto-remove converted files:"))
        self.autoremove_label.set_halign(Gtk.Align.START)
        self.autoremove_switch = Gtk.Switch()
        self.autoremove_switch.set_active(current_settings["autoremove_converted"])
        self.autoremove_switch.connect("notify::active", self.on_setting_changed)
        autoremove_box.pack_start(self.autoremove_label, False, False, 0)
        autoremove_box.pack_end(self.autoremove_switch, False, False, 0)
        box.pack_start(autoremove_box, False, False, 0)

        self.show_all()
        self.on_dir_combo_changed(self.dir_combo)
        self.update_theme_icon()

    def on_dir_combo_changed(self, combo):
        show_custom = combo.get_active_id() == "custom"
        if show_custom:
            if self.custom_dir_button not in self.grid.get_children():
                self.grid.attach(self.custom_dir_button, 1, 3, 1, 1)
                self.grid.attach(self.custom_dir_label, 1, 4, 1, 1)
        else:
            if self.custom_dir_button in self.grid.get_children():
                self.grid.remove(self.custom_dir_button)
                self.grid.remove(self.custom_dir_label)

                self.resize(1, 1)

        self.grid.show_all()
        self.update_theme_icon()
        self.on_setting_changed(combo)

    def on_custom_dir_clicked(self, button):
        dialog = Gtk.FileChooserDialog(
            title=_("Select Custom Output Directory"),
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK
        )
        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            folder_path = dialog.get_filename()
            self.custom_dir = folder_path
            self.custom_dir_label.set_text(folder_path)
            self.custom_dir_label.set_tooltip_text(folder_path)
            self.on_setting_changed(button)
        dialog.destroy()

    def on_setting_changed(self, widget, switch_gparam=None):
        # Update settings
        if not self.theme_combo.get_active_id() or not self.dir_combo.get_active_id():
            return
        self.current_settings["language"] = self.lang_combo.get_active_id()
        self.current_settings["theme"] = self.theme_combo.get_active_id()
        self.current_settings["output_directory"] = self.dir_combo.get_active_id()
        self.current_settings["custom_directory"] = self.custom_dir
        self.current_settings["notifications_enabled"] = self.notifications_switch.get_active()
        self.current_settings["autoremove_converted"] = self.autoremove_switch.get_active()

        # Save and apply the new settings
        self.parent.save_settings()
        self.parent.apply_settings()

        if widget == self.lang_combo:
            self.update_texts()
            self.resize(1, 1)
        elif widget == self.theme_combo:
            self.update_theme_icon()

    def update_texts(self):
        # Update dialog title
        self.set_title(_("Preferences"))

        # Update labels
        self.lang_label.set_text(_("Language:"))
        self.theme_label.set_text(_("Theme:"))
        self.dir_label.set_text(_("Default output directory:"))
        self.custom_dir_button.set_label(_("Choose custom directory"))
        self.notifications_label.set_text(_("Enable notifications:"))
        self.autoremove_label.set_text(_("Auto-remove converted files:"))

        # Update combo box items
        self.update_combobox_texts(
            self.theme_combo,
            [("system", _("System default")), ("light", _("Light")), ("dark", _("Dark"))],
        )
        self.update_combobox_texts(
            self.dir_combo,
            [
                ("same", _("Same as input")),
                ("custom", _("Choose directory")),
                ("ask", _("Ask each time")),
            ],
        )

        # Update custom directory label if not selected
        if not self.current_settings["custom_directory"]:
            self.custom_dir_label.set_text(_("Not selected"))

        # Update tooltip
        if self.theme_icon.get_visible():
            gtk_theme = self.get_current_gtk_theme()
            tooltip_text = _("Current GTK theme: {gtk_theme}\n\n").format(gtk_theme=gtk_theme)
            tooltip_text += _(
                "Note: If you're unable to get a light theme, it may be due to your system's GTK theme settings."
            )
            self.theme_icon.set_tooltip_text(tooltip_text)

    def update_combobox_texts(self, combobox, new_texts):
        active_id = combobox.get_active_id()
        combobox.remove_all()
        for id, text in new_texts:
            combobox.append(id, text)
        combobox.set_active_id(active_id)

    def update_theme_icon(self):
        selected_theme = self.theme_combo.get_active_id()
        gtk_theme = self.get_current_gtk_theme()

        if selected_theme == "light":
            self.theme_icon.set_visible(True)
            tooltip_text = _("Current GTK theme: {gtk_theme}\n\n").format(gtk_theme=gtk_theme)
            tooltip_text += _(
                "Note: If you're unable to get a light theme, it may be due to your system's GTK theme settings."
            )
            self.theme_icon.set_tooltip_text(tooltip_text)
        else:
            self.theme_icon.set_visible(False)

    def get_current_gtk_theme(self):
        settings = Gtk.Settings.get_default()
        return settings.get_property("gtk-theme-name")


def main():
    win = ConversionWindow()
    win.connect("destroy", Gtk.main_quit)
    # Add files from command-line arguments
    for path in sys.argv[1:]:
        win.add_file_or_folder(path)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
