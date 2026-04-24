# OASIS PDF recovery notes

This folder is a reconstructed project based on the packaged `PDFEditor V2.0` distribution.

## What was recovered

- Original application bundle copied into this folder
- Branding updated to `OASIS PDF`
- Recovered Python launcher added: `main.py`
- Convenience launcher added: `run_oasis_pdf.bat`
- Inferred dependency list added: `requirements-recovered.txt`

## Important limits

- The original build scripts and original entrypoint were not present in the packaged bundle.
- The included binary extensions inside `_internal` are bundled for Python 3.11, so the recovered source launcher should be run with Python 3.11.
- Some advanced features also depend on external tools at runtime: Tesseract, Java 11+, LibreOffice, Ollama, and optionally Hancom Office.

## Recommended ways to run

1. Double-click `OASIS PDF.exe` for the copied packaged application.
2. Or install Python 3.11 and run `run_oasis_pdf.bat`.

## Main recovered entrypoint

- `main.py`

## Main app window

- `_internal/ui/main_window.py`
