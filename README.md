<div align="center">
  <img src="./icons/hicolor/128x128/apps/files-converter.png" width="100px" />
  <h1>Files Converter</h1>
  <p>Convert files and folders on Linux from a GTK window or the Nautilus context menu.</p>
</div>

## Master branch status

[![Scanning and test](https://github.com/zaraford/files-converter/actions/workflows/ci.yml/badge.svg)](https://github.com/zaraford/files-converter/actions/workflows/ci.yml)


## Converting files

1. Drop local files or folders into the window, or use **Add files** and **Open folder**. Folders are scanned recursively.
2. Choose a format on each row. When multiple files share a target format, **Convert all to…** applies it to the whole list.
3. Choose where to save the results using the location at the bottom of the window. **Same as input** saves each result beside its original.
4. Click **Convert**. The saved name appears under each source file. Hover over it for the full path.

The app keeps existing files and adds a number when needed, such as `photo (1).jpg`. **Stop after current file** finishes the active conversion and skips the remaining files. Failed files stay in the list even if automatic removal is enabled.

## Supported formats

Photos: jpg, jpeg, png, gif, bmp, tiff, webp

Videos: mp4, avi, mov, mkv, webm

Vectors: svg, eps

Audio: mp3, wav, ogg, flac, aac

Documents: pdf, docx, txt, rtf, odt

Archives: zip, tar, tar.gz, tar.xz, tar.bz2, rar, 7z

Ebooks: epub, mobi, azw3, fb2, txt, rtf, pdf

## Screenshot
<div align="center">
  <img src="docs/window.png" alt="Files Converter with a batch of images ready to convert"/>
</div>

## Installation instructions
### Run from source on Ubuntu or Debian

Use an up-to-date Python 3.10 or newer. Install GTK and the build dependencies before installing the Python packages.

```sh
sudo apt-get update
sudo apt-get install python3-venv python3-dev libcairo2-dev pkg-config libgirepository1.0-dev gir1.2-gtk-3.0
git clone https://github.com/zaraford/files-converter.git
cd files-converter
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
PYTHONPATH=src .venv/bin/python -m files_converter
```

Install the external tools for the formats you use. LibreOffice Writer handles document export to PDF, Calibre handles ebooks, FFmpeg handles audio and video, and Inkscape handles vectors. RAR and 7z require the corresponding command-line tools.

```sh
sudo apt-get install libreoffice-writer calibre ffmpeg inkscape rar unrar p7zip-full
```

For the full test suite, install all the tools above plus `xvfb` and `xauth`. Run `xvfb-run -a .venv/bin/python -m unittest discover -v tests` from the repository root.

### Ubuntu/Debian packages

#### Install from `.deb` Package
To install Files Converter using the pre-built .deb package:
```
sudo dpkg -i files-converter_0.2.0-1_all.deb
sudo apt-get install -f
```
This will install any missing dependencies and complete the installation.
#### Build from Source
If you prefer to build and install the package from source, follow these steps:

1. Build the package:
```
dpkg-buildpackage -us -uc -b
```
2. Install the generated `.deb` file:
```
sudo dpkg -i ../files-converter_0.2.0-1_all.deb
sudo apt-get install -f
```
#### Uninstallation
You can remove Files Converter using:
```
sudo dpkg -r files-converter
```
To also remove configuration files:
```
sudo dpkg --purge files-converter
```
<!--
### Fedora/CentOS/RHEL
#### Install from `.rpm` Package
Install from `.rpm` package:
```
sudo rpm -i files-converter-0.1.2-2.noarch.rpm
```
#### Uninstallation
To remove the package:
```
sudo rpm -e files-converter
```
-->
### Flatpak (Coming Soon)
Files Converter will soon be available on Flathub, making installation easy across multiple Linux distributions. Stay tuned for updates.


## Donations
Do you like the utility? Would you like to support its development? Feel free to donate.
<div>
  <a href='https://ko-fi.com/K3K1114UAG' target='_blank'><img height='36' style='border:0px;height:36px;' src='https://storage.ko-fi.com/cdn/kofi2.png?v=3' border='0' alt='Buy Me a Coffee at ko-fi.com' /></a>
</div> 

## License
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
