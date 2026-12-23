import errno
import gettext
import os
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from itertools import count
from pathlib import Path


class FileConverter:
    def __init__(self):
        self.translate = gettext.gettext
        self.supported_formats = {
            "photos": ["jpg", "jpeg", "png", "gif", "bmp", "tiff", "webp"],
            "videos": ["mp4", "avi", "mov", "mkv", "webm"],
            "vectors": ["svg", "eps"],
            "audio": ["mp3", "wav", "ogg", "flac", "aac"],
            "documents": ["pdf", "docx", "txt", "rtf", "odt"],
            "archives": ["zip", "tar", "tar.gz", "tar.xz", "tar.bz2", "rar", "7z"],
            "ebooks": ["epub", "mobi", "azw3", "fb2", "txt", "rtf", "pdf"],
        }

    def get_file_type(self, file_path):
        extension = self.get_current_format(file_path)
        for file_type, formats in self.supported_formats.items():
            if extension in formats:
                return file_type
        return None

    def get_target_formats(self, file_type):
        return self.supported_formats.get(file_type, [])

    def get_current_format(self, file_path):
        name = os.path.basename(file_path).lower()
        for fmt in self.supported_formats["archives"]:
            if name.endswith("." + fmt) and len(name) > len(fmt) + 1:
                return fmt
        return os.path.splitext(name)[1][1:]

    def get_target_formats_for_file(self, file_path):
        # TXT, RTF and PDF can be handled by both document and ebook tools.
        source = self.get_current_format(file_path)
        targets = (
            fmt
            for formats in self.supported_formats.values()
            if source in formats
            for fmt in formats
            if fmt != source
        )
        return list(dict.fromkeys(targets))

    def output_path(self, input_path, target_format, output_dir=None):
        source = Path(input_path)
        suffix = "." + self.get_current_format(source)
        stem = source.name[: -len(suffix)]
        return (Path(output_dir) if output_dir else source.parent) / f"{stem}.{target_format}"

    def convert_file(
        self,
        input_path,
        output_path,
        target_format,
        progress_callback=None,
        *,
        rename_on_conflict=False,
    ):
        """Return the saved path. Existing files raise FileExistsError unless numbering is enabled."""
        _ = self.translate
        source = self.get_current_format(input_path)
        target = target_format.lower()
        if target not in self.get_target_formats_for_file(input_path):
            raise ValueError(_("Unsupported conversion: {} to {}").format(source, target))
        input_path = os.path.abspath(input_path)
        destination = Path(output_path)
        if not rename_on_conflict and os.path.lexists(destination):
            raise FileExistsError(str(destination))

        # Some encoders infer the format from the suffix. Keep partial output
        # private and on the destination filesystem until conversion succeeds.
        with tempfile.TemporaryDirectory(dir=destination.parent) as work:
            staged = os.path.abspath(os.path.join(work, "converted." + target))
            file_type = self.get_file_type(input_path)
            if file_type == "videos":
                self._convert_video(input_path, staged, target, progress_callback)
            elif file_type == "photos":
                self._convert_photo(input_path, staged, target)
            elif file_type == "vectors":
                self._convert_vector(input_path, staged, target)
            elif file_type == "audio":
                self._convert_audio(input_path, staged, target)
            elif file_type == "archives":
                self._convert_archive(input_path, staged, target)
            elif file_type == "documents" and target in self.supported_formats["documents"]:
                self._convert_document(input_path, staged, target)
            else:
                self._convert_ebook(input_path, staged, target)

            if (
                not os.path.isfile(staged)
                or os.path.islink(staged)
                or (target != "txt" and not os.path.getsize(staged))
            ):
                raise RuntimeError(_("The converter produced no output."))
            saved = self._publish(staged, destination, target, rename_on_conflict)

        if progress_callback:
            progress_callback(1.0)
        return str(saved)

    def _publish(self, staged, destination, target, rename_on_conflict):
        suffix = "." + target
        stem = destination.name.removesuffix(suffix)
        for index in count():
            path = destination if not index else destination.with_name(f"{stem} ({index}){suffix}")
            try:
                self._save_exclusive(staged, path)
                return path
            except FileExistsError:
                if not rename_on_conflict:
                    raise

    @staticmethod
    def _save_exclusive(staged, path):
        # An exclusive link also protects against concurrent conversions.
        try:
            os.link(staged, path)
            return
        except OSError as error:
            if error.errno not in (errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS):
                raise

        # Removable drives may not support hard links. Clean up only if we
        # successfully opened a new file, including when closing it fails.
        with open(staged, "rb") as src:
            dst = open(path, "xb")
            try:
                with dst:
                    shutil.copyfileobj(src, dst)
            except OSError:
                path.unlink(missing_ok=True)
                raise

    def _convert_photo(self, input_path, output_path, target_format):
        from PIL import Image, ImageOps

        with Image.open(input_path) as original:
            img = ImageOps.exif_transpose(original)
            fmt = "JPEG" if target_format == "jpg" else target_format.upper()
            if "A" in img.getbands() or "transparency" in img.info:
                img = img.convert("RGBA")
                if fmt in ("JPEG", "BMP"):
                    background = Image.new("RGB", img.size, "white")
                    background.paste(img, mask=img.getchannel("A"))
                    img = background
            elif img.mode not in ("RGB", "L"):
                img = img.convert("RGB")

            options = {"compression": "tiff_deflate"} if fmt == "TIFF" else {}
            img.save(output_path, format=fmt, **options)

    def _convert_video(self, input_path, output_path, target_format, progress_callback=None):
        import ffmpeg

        duration = 0
        if progress_callback:
            probe = ffmpeg.probe(input_path)
            for info in [probe.get("format", {}), *probe.get("streams", [])]:
                try:
                    duration = float(info.get("duration", 0))
                except (TypeError, ValueError):
                    continue
                if duration > 0:
                    break

        stream = ffmpeg.input(input_path)
        if target_format == "mkv":
            stream = ffmpeg.output(stream, output_path, vcodec="libx264", acodec="libvorbis")
        else:
            stream = ffmpeg.output(stream, output_path, format=target_format)

        stream = stream.overwrite_output().global_args(
            "-progress", "pipe:1", "-nostats", "-v", "error"
        )
        with subprocess.Popen(
            ffmpeg.compile(stream),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        ) as process:
            last_error = ""
            for line in process.stdout:
                key, _, value = line.strip().partition("=")
                if key == "out_time_us" and duration > 0 and value.isdigit():
                    progress_callback(min(int(value) / 1_000_000 / duration, 0.99))
                elif "=" not in line and line.strip():
                    last_error = line.strip()
            if process.wait():
                raise RuntimeError(last_error or f"FFmpeg exited with code {process.returncode}")

    def _convert_vector(self, input_path, output_path, target_format):
        _ = self.translate
        if not shutil.which("inkscape"):
            raise RuntimeError(
                _("Inkscape is required for vector conversions but is not installed.")
            )
        subprocess.run(["inkscape", input_path, f"--export-filename={output_path}"], check=True)

    def _convert_audio(self, input_path, output_path, target_format):
        import ffmpeg

        options = (
            {"acodec": "aac", "format": "adts"}
            if target_format == "aac"
            else {"format": target_format}
        )
        stream = ffmpeg.input(input_path).output(output_path, **options)
        stream.overwrite_output().global_args("-v", "error").run()

    def _convert_document(self, input_path, output_path, target_format):
        _ = self.translate
        source = self.get_current_format(input_path)
        if target_format == "pdf":
            self._export_pdf(input_path, output_path)
            return
        if source == "pdf" and target_format == "docx":
            from pdf2docx import Converter

            converter = Converter(input_path)
            try:
                converter.convert(output_path)
            finally:
                converter.close()
            return

        if source == "docx":
            import docx

            document = docx.Document(input_path)
            if target_format == "odt":
                self._docx_to_odt(document, output_path)
                return
            text = "".join(p.text + "\n" for p in document.paragraphs)
        elif source == "odt":
            from odf import teletype
            from odf.opendocument import load
            from odf.text import P

            document = load(input_path)
            text = "".join(teletype.extractText(p) + "\n" for p in document.getElementsByType(P))
        elif source == "pdf":
            from PyPDF2 import PdfReader

            with open(input_path, "rb") as pdf:
                text = "\n".join(page.extract_text() or "" for page in PdfReader(pdf).pages)
        elif source == "rtf":
            from striprtf.striprtf import rtf_to_text

            text = rtf_to_text(Path(input_path).read_text(encoding="utf-8"))
            # striprtf can return a pair of surrogates for one non-BMP character.
            text = text.encode("utf-16le", errors="surrogatepass").decode("utf-16le")
        elif source == "txt":
            text = Path(input_path).read_text(encoding="utf-8-sig")
        else:
            raise ValueError(
                _("Unsupported document conversion: {} to {}").format(source, target_format)
            )

        if target_format == "txt":
            Path(output_path).write_text(text, encoding="utf-8")
        elif target_format == "docx":
            import docx

            doc = docx.Document()
            for line in text.splitlines():
                doc.add_paragraph(line)
            doc.save(output_path)
        elif target_format == "odt":
            from odf import teletype
            from odf.opendocument import OpenDocumentText
            from odf.text import P

            doc = OpenDocumentText()
            for line in text.splitlines():
                paragraph = P()
                teletype.addTextToElement(paragraph, line)
                doc.text.addElement(paragraph)
            doc.save(output_path)
        elif target_format == "rtf":
            # RTF Unicode escapes are signed UTF-16 code units.
            import struct

            escapes = {"\\": r"\\", "{": r"\{", "}": r"\}", "\n": "\\par\n", "\t": "\\tab "}
            with open(output_path, "w", encoding="ascii") as rtf:
                rtf.write("{\\rtf1\\ansi\\uc1\n")
                for (code,) in struct.iter_unpack("<h", text.encode("utf-16le")):
                    if 0 <= code < 128:
                        char = chr(code)
                        rtf.write(escapes.get(char, char))
                    else:
                        rtf.write(f"\\u{code}?")
                rtf.write("}")
        else:
            raise ValueError(
                _("Unsupported document conversion: {} to {}").format(source, target_format)
            )

    def _export_pdf(self, input_path, output_path):
        _ = self.translate
        if not shutil.which("libreoffice"):
            raise RuntimeError(_("Install LibreOffice Writer to export documents as PDF."))

        # Use a separate profile so an open desktop session cannot intercept the job.
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            command = [
                "libreoffice",
                f"-env:UserInstallation={(directory / 'profile').as_uri()}",
                "--headless",
                "--convert-to",
                "pdf:writer_pdf_Export",
                "--outdir",
                work,
            ]
            if Path(input_path).suffix.lower() == ".txt":
                command.append("--infilter=Text (encoded):UTF8")
            process = subprocess.run(
                [*command, os.path.abspath(input_path)],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=120,
            )
            exported = directory / Path(input_path).with_suffix(".pdf").name
            if process.returncode or not exported.is_file():
                raise RuntimeError(process.stderr.strip() or _("The converter produced no output."))
            shutil.move(str(exported), output_path)

    @staticmethod
    def _docx_to_odt(document, output_path):
        from odf import teletype
        from odf.opendocument import OpenDocumentText
        from odf.style import Style, TextProperties
        from odf.text import P, Span

        odt = OpenDocumentText()
        styles = {}
        for paragraph in document.paragraphs:
            element = P()
            for run in paragraph.runs:
                key = (bool(run.bold), bool(run.italic))
                if key not in styles:
                    style = Style(name=f"Text{len(styles)}", family="text")
                    style.addElement(
                        TextProperties(
                            fontweight="bold" if run.bold else "normal",
                            fontstyle="italic" if run.italic else "normal",
                        )
                    )
                    odt.automaticstyles.addElement(style)
                    styles[key] = style
                span = Span(stylename=styles[key])
                teletype.addTextToElement(span, run.text)
                element.addElement(span)
            odt.text.addElement(element)
        odt.save(output_path)

    def _convert_archive(self, input_path, output_path, target_format):
        _ = self.translate
        source = self.get_current_format(input_path)
        input_path = os.path.abspath(input_path)
        output_path = os.path.abspath(output_path)
        tar_modes = {"tar": "w", "tar.gz": "w:gz", "tar.bz2": "w:bz2", "tar.xz": "w:xz"}

        with tempfile.TemporaryDirectory(dir=os.path.dirname(output_path)) as work:
            if source in tar_modes:
                with tarfile.open(input_path, "r:*") as archive:
                    for member in archive:
                        path = Path(member.name)
                        if (
                            path.is_absolute()
                            or ".." in path.parts
                            or not (member.isfile() or member.isdir())
                        ):
                            raise ValueError(_("Unsupported archive entry: {}").format(member.name))
                    archive.extractall(work, filter="data")
            elif source == "zip":
                with zipfile.ZipFile(input_path) as archive:
                    for name in archive.namelist():
                        path = Path(name)
                        if path.is_absolute() or ".." in path.parts:
                            raise ValueError(_("Unsupported archive entry: {}").format(name))
                    archive.extractall(work)
            elif source == "rar":
                subprocess.run(["unrar", "x", "-p-", input_path, work + os.sep], check=True)
            elif source == "7z":
                subprocess.run(
                    ["7z", "x", input_path, f"-o{work}"], check=True, stdin=subprocess.DEVNULL
                )
            else:
                raise ValueError(_("Unsupported input archive format: {}").format(source))

            for entry in Path(work).rglob("*"):
                if entry.is_symlink() or not (entry.is_file() or entry.is_dir()):
                    raise ValueError(_("Unsupported archive entry: {}").format(entry.name))

            if target_format == "zip":
                with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as archive:
                    for entry in Path(work).rglob("*"):
                        archive.write(entry, entry.relative_to(work))
            elif target_format in tar_modes:
                with tarfile.open(output_path, tar_modes[target_format]) as archive:
                    for entry in Path(work).iterdir():
                        archive.add(entry, arcname=entry.name)
            elif target_format == "rar":
                subprocess.run(["rar", "a", "-r", output_path, "*"], cwd=work, check=True)
            elif target_format == "7z":
                subprocess.run(["7z", "a", output_path, "."], cwd=work, check=True)
            else:
                raise ValueError(_("Unsupported output archive format: {}").format(target_format))

    def _convert_ebook(self, input_path, output_path, target_format):
        _ = self.translate
        try:
            subprocess.run(["ebook-convert", input_path, output_path], check=True)
        except subprocess.CalledProcessError as error:
            raise RuntimeError(
                _("Failed to convert ebook from {input_path} to {output_path}").format(
                    input_path=input_path, output_path=output_path
                )
            ) from error
