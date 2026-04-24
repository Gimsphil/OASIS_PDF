# Language update notes

Implemented language selection foundation for `OASIS PDF`.

## Completed

- Added a dedicated `Language` menu shown in English only.
- Added English-only language options:
  - `Korean`
  - `Chinese`
  - `English`
  - `Indonesian`
- Added shell-level UI translation support for:
  - main menus
  - toolbar group labels
  - key toolbar buttons
  - dock titles
  - untitled tab label
  - status-ready message
- Switched translation direction persistence from localized labels to stable IDs like `en_to_ko`.
- Expanded translation pairs to include Korean, Chinese, English, and Indonesian.

## Updated files

- `_internal/ui/i18n.py`
- `_internal/ui/texts.py`
- `_internal/ui/shell/action_catalog.py`
- `_internal/ui/shell/menu_builder.py`
- `_internal/ui/shell/toolbar_builder.py`
- `_internal/ui/main_window.py`
- `_internal/utils/settings.py`
- `_internal/utils/translator.py`
- `_internal/workers/pdf2zh_worker.py`
- `_internal/ui/text_translate_panel.py`
- `_internal/ui/translate_panel.py`
- `_internal/ui/reflow_read_view.py`

## Remaining work

- Many deeper dialogs, tool popups, and feature-specific messages are still hardcoded in Korean.
- Full application-wide localization will require incremental migration of dialog labels and status strings into `ui/i18n.py`.
- Language switching currently focuses on the app shell and translation-direction UI first.
