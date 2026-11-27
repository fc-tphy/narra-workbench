# Project-local Python dependencies

This directory ships the pure-Python packages needed to read uploaded PDF samples:

- pypdf 6.21.4 (BSD-3-Clause)
- typing_extensions 4.16.0 (PSF-2.0)

The distributions retain their license files under each `*.dist-info/licenses/` directory.
Python 3.9+ is supported. `novel_app/documents.py` loads this directory directly;
no global installation or network access is required to start the app.
The exact versions are pinned in `requirements.txt`. Keep this directory when
copying the project to another computer. Do not remove the license metadata.
