from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup

from application.action_ids import ActionId
from ui.i18n import LANGUAGE_NAMES_EN, SUPPORTED_APP_LANGUAGES
from ui.shell.action_catalog import action_meta
from ui.texts import UI


def build_main_menu(window) -> None:
    mb = window._menubar
    mb.clear()
    window._actions.clear()

    _build_file_menu(window, mb)
    _build_edit_menu(window, mb)
    _build_page_menu(window, mb)
    _build_compose_menu(window, mb)
    _build_view_menu(window, mb)
    _build_language_menu(window, mb)
    _build_calc_menu(window, mb)
    _build_print_menu(window, mb)


def _add_action(
    window, menu, action_id: str, text: str, slot, shortcut: str | None = None
):
    meta = action_meta(action_id)
    label = meta.get("text", text)
    key = shortcut or meta.get("shortcut")
    return window._add_action(menu, label, slot, key, action_id=action_id)


def _build_file_menu(window, mb) -> None:
    fm = mb.addMenu(UI.MENU_FILE)
    _add_action(window, fm, ActionId.NEW, UI.ACT_NEW, window._new, "Ctrl+N")
    _add_action(window, fm, ActionId.OPEN, UI.ACT_OPEN, window._open, "Ctrl+O")
    _add_action(
        window, fm, ActionId.OPEN_IN_NEW_TAB, "새 탭에서 열기", window._open_in_new_tab
    )
    fm.addSeparator()
    _add_action(window, fm, ActionId.SAVE, UI.ACT_SAVE, window._save, "Ctrl+S")
    _add_action(
        window, fm, ActionId.SAVE_AS, UI.ACT_SAVE_AS, window._save_as, "Ctrl+Shift+S"
    )
    fm.addSeparator()

    conv = fm.addMenu(UI.MENU_EXPORT)
    _add_action(
        window,
        conv,
        ActionId.EXPORT_OCR_DOCX,
        UI.EXPORT_OCR_DOCX,
        window._export_ocr_docx,
    )
    _add_action(window, conv, ActionId.EXPORT_MD, UI.EXPORT_MD, window._export_md)
    _add_action(
        window,
        conv,
        ActionId.EXPORT_MD_TABLES,
        UI.EXPORT_MD_TABLES,
        window._export_md_with_tables,
    )
    _add_action(
        window,
        conv,
        ActionId.EXPORT_IMAGE_PDF,
        UI.EXPORT_IMAGE_PDF,
        window._img_to_pdf,
    )
    _add_action(
        window, conv, ActionId.EXPORT_IMAGE, UI.EXPORT_IMAGE, window._export_image
    )
    _add_action(
        window,
        conv,
        ActionId.EXPORT_FLATTENED_IMAGE_PDF,
        UI.EXPORT_FLATTENED,
        window._export_flattened_image_pdf,
    )

    util = fm.addMenu(UI.MENU_PDF_UTIL)
    _add_action(
        window, util, ActionId.PDF_COMPRESS, UI.UTIL_COMPRESS, window._compress_pdf
    )
    _add_action(
        window,
        util,
        ActionId.PDF_IMAGE_MERGE,
        UI.UTIL_IMAGE_MERGE,
        window._image_pdf_merge,
    )
    _add_action(
        window,
        util,
        ActionId.PDF_SPLIT_BY_SIZE,
        UI.UTIL_SPLIT_BY_SIZE,
        window._split_by_size,
    )

    fm.addSeparator()
    _add_action(
        window, fm, ActionId.EXIT, UI.ACT_EXIT, window._request_app_close, "Ctrl+Q"
    )


def _build_edit_menu(window, mb) -> None:
    em = mb.addMenu(UI.MENU_EDIT)
    _add_action(window, em, ActionId.UNDO, UI.ACT_UNDO, window._undo, "Ctrl+Z")
    em.addSeparator()
    _add_action(window, em, ActionId.FIND, UI.ACT_FIND, window._open_find_bar, "Ctrl+F")
    _add_action(
        window,
        em,
        ActionId.TEXT_EDITOR,
        UI.ACT_TEXT_EDITOR,
        window._open_text_editor,
        "Ctrl+T",
    )
    _add_action(
        window,
        em,
        ActionId.TEXT_REPLACE,
        UI.ACT_TEXT_REPLACE,
        window._text_replace,
        "Ctrl+H",
    )
    em.addSeparator()
    _add_action(
        window,
        em,
        ActionId.DICTIONARY,
        UI.ACT_DICT,
        lambda: window._open_dict_window(),
        "Ctrl+D",
    )
    _add_action(
        window, em, ActionId.PREFERENCES, UI.ACT_PREFS, window._open_preferences
    )


def _build_page_menu(window, mb) -> None:
    pm = mb.addMenu(UI.MENU_PAGE)
    _add_action(
        window,
        pm,
        ActionId.INSERT_BLANK_PAGE,
        UI.ACT_INSERT_BLANK,
        window._insert_blank,
    )
    _add_action(
        window,
        pm,
        ActionId.INSERT_IMAGE_PAGE,
        UI.ACT_INSERT_IMAGE_PAGE,
        window._insert_img_page,
    )
    _add_action(
        window, pm, ActionId.DELETE_PAGE, UI.ACT_DELETE_PAGE, window._delete_page
    )
    _add_action(window, pm, ActionId.CROP_PAGE, UI.ACT_CROP_PAGE, window._crop_page)
    pm.addSeparator()
    _add_action(window, pm, ActionId.ROTATE_CW, UI.ACT_ROTATE_CW, window._rotate_cw)
    _add_action(window, pm, ActionId.ROTATE_CCW, UI.ACT_ROTATE_CCW, window._rotate_ccw)
    pm.addSeparator()
    _add_action(window, pm, ActionId.SPLIT_PDF, UI.ACT_SPLIT_PDF, window._split_pdf)
    _add_action(window, pm, ActionId.MERGE_PDF, UI.ACT_MERGE_PDF, window._merge_pdf)


def _build_compose_menu(window, mb) -> None:
    cm = mb.addMenu(UI.MENU_COMPOSE)
    _add_action(window, cm, ActionId.WATERMARK, UI.ACT_WATERMARK, window._add_watermark)
    _add_action(
        window, cm, ActionId.HEADER_FOOTER, UI.ACT_HEADER_FOOTER, window._header_footer
    )


def _build_view_menu(window, mb) -> None:
    vm = mb.addMenu(UI.MENU_VIEW)
    _add_action(
        window,
        vm,
        ActionId.VIEW_OCR,
        UI.ACT_OCR_PANEL,
        window._toggle_ocr,
        "Ctrl+Shift+O",
    )
    _add_action(
        window,
        vm,
        ActionId.VIEW_TEXT_TRANSLATE,
        UI.MENU_TEXT_TRANSLATE,
        window._open_text_trans_window,
        "Ctrl+Shift+T",
    )
    _add_action(
        window,
        vm,
        ActionId.VIEW_OLLAMA,
        UI.MENU_OLLAMA,
        window._open_ollama_window,
        "Ctrl+Shift+A",
    )
    _add_action(
        window,
        vm,
        ActionId.VIEW_PDF_TRANSLATE,
        UI.MENU_PDF_TRANSLATE,
        window._toggle_trans_panel,
        "Ctrl+Shift+L",
    )
    _add_action(
        window,
        vm,
        ActionId.VIEW_SNAPSHOT,
        UI.ACT_SNAPSHOT_PANEL,
        window._toggle_snapshot_panel,
        "Ctrl+Shift+C",
    )
    _add_action(
        window,
        vm,
        ActionId.VIEW_NOTES,
        UI.ACT_NOTE_PANEL,
        window._show_note_panel,
        "Ctrl+Shift+M",
    )
    _add_action(
        window,
        vm,
        ActionId.VIEW_BOOK,
        UI.ACT_BOOK_VIEW,
        window._toggle_book_view,
        "Ctrl+Shift+B",
    )
    vm.addSeparator()
    _add_action(window, vm, ActionId.VIEW_NEW_TAB, UI.ACT_NEW_TAB, window._new_tab)
    window._close_tab_action = _add_action(
        window,
        vm,
        ActionId.VIEW_CLOSE_TAB,
        UI.ACT_CLOSE_TAB,
        lambda: window._close_tab(window._tab_widget.currentIndex()),
        "Ctrl+W",
    )
    window._close_tab_action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)

    act = QAction(UI.MENU_TAB_BAR, window)
    act.setCheckable(True)
    act.setChecked(getattr(window._settings, "tabs_enabled", True))
    act.triggered.connect(window._toggle_tab_bar)
    vm.addAction(act)
    window._tab_toggle_action = act
    window._actions[ActionId.VIEW_TOGGLE_TAB_BAR] = act

    vm.addSeparator()
    _add_action(
        window,
        vm,
        ActionId.VIEW_FIT_PAGE,
        UI.ACT_FIT_PAGE,
        lambda: window._canvas.fit_page(),
        "Ctrl+0",
    )
    _add_action(
        window,
        vm,
        ActionId.VIEW_FIT_WIDTH,
        UI.ACT_FIT_WIDTH,
        window._fit_width,
        "Ctrl+Shift+W",
    )
    _add_action(
        window,
        vm,
        ActionId.VIEW_ACTUAL_SIZE,
        UI.ACT_ACTUAL_SIZE,
        window._actual_size,
        "Ctrl+1",
    )


def _build_language_menu(window, mb) -> None:
    lm = mb.addMenu(UI.MENU_LANGUAGE)
    group = QActionGroup(window)
    group.setExclusive(True)
    window._language_actions = {}
    current = getattr(window._settings, "ui_language", "ko")
    for lang in SUPPORTED_APP_LANGUAGES:
        act = QAction(LANGUAGE_NAMES_EN[lang], window)
        act.setCheckable(True)
        act.setChecked(current == lang)
        act.triggered.connect(
            lambda checked=False, code=lang: window._set_ui_language(code)
        )
        group.addAction(act)
        lm.addAction(act)
        window._language_actions[lang] = act


def _build_calc_menu(window, mb) -> None:
    calc_m = mb.addMenu(UI.MENU_CALC)
    _add_action(
        window,
        calc_m,
        ActionId.CALC_NORMAL,
        UI.ACT_CALC_NORMAL,
        lambda: window._open_calculator(0),
    )
    _add_action(
        window,
        calc_m,
        ActionId.CALC_ENGINEERING,
        UI.ACT_CALC_ENGINEERING,
        lambda: window._open_calculator(1),
    )
    _add_action(
        window,
        calc_m,
        ActionId.CALC_UNIT,
        UI.ACT_CALC_UNIT,
        lambda: window._open_calculator(2),
    )
    _add_action(
        window,
        calc_m,
        ActionId.CALC_DATE,
        UI.ACT_CALC_DATE,
        lambda: window._open_calculator(3),
    )
    calc_m.addSeparator()

    lm = calc_m.addMenu(UI.MENU_LAW_CALC)
    _add_action(
        window,
        lm,
        ActionId.CALC_DELAY,
        UI.ACT_CALC_DELAY,
        lambda: window._open_calculator(4, 0),
    )
    _add_action(
        window,
        lm,
        ActionId.CALC_STAMP,
        UI.ACT_CALC_STAMP,
        lambda: window._open_calculator(4, 1),
    )
    _add_action(
        window,
        lm,
        ActionId.CALC_RATIO,
        UI.ACT_CALC_RATIO,
        lambda: window._open_calculator(4, 2),
    )
    _add_action(
        window,
        lm,
        ActionId.CALC_AGE,
        UI.ACT_CALC_AGE,
        lambda: window._open_calculator(4, 3),
    )
    _add_action(
        window,
        lm,
        ActionId.CALC_RETIRE,
        UI.ACT_CALC_RETIRE,
        lambda: window._open_calculator(4, 4),
    )
    _add_action(
        window,
        lm,
        ActionId.CALC_LAWSUIT,
        UI.ACT_CALC_LAWSUIT,
        lambda: window._open_calculator(4, 5),
    )
    _add_action(
        window,
        lm,
        ActionId.CALC_INTEREST,
        UI.ACT_CALC_INTEREST,
        lambda: window._open_calculator(4, 6),
    )
    _add_action(
        window,
        lm,
        ActionId.CALC_SALARY,
        UI.ACT_CALC_SALARY,
        lambda: window._open_calculator(4, 7),
    )
    _add_action(
        window,
        lm,
        ActionId.CALC_INHERIT,
        UI.ACT_CALC_INHERIT,
        lambda: window._open_calculator(4, 8),
    )

    calc_m.addSeparator()
    _add_action(
        window,
        calc_m,
        ActionId.CALC_OPEN,
        UI.ACT_CALC_OPEN,
        lambda: window._open_calculator(0),
        "Ctrl+Shift+K",
    )


def _build_print_menu(window, mb) -> None:
    print_m = mb.addMenu(UI.MENU_PRINT)
    _add_action(
        window, print_m, ActionId.PRINT, UI.ACT_PRINT, window._print_windows, "Ctrl+P"
    )
