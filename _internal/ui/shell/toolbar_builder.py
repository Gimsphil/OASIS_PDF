from __future__ import annotations

from PySide6.QtCore import QRect, QTimer, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QToolBar,
    QWidget,
)

from application.action_ids import ActionId
from ui.i18n import tr, view_mode_id, view_mode_items
from ui.shell.action_catalog import action_meta
from ui.glass_button import GlassButton
from ui.texts import UI


def _configure_button(
    button, action_id: str, *, text: str | None = None, tooltip: str | None = None
):
    meta = action_meta(action_id)
    if text is None and hasattr(button, "setText") and meta.get("text"):
        button.setText(meta["text"])
    elif text is not None and hasattr(button, "setText"):
        button.setText(text)
    if tooltip is not None:
        button.setToolTip(tooltip)
    elif meta.get("text"):
        shortcut = meta.get("shortcut")
        button.setToolTip(f"{meta['text']} ({shortcut})" if shortcut else meta["text"])


def build_view_toolbar(window) -> None:
    vbar = QToolBar(UI.VIEW_TOOLBAR)
    vbar.setObjectName("view_toolbar")
    vbar.setMovable(False)
    vbar.setFloatable(False)

    window._save_corner_btn = GlassButton("PDF 저장")
    _configure_button(
        window._save_corner_btn,
        ActionId.SAVE,
        text="PDF 저장",
        tooltip="현재 문서를 PDF로 저장 (Ctrl+S)",
    )
    window._save_corner_btn.setMinimumWidth(76)
    window._save_corner_btn.clicked.connect(window._save)
    vbar.addWidget(window._save_corner_btn)

    vbar.addSeparator()

    window._ocr_corner_btn = GlassButton(UI.BTN_OCR)
    _configure_button(
        window._ocr_corner_btn, ActionId.VIEW_OCR, text=UI.BTN_OCR, tooltip=UI.TIP_OCR
    )
    window._ocr_corner_btn.setCheckable(True)
    window._ocr_corner_btn.setMinimumWidth(60)
    window._ocr_corner_btn.clicked.connect(window._toggle_ocr_btn)
    vbar.addWidget(window._ocr_corner_btn)

    window._view_toolbar = vbar
    window._view_toolbar.setWindowTitle(tr("toolbar.view"))
    window.addToolBar(Qt.ToolBarArea.TopToolBarArea, vbar)
    window._glass_buttons = [window._save_corner_btn, window._ocr_corner_btn]
    QTimer.singleShot(0, window._refresh_glass_backdrop_cache)


def refresh_glass_backdrop_cache(window) -> None:
    if not hasattr(window, "_glass_buttons") or not hasattr(window, "_view_toolbar"):
        return
    toolbar = window._view_toolbar
    try:
        toolbar_rect = toolbar.rect()
        if toolbar_rect.isEmpty():
            return
        shot = toolbar.grab(toolbar_rect)
        if shot.isNull():
            return
        img = shot.toImage()
        sw = max(16, img.width() // 5)
        sh = max(16, img.height() // 5)
        blur = img.scaled(
            sw,
            sh,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        blur = blur.scaled(
            img.width(),
            img.height(),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        px = QPixmap.fromImage(blur)
        for btn in window._glass_buttons:
            if btn is None:
                continue
            src = QRect(btn.x(), btn.y(), btn.width(), btn.height())
            btn.set_frost_cache(px, src)
    except Exception:
        return


def build_doc_toolbar(window) -> None:
    dbar = QToolBar(UI.DOC_TOOLBAR)
    dbar.setObjectName("doc_toolbar")
    dbar.setMovable(False)
    dbar.setFloatable(False)
    dbar.setWindowTitle(tr("toolbar.work"))

    nav_btn_style = (
        "QPushButton { font-size: 14px; font-weight: 700; border-radius: 8px;"
        "  color: #2f3b56; border: 1px solid #ffffff; border-bottom: 2px solid #d5dceb;"
        "  padding: 0px; background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #ffffff, stop:1 #e9eff9); }"
        "QPushButton:hover { color:#4361ee; border-bottom-color:#4361ee; background:#eef3ff; }"
        "QPushButton:pressed { background:#dde4ff; }"
    )

    _add_group_label(dbar, UI.GROUP_DOCUMENT)

    window._apply_btn = QPushButton(UI.BTN_APPLY)
    _configure_button(
        window._apply_btn,
        ActionId.APPLY_PENDING,
        text=UI.BTN_APPLY,
        tooltip=UI.TIP_APPLY,
    )
    window._apply_btn.setShortcut("Ctrl+Shift+A")
    window._apply_btn.setStyleSheet(
        "QPushButton { padding: 5px 14px; font-weight: 600; border-radius: 6px;"
        "  background: #10b981; border: none; color: #ffffff; }"
        "QPushButton:hover { background: #059669; }"
        "QPushButton:pressed { background: #047857; }"
        "QPushButton:disabled { background: #f0f2f5; color: #b0b8cc; border: 1.5px solid #e8eaef; }"
    )
    window._apply_btn.clicked.connect(window._apply_pending)
    window._apply_btn.setEnabled(False)
    dbar.addWidget(window._apply_btn)

    window._discard_btn = QPushButton(UI.BTN_DISCARD)
    _configure_button(
        window._discard_btn,
        ActionId.DISCARD_PENDING,
        text=UI.BTN_DISCARD,
        tooltip=UI.TIP_DISCARD,
    )
    window._discard_btn.setStyleSheet(
        "QPushButton { padding: 5px 14px; font-weight: 600; border-radius: 6px;"
        "  background: #ffffff; border: 1.5px solid #fca5a5; color: #ef4444; }"
        "QPushButton:hover { background: #fef2f2; border-color: #ef4444; }"
        "QPushButton:pressed { background: #fee2e2; }"
        "QPushButton:disabled { background: #f8f9fc; color: #b0b8cc; border-color: #e8eaef; }"
    )
    window._discard_btn.clicked.connect(window._discard_pending)
    window._discard_btn.setEnabled(False)
    dbar.addWidget(window._discard_btn)

    spacer = QWidget()
    spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    dbar.addWidget(spacer)

    _add_group_label(dbar, UI.GROUP_REVIEW)

    window._clip_corner_btn = GlassButton(UI.BTN_SNAPSHOT)
    _configure_button(
        window._clip_corner_btn,
        ActionId.VIEW_SNAPSHOT,
        text=UI.BTN_SNAPSHOT,
        tooltip="스냅샷/클립보드 창 열기·닫기 (Ctrl+Shift+C)",
    )
    window._clip_corner_btn.setCheckable(True)
    window._clip_corner_btn.setMinimumWidth(88)
    window._clip_corner_btn.clicked.connect(window._toggle_snapshot_panel)
    dbar.addWidget(window._clip_corner_btn)

    window._snap_shoot_btn = GlassButton(UI.BTN_CAPTURE)
    _configure_button(
        window._snap_shoot_btn, ActionId.SNAPSHOT_CAPTURE, text=UI.BTN_CAPTURE
    )
    window._snap_shoot_btn.setToolTip(
        "현재 PDF 화면을 캡처하여 스냅샷 창에 저장합니다.\n"
        "스냅샷 창에서 항목을 더블클릭하면 클립보드로 복사됩니다."
    )
    window._snap_shoot_btn.setMinimumWidth(72)
    window._snap_shoot_btn.clicked.connect(window._do_snapshot)
    dbar.addWidget(window._snap_shoot_btn)

    window._snap_region_btn = GlassButton(UI.BTN_REGION_CAPTURE)
    _configure_button(
        window._snap_region_btn, ActionId.SNAPSHOT_REGION, text=UI.BTN_REGION_CAPTURE
    )
    window._snap_region_btn.setToolTip(
        "드래그로 원하는 영역만 선택해서 스냅샷으로 저장합니다."
    )
    window._snap_region_btn.setMinimumWidth(72)
    window._snap_region_btn.clicked.connect(window._start_region_capture)
    dbar.addWidget(window._snap_region_btn)
    dbar.addSeparator()

    window._notes_btn = GlassButton(UI.BTN_NOTE_LIST)
    _configure_button(
        window._notes_btn,
        ActionId.VIEW_NOTES,
        text=UI.BTN_NOTE_LIST,
        tooltip=UI.TIP_NOTE_LIST,
    )
    window._notes_btn.setMinimumWidth(88)
    window._notes_btn.clicked.connect(window._show_note_panel)
    dbar.addWidget(window._notes_btn)

    window._dict_btn = GlassButton(UI.BTN_DICT)
    _configure_button(window._dict_btn, ActionId.DICTIONARY, text=UI.BTN_DICT)
    window._dict_btn.setMinimumWidth(72)
    window._dict_btn.clicked.connect(lambda: window._open_dict_window())
    dbar.addWidget(window._dict_btn)

    _add_group_label(dbar, UI.GROUP_AI)

    window._text_trans_btn = GlassButton(UI.BTN_TRANSLATE)
    _configure_button(
        window._text_trans_btn, ActionId.VIEW_TEXT_TRANSLATE, text=UI.BTN_TRANSLATE
    )
    window._text_trans_btn.setMinimumWidth(72)
    window._text_trans_btn.clicked.connect(window._open_text_trans_window)
    dbar.addWidget(window._text_trans_btn)

    window._ollama_btn = GlassButton(UI.BTN_ANALYZE)
    _configure_button(window._ollama_btn, ActionId.VIEW_OLLAMA, text=UI.BTN_ANALYZE)
    window._ollama_btn.setToolTip("Ollama 분석 (요약·Q&A·용어추출·교정·어노테이션)")
    window._ollama_btn.setMinimumWidth(80)
    window._ollama_btn.clicked.connect(window._open_ollama_window)
    dbar.addWidget(window._ollama_btn)

    dbar.addSeparator()

    _add_group_label(dbar, UI.GROUP_VIEW)

    window._book_btn = GlassButton(UI.BTN_BOOK_VIEW)
    _configure_button(
        window._book_btn,
        ActionId.VIEW_BOOK,
        text=UI.BTN_BOOK_VIEW,
        tooltip=UI.TIP_BOOK_VIEW,
    )
    window._book_btn.setCheckable(True)
    window._book_btn.setMinimumWidth(82)
    window._book_btn.clicked.connect(window._toggle_book_view)
    dbar.addWidget(window._book_btn)

    dbar.addWidget(QLabel(UI.LABEL_VIEW))

    window._view_cb = QComboBox()
    _populate_view_mode_combo(window._view_cb, "scroll")
    window._view_cb.currentTextChanged.connect(window._on_view_mode)
    dbar.addWidget(window._view_cb)

    dbar.addSeparator()

    _add_group_label(dbar, UI.GROUP_NAV)

    window._page_prev_btn = QPushButton("‹")
    _configure_button(
        window._page_prev_btn,
        ActionId.VIEW_PREV_PAGE,
        text="‹",
        tooltip=UI.TIP_PREV_PAGE,
    )
    window._page_prev_btn.setFixedSize(36, 30)
    window._page_prev_btn.setStyleSheet(nav_btn_style)
    window._page_prev_btn.clicked.connect(window._go_prev_page)
    dbar.addWidget(window._page_prev_btn)

    window._page_next_btn = QPushButton("›")
    _configure_button(
        window._page_next_btn,
        ActionId.VIEW_NEXT_PAGE,
        text="›",
        tooltip=UI.TIP_NEXT_PAGE,
    )
    window._page_next_btn.setFixedSize(36, 30)
    window._page_next_btn.setStyleSheet(nav_btn_style)
    window._page_next_btn.clicked.connect(window._go_next_page)
    dbar.addWidget(window._page_next_btn)

    window._page_spin = QSpinBox()
    window._page_spin.setMinimum(1)
    window._page_spin.setMaximum(1)
    window._page_spin.setButtonSymbols(QSpinBox.ButtonSymbols.UpDownArrows)
    window._page_spin.setFixedSize(84, 30)
    dbar.addWidget(window._page_spin)

    window._page_go_btn = QPushButton("이동")
    _configure_button(
        window._page_go_btn,
        ActionId.VIEW_GO_TO_PAGE,
        text="이동",
        tooltip=UI.TIP_GO_PAGE,
    )
    window._page_go_btn.setFixedSize(58, 30)
    window._page_go_btn.setStyleSheet(
        "QPushButton { font-weight: 600; border-radius: 6px;"
        "  background: #4361ee; border: none; color: #ffffff; }"
        "QPushButton:hover { background: #3451d1; }"
        "QPushButton:pressed { background: #2c44b8; }"
    )
    window._page_go_btn.clicked.connect(window._go_to_page_from_nav)
    dbar.addWidget(window._page_go_btn)

    window._doc_toolbar = dbar
    window.addToolBar(Qt.ToolBarArea.TopToolBarArea, dbar)


def _add_group_label(toolbar, text: str) -> None:
    label = QLabel(text)
    label.setStyleSheet(
        "QLabel { color: #64748b; font-size: 11px; font-weight: 700;"
        " padding: 0 8px 0 2px; text-transform: uppercase; }"
    )
    toolbar.addWidget(label)


def _populate_view_mode_combo(combo: QComboBox, selected_mode: str) -> None:
    combo.blockSignals(True)
    combo.clear()
    for mode_id, label in view_mode_items():
        if mode_id == "segment":
            continue
        combo.addItem(label, mode_id)
    idx = combo.findData(view_mode_id(selected_mode))
    if idx < 0:
        idx = combo.findData("scroll")
    if idx >= 0:
        combo.setCurrentIndex(idx)
    combo.blockSignals(False)
