# OASIS PDF rebuild blueprint

## Goal

Rebuild OASIS PDF around a clearer structure so menu changes, manual updates, and UI refactors can be done safely without keeping all logic inside one oversized window class.

## Current problems

- `D:\OASIS PDF\_internal\ui\main_window.py` is the main bottleneck.
- Menus, toolbars, document lifecycle, panel wiring, OCR/AI launchers, and tab state are too tightly coupled.
- `D:\OASIS PDF\_internal\ui\toolbar.py` directly owns too much tool-specific behavior.
- Labels are split between `D:\OASIS PDF\_internal\ui\texts.py` and many hardcoded strings.
- Dialogs mix UI, feature logic, and file workflow logic.
- Settings and feature state are spread across multiple modules.

## Rebuild target structure

```text
_internal/
  application/
    action_ids.py
    action_registry.py
    command_router.py

  services/
    document_service.py
    export_service.py
    ocr_service.py
    translation_service.py
    ai_service.py
    settings_service.py
    snapshot_service.py
    dictionary_service.py

  state/
    app_state.py
    document_context.py
    panel_state.py
    tool_state.py

  ui/
    shell/
      main_window.py
      menu_builder.py
      toolbar_builder.py
      dock_manager.py

    workspace/
      tab_manager.py
      navigation_controller.py
      mode_manager.py
      search_controller.py

    panels/
      thumbnail_panel.py
      ocr_panel.py
      translate_panel.py
      clipboard_panel.py
      note_panel.py
      find_bar.py

    windows/
      dict_window.py
      text_translate_window.py
      ollama_window.py

    annotate/
      annot_toolbar.py
      tool_registry.py
      tool_option_menus.py
      preset_manager.py

    dialogs/
      document/
      text/
      app/
      review/
```

## Responsibility split

### 1. Shell
- `ui/shell/main_window.py`
- Window composition only
- No business logic
- Uses action registry, tab manager, dock manager

### 2. Workspace
- Per-tab document context
- Owns `doc`, `renderer`, `canvas`, `thumbs`, path, dirty state
- Panels bind to context object, not raw `MainWindow` fields

### 3. Application actions
- One action definition reused by menu, toolbar, shortcuts, context menus
- Prevents duplicate wiring and label drift

### 4. Services
- OCR, export, AI, translation, document conversion separated from widgets
- Dialogs and panels call services instead of implementing workflows inline

### 5. Annotation layer
- Tool registry declares available tools
- Toolbar renders tools from metadata
- Tool options move to dedicated menu/presenter helpers

## New menu taxonomy

### File
- New
- Open
- Open Recent
- Open in New Tab
- Save
- Save As
- Export
- Print
- Close Tab
- Exit

### Edit
- Undo
- Find
- Replace Text
- Edit Text Blocks
- Preferences

### Document
- Merge
- Split
- Split by Size
- Compress
- Watermark
- Header / Footer
- Image to PDF
- Export Images

### Pages
- Insert Blank Page
- Insert Image Page
- Delete Page
- Crop Page
- Rotate Page
- Reorder Pages

### Annotate
- Select
- Highlight
- Underline
- Strikeout
- Pencil
- Line / Arrow
- Shapes
- Text
- Note
- Stamp
- Image
- Blur / Masking

### View
- Panels
- Zoom
- Layout
- Tabs
- Reading Mode

### AI / OCR
- OCR Extract
- Text Translate
- PDF Translate
- Ollama Analysis

### Tools
- Dictionary
- Calculator
- Legal Calculator

## New toolbar taxonomy

### Primary toolbar
- Open / Save
- Undo
- Prev / Page / Next
- Zoom / Fit / Layout
- OCR
- Translate
- AI
- Panels

### Annotation toolbar
- Select
- Markup group
- Draw group
- Shapes
- Text / Note
- Stamp / Image
- Privacy tools

## OASIS toolbar grouping rollout

The rebuilt secondary toolbar should move away from the mixed legacy order and use visible task groups:

- Document: apply pending changes, discard pending changes
- Review: snapshot panel, screen capture, region capture, note list, dictionary
- AI: translate, OCR, AI analysis
- View: book mode, layout mode selector
- Navigation: previous page, next page, page input, go button

Use short labels and keep the emphasis on task clarity over novelty.

## Manual/document rewrite target

Create manual sections to match the new menu taxonomy instead of old implementation order.

Recommended new manual structure:

1. Installation and launch
2. Opening and saving files
3. Document tools
4. Page tools
5. Annotation tools
6. Text editing
7. OCR and translation
8. AI features
9. Snapshot and clipboard tools
10. Settings and preferences
11. Calculators and utilities
12. Recovery and troubleshooting

## Actual file migration order

### Phase 1 - foundation
- split `D:\OASIS PDF\_internal\ui\main_window.py`
- create `application/action_registry.py`
- create `state/document_context.py`
- create `ui/workspace/tab_manager.py`

### Phase 2 - menu and toolbar rebuild
- move `_build_menu()` into `ui/shell/menu_builder.py`
- move toolbar creation into `ui/shell/toolbar_builder.py`
- convert actions to metadata-driven registration

### Phase 3 - panel decoupling
- bind OCR, translate, note, clipboard, and find panels to `DocumentContext`
- remove direct field retargeting where possible

### Phase 4 - annotation refactor
- move tool definitions out of `D:\OASIS PDF\_internal\ui\toolbar.py`
- build registry-based annotation tool system

### Phase 5 - dialog cleanup
- move document dialogs into `ui/dialogs/document/`
- move text dialogs into `ui/dialogs/text/`
- move preferences/setup dialogs into `ui/dialogs/app/`

### Phase 6 - manual rewrite
- update `D:\OASIS PDF\사용설명서.md`
- align terms, buttons, shortcuts, and screenshots with rebuilt UI

## Language system rule

- Add a dedicated `Language` menu label that is always shown in English.
- Language choices must always appear as English names only:
  - `Korean`
  - `Chinese`
  - `English`
  - `Indonesian`
- UI shell text should switch with the selected language.
- Translation target lists should use the same four supported languages.
- Internal translation logic should store language pair IDs, not localized labels.

## Priority files for immediate work

1. `D:\OASIS PDF\_internal\ui\main_window.py`
2. `D:\OASIS PDF\_internal\ui\toolbar.py`
3. `D:\OASIS PDF\_internal\ui\texts.py`
4. `D:\OASIS PDF\_internal\utils\settings.py`
5. `D:\OASIS PDF\사용설명서.md`

## Rebuild rules

- Keep one source of truth for action labels and shortcuts.
- Keep one source of truth for settings persistence.
- Panels must never depend on a specific `MainWindow` implementation.
- Services must contain feature workflows; widgets should only collect input and render output.
- New UI labels should be plain, consistent, and less emoji-heavy.

## Immediate next implementation step

Start by extracting action definitions and menu creation from `D:\OASIS PDF\_internal\ui\main_window.py` before changing button layout or rewriting the manual.
