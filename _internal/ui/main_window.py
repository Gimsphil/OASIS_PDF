# ui/main_window.py — MainWindow
from __future__ import annotations
import sys
import os
from pathlib import Path

# 자동 저장 경로 (프로젝트 루트/autosave/)
_AUTOSAVE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "autosave"
)
_AUTOSAVE_PDF = os.path.join(_AUTOSAVE_DIR, "autosave.pdf")
_AUTOSAVE_META = os.path.join(_AUTOSAVE_DIR, "autosave.meta")
from PySide6.QtGui import (
    QAction,
    QKeySequence,
    QShortcut,
    QIcon,
    QClipboard,
    QColor,
    QPainter,
    QPen,
    QLinearGradient,
    QRadialGradient,
    QPainterPath,
    QPixmap,
)
from PySide6.QtCore import Qt, QSize, QTimer, QPointF, QRectF, QRect
from PySide6.QtWidgets import (
    QMainWindow,
    QSplitter,
    QFileDialog,
    QMessageBox,
    QStatusBar,
    QToolBar,
    QLabel,
    QComboBox,
    QSlider,
    QWidget,
    QHBoxLayout,
    QDockWidget,
    QApplication,
    QPushButton,
    QSizePolicy,
    QWidgetAction,
    QStyle,
    QSpinBox,
    QStackedWidget,
    QGraphicsDropShadowEffect,
    QTabWidget,
    QTabBar,
)
import config as _cfg
from application.action_ids import ActionId


from ui.glass_button import GlassButton
from ui.shell.toolbar_builder import (
    build_doc_toolbar,
    build_view_toolbar,
    refresh_glass_backdrop_cache,
)
from core.document import PdfDocument
from core.renderer import PageRenderer
from core.exporter import Exporter
from ui.canvas_view import PdfCanvasView
from ui.thumbnail_panel import ThumbnailPanel
from ui.toolbar import AnnotToolBar
from ui.clipboard_panel import ClipboardPanel
from ui.note_panel import NotePanel
from ui.text_draft_editor import TextDraftEditor
from ui.reflow_read_view import ReflowReadView
from ui.i18n import (
    current_language,
    is_untitled_label,
    set_current_language,
    tr,
    view_mode_id,
    view_mode_label,
)
from ui.shell.action_catalog import action_meta
from ui.shell.menu_builder import build_main_menu
from ui.shell.toolbar_builder import _populate_view_mode_combo
from ui.texts import UI
from utils.settings import AppSettings
from utils.annot_style import apply_settings_defaults


_VIEW_REFLOW = "\uc77d\uae30 \ubaa8\ub4dc"


class _DocTab:
    """탭 하나에 대응하는 문서·렌더러·캔버스·썸네일·스플리터 묶음."""

    __slots__ = (
        "doc",
        "renderer",
        "canvas",
        "thumbs",
        "splitter",
        "source",
        "temp_path",
    )

    def __init__(
        self, doc, renderer, canvas, thumbs, splitter, source="pdf", temp_path=""
    ):
        self.doc = doc
        self.renderer = renderer
        self.canvas = canvas
        self.thumbs = thumbs
        self.splitter = splitter
        self.source = source
        self.temp_path = temp_path


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._settings = AppSettings.load()
        set_current_language(self._settings.ui_language)
        self._actions: dict[str, QAction] = {}
        apply_settings_defaults(self._settings.tool_defaults)
        self._apply_dict_settings()
        self._dict_window = None  # 사전 창 (싱글톤)
        self._exporter = Exporter()

        # ── 탭 목록 ───────────────────────────────────────────────
        self._tabs: list[_DocTab] = []
        self._current_tab_idx: int = 0

        # ── 첫 번째 탭 생성 ──────────────────────────────────────
        first_tab = self._make_tab()
        self._tabs.append(first_tab)

        # ── 현재 탭 alias (코드 전체에서 self._doc 등으로 접근) ──
        self._doc = first_tab.doc
        self._renderer = first_tab.renderer
        self._canvas = first_tab.canvas
        self._thumbs = first_tab.thumbs
        self._splitter = first_tab.splitter

        # ── 어노테이션 툴바 ──────────────────────────────────────
        self._annot_bar = AnnotToolBar(self._canvas)
        self._annot_bar.note_panel_requested.connect(self._show_note_panel)
        self._annot_bar.dict_requested.connect(lambda: self._open_dict_window())
        self._clipboard_guard = False
        self._book_view_active = False
        self._view_mode = view_mode_label("scroll")
        self._book_view_prev: dict | None = None
        self._text_draft_active = False
        self._reflow_active = False
        self._in_tab_close = False
        self._app_close_requested = False
        self._search_hits: list = []  # list of (page_idx, rects_or_None)
        self._search_cursor: int = -1

        # ── 탭 위젯 ───────────────────────────────────────────────
        self._tab_widget = QTabWidget()
        self._tab_widget.setDocumentMode(True)
        self._tab_widget.setTabsClosable(False)  # 커스텀 close 버튼 사용
        self._tab_widget.setMovable(True)
        # currentChanged는 addTab 이후에 연결 — 초기화 중 _on_tab_changed 호출 방지
        self._tab_widget.addTab(first_tab.splitter, tr("tab.untitled"))
        self._tab_widget.currentChanged.connect(self._on_tab_changed)
        self._attach_tab_close_btn(0)
        # 탭바 표시 여부는 설정에 따름
        _tabs_visible = getattr(self._settings, "tabs_enabled", True)
        self._tab_widget.tabBar().setVisible(_tabs_visible)
        # 새 탭 버튼 (탭바 오른쪽 코너)
        self._new_tab_btn = QPushButton("+")
        _new_tab_meta = action_meta(ActionId.VIEW_NEW_TAB)
        _new_tab_tip = _new_tab_meta.get("text", "새 탭 열기")
        if _new_tab_meta.get("shortcut"):
            _new_tab_tip = f"{_new_tab_tip} ({_new_tab_meta['shortcut']})"
        self._new_tab_btn.setToolTip(_new_tab_tip)
        self._new_tab_btn.setFixedSize(28, 24)
        self._new_tab_btn.setStyleSheet(
            "QPushButton { font-size: 16px; font-weight: 700; border: none; "
            "  background: transparent; color: #6b7280; padding: 0; }"
            "QPushButton:hover { color: #4361ee; background: #eef2ff; border-radius: 5px; }"
        )
        self._new_tab_btn.clicked.connect(lambda: self._new_tab())
        self._new_tab_btn.setVisible(_tabs_visible)
        self._tab_widget.setCornerWidget(self._new_tab_btn, Qt.Corner.TopRightCorner)

        self._text_draft = TextDraftEditor(self)
        self._simple_text_editor = None
        self._reflow_view = ReflowReadView(self)
        self._central_stack = QStackedWidget(self)
        self._central_stack.addWidget(self._tab_widget)  # index 0
        self._central_stack.addWidget(self._text_draft)  # index 1
        self._central_stack.addWidget(self._reflow_view)  # index 2
        self.setCentralWidget(self._central_stack)
        self._menubar = self.menuBar()
        self._menubar.setNativeMenuBar(False)
        self._menubar.setVisible(True)

        # ── 툴바 ──────────────────────────────────────────────────
        # 행1: 어노테이션 도구들 + 저장·OCR(맨 뒤) / 행2: 문서 조작 버튼들
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._annot_bar)
        self._annot_bar.setVisible(True)
        self._build_view_toolbar()  # 저장·OCR → 행1 맨 뒤
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        self._build_doc_toolbar()  # 행2

        # OCR 패널 / PDF 번역 패널 (지연 생성 도킹)
        # 텍스트 번역 창 (사전 창과 동일한 싱글톤 플로팅 창)
        self._ocr_panel = None
        self._text_trans_window = None
        self._ollama_window = None
        self._trans_panel = None

        self._clipboard_panel = ClipboardPanel(self)
        self._clipboard_panel.restore_text_requested.connect(
            self._restore_clipboard_text
        )
        self._clipboard_panel.restore_image_requested.connect(
            self._restore_clipboard_image
        )
        self._clipboard_panel.save_snapshot_requested.connect(
            self._save_snapshot_to_file
        )
        self._clipboard_panel.insert_pdf_requested.connect(self._insert_snapshot_to_pdf)
        self._clipboard_panel.region_capture_requested.connect(
            self._start_region_capture
        )
        self._clipboard_panel.compare_requested.connect(self._open_snapshot_compare)
        # 임시 파일 추적 (프로그램 종료 시 정리)
        self._snapshot_tmp_files: list[str] = []
        self._clip_dock = QDockWidget(tr("dock.clipboard"), self)
        self._clip_dock.setObjectName("clipboard_snapshot_dock")
        self._clip_dock.setWidget(self._clipboard_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._clip_dock)
        self._clip_dock.visibilityChanged.connect(
            lambda visible: (
                self._clip_corner_btn.setChecked(visible)
                if hasattr(self, "_clip_corner_btn")
                else None
            )
        )
        self._clip_dock.hide()  # 시작 시 숨김

        self._note_panel = NotePanel(self)
        self._note_panel.note_activated.connect(self._open_note_entry)
        self._note_panel.refresh_requested.connect(self._refresh_note_panel)
        self._note_dock = QDockWidget(tr("dock.notes"), self)
        self._note_dock.setObjectName("note_list_dock")
        self._note_dock.setWidget(self._note_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._note_dock)
        self._note_dock.hide()
        self._install_large_dock_titlebars()

        # ── 검색 바 (Ctrl+F) ──────────────────────────────────────
        from ui.find_bar import FindBar

        self._find_bar = FindBar(self)
        self._find_dock = QDockWidget(self)
        self._find_dock.setObjectName("find_bar_dock")
        self._find_dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self._find_dock.setTitleBarWidget(QWidget())  # 타이틀바 숨김
        self._find_dock.setWidget(self._find_bar)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self._find_dock)
        self._find_dock.hide()
        self._find_bar.search_changed.connect(self._on_find_query_changed)
        self._find_bar.next_hit.connect(lambda: self._nav_hit(1))
        self._find_bar.prev_hit.connect(lambda: self._nav_hit(-1))
        self._find_bar.closed.connect(self._close_find_bar)

        # ── 상태 바 ───────────────────────────────────────────────
        self._status_lbl = QLabel(tr("status.ready"))
        self._page_lbl = QLabel("")
        self._page_lbl.setStyleSheet("color: #6b7280; padding: 0 6px;")
        self._pending_lbl = QLabel("")
        self._pending_lbl.setStyleSheet(
            "color: #4361ee; font-weight: bold; padding: 0 6px;"
        )
        sb = self.statusBar()
        sb.addWidget(self._status_lbl, 1)
        # permanent 위젯: 보류 → 페이지 → (네비게이션은 _build_doc_toolbar에서 추가됨)
        sb.addPermanentWidget(self._pending_lbl)
        sb.addPermanentWidget(self._page_lbl)

        # ── 메뉴 ──────────────────────────────────────────────────
        self._build_menu()

        # Ctrl+W를 전역 탭 닫기로 강제 (WebEngine 창닫기 단축키 선점 방지)
        self._close_tab_shortcut = QShortcut(QKeySequence("Ctrl+W"), self)
        self._close_tab_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._close_tab_shortcut.activated.connect(
            lambda: self._close_tab(self._tab_widget.currentIndex())
        )

        # ── 시그널 ────────────────────────────────────────────────
        self._connect_tab_signals(first_tab)
        self._reflow_view.page_changed.connect(self._on_page_changed)
        self._text_draft.close_requested.connect(self._exit_text_draft_mode_requested)
        QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)

        # ── 창 설정 ───────────────────────────────────────────────
        self.setWindowTitle(_cfg.window_title())
        _base = getattr(
            sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        )
        _ico = os.path.join(_base, "logo.ico")
        if not os.path.exists(_ico):
            _ico = os.path.join(_base, "logo.png")
        self.setWindowIcon(QIcon(_ico))
        self.resize(self._settings.window_w, self._settings.window_h)
        self.setAcceptDrops(True)  # 파일 드래그·드롭 활성화

        # ── 자동 저장 타이머 (5분) ────────────────────────────────
        os.makedirs(_AUTOSAVE_DIR, exist_ok=True)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self._auto_save)
        self._autosave_timer.start(30 * 1000)  # 30초
        # 시작 1초 후 복구 파일 확인 (이벤트 루프 진입 후 실행)
        QTimer.singleShot(1000, self._check_recovery)
        # 시작 2.5초 후 의존성 첫 실행 체크 (LibreOffice 권장 안내 등)
        QTimer.singleShot(
            12000,
            lambda: (
                __import__("ui.setup_dialogs", fromlist=["DependencyManager"])
                .DependencyManager.instance()
                .check_first_run(self)
            ),
        )
        # 시작 15초 후 번역 heavy import pre-warm — torch가 GIL을 오래 잡으므로
        # UI가 완전히 안정된 뒤에 시작
        QTimer.singleShot(30000, self._prewarm_translator)
        # 시작 3초 후 CUDA 업그레이드 안내 체크 (설정에서 거절하지 않은 경우만)
        if not self._settings.cuda_upgrade_declined:
            QTimer.singleShot(3000, self._check_cuda_upgrade)
        # 시작 5초 후 OCR 패널 미리 생성 (창이 완전히 그려진 뒤에 레이아웃 변경)
        QTimer.singleShot(25000, self._prewarm_ocr_panel)

        # ── 전체 UI 스타일 ──────────────────────────────────────
        self.setStyleSheet("""
            QMainWindow { background: #f0f2f5; }

            QMenuBar {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #f8f9fc, stop:1 #f0f2f8);
                color: #1e2532;
                padding: 3px 10px;
                min-height: 40px;
                border-bottom: 2px solid qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #7b96f8, stop:0.35 #4361ee, stop:0.65 #4361ee, stop:1 #7b96f8);
                font-size: 14px;
                spacing: 3px;
            }
            QMenuBar::item {
                padding: 5px 14px;
                background: transparent;
                border-radius: 6px;
                border: 1.5px solid transparent;
                color: #2e3555;
                margin: 0 1px;
            }
            QMenuBar::item:selected {
                background: #eef2ff;
                color: #4361ee;
                border-color: #c5d0f8;
            }
            QMenuBar::item:pressed {
                background: #4361ee;
                color: #ffffff;
                border-color: #3451d1;
            }

            QMenu {
                background: #ffffff;
                border: 1.5px solid #d0d8f5;
                border-radius: 9px;
                color: #1e2532;
                padding: 6px 0;
            }
            QMenu::item {
                padding: 7px 24px 7px 16px;
                border-radius: 5px;
                margin: 1px 5px;
                font-size: 14px;
                color: #2e3555;
            }
            QMenu::item:selected {
                background: #eef2ff;
                color: #4361ee;
            }
            QMenu::item:disabled { color: #b0b8cc; }
            QMenu::separator {
                height: 1px;
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 transparent, stop:0.15 #d0d8f5,
                    stop:0.85 #d0d8f5, stop:1 transparent);
                margin: 5px 10px;
            }
            QMenu::indicator { width: 14px; height: 14px; margin-left: 6px; }

            QToolBar {
                background: #f8f9fc;
                border-bottom: 1px solid #e0e3e8;
                spacing: 4px;
                padding: 1px 10px;
            }
            QToolBar::separator { width: 1px; background: #d1d5e0; margin: 4px 6px; }
            QToolBar QToolButton {
                padding: 5px 11px;
                min-width: 52px;
                min-height: 30px;
                border-radius: 6px;
                border: 1.5px solid #d1d5e0;
                color: #3a3f52;
                background: #ffffff;
                font-size: 12px;
            }
            QToolBar QToolButton:hover {
                background: #eef2ff;
                color: #4361ee;
                border-color: #4361ee;
            }
            QToolBar QToolButton:checked {
                background: #4361ee;
                color: #ffffff;
                border-color: #4361ee;
                font-weight: bold;
            }
            QToolBar QToolButton:pressed {
                background: #3451d1;
                color: #ffffff;
                border-color: #2c44b8;
            }

            QComboBox {
                padding: 4px 10px;
                min-height: 30px;
                border: 1.5px solid #d1d5e0;
                border-radius: 6px;
                background: #ffffff;
                color: #1e2532;
            }
            QComboBox:hover { border-color: #4361ee; }
            QComboBox::drop-down { border: none; width: 22px; }

            QPushButton {
                padding: 5px 14px;
                min-height: 30px;
                border-radius: 6px;
                border: 1.5px solid #d1d5e0;
                background: #ffffff;
                color: #1e2532;
                font-weight: 500;
            }
            QPushButton:hover { background: #f0f2f5; border-color: #b0b8cc; }
            QPushButton:pressed { background: #e8ecf5; }
            QPushButton:disabled { color: #b0b8cc; border-color: #e8eaef; background: #f8f9fc; }

            QSpinBox {
                min-height: 30px;
                border: 1.5px solid #d1d5e0;
                border-radius: 6px;
                padding: 2px 6px;
                background: #ffffff;
                color: #1e2532;
            }
            QSpinBox:hover { border-color: #4361ee; }

            QDockWidget::title {
                background: #f0f2f5;
                padding: 9px 14px;
                border-bottom: 1px solid #e0e3e8;
                font-weight: bold;
                color: #1e2532;
            }
            QDockWidget::close-button, QDockWidget::float-button { width: 30px; height: 30px; border-radius: 4px; }
            QDockWidget::close-button:hover, QDockWidget::float-button:hover { background: #e0e3e8; }

            QStatusBar {
                background: #ffffff;
                border-top: 1px solid #e0e3e8;
                color: #6b7280;
                padding: 2px 8px;
            }

            QProgressBar { min-height: 18px; border-radius: 4px; border: 1px solid #d1d5e0; background: #f0f2f5; }
            QProgressBar::chunk { background: #4361ee; border-radius: 4px; }

            QTabWidget::pane { border: none; }
            QTabWidget::tab-bar { alignment: left; }
            QTabBar { background: #f0f2f5; }
            QTabBar::tab {
                background: #e8ecf5;
                color: #6b7280;
                padding: 5px 14px;
                min-width: 100px;
                max-width: 200px;
                border: 1px solid #d1d5e0;
                border-bottom: none;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                margin-right: 2px;
            }
            QTabBar::tab:selected {
                background: #ffffff;
                color: #1e2532;
                font-weight: 600;
                border-bottom: 2px solid #ffffff;
            }
            QTabBar::tab:hover:!selected { background: #dde4f5; color: #4361ee; }
            QTabBar::close-button {
                subcontrol-position: right;
                width: 16px;
                height: 16px;
                border-radius: 3px;
                margin: 0 2px;
            }
            QTabBar::close-button:hover {
                background: #fca5a5;
            }
        """)

    # ── 뷰 툴바 ────────────────────────────────────────────────────

    def _build_view_toolbar(self):
        build_view_toolbar(self)

    def _refresh_glass_backdrop_cache(self):
        refresh_glass_backdrop_cache(self)

    def _toggle_ocr_btn(self):
        """OCR 도구 버튼과 관련 메뉴를 만든다."""
        self._toggle_ocr()

    # 문서 메뉴 구성 ── ───────────────────────────────────────────────

    def _build_menu(self):
        build_main_menu(self)

    def _set_ui_language(self, lang: str):
        if lang == current_language():
            return
        self._settings.ui_language = set_current_language(lang)
        self._settings.save()
        self._retranslate_shell()

    def _retranslate_shell(self):
        global UI
        from importlib import reload
        import ui.texts as _texts

        reload(_texts)
        UI = _texts.UI
        self._build_menu()
        if hasattr(self, "_view_toolbar"):
            self._view_toolbar.setWindowTitle(tr("toolbar.view"))
        if hasattr(self, "_doc_toolbar"):
            self._doc_toolbar.setWindowTitle(tr("toolbar.work"))
        if hasattr(self, "_clip_dock"):
            self._clip_dock.setWindowTitle(tr("dock.clipboard"))
        if hasattr(self, "_note_dock"):
            self._note_dock.setWindowTitle(tr("dock.notes"))
        if hasattr(self, "_status_lbl") and not self._doc.is_open:
            self._status_lbl.setText(tr("status.ready"))
        if hasattr(self, "_view_cb"):
            mode_id = view_mode_id(getattr(self, "_view_mode", "scroll"))
            _populate_view_mode_combo(self._view_cb, mode_id)
            self._view_mode = view_mode_label(mode_id)
        if hasattr(self, "_tab_widget"):
            for idx in range(self._tab_widget.count()):
                text = self._tab_widget.tabText(idx)
                if is_untitled_label(text):
                    self._tab_widget.setTabText(idx, tr("tab.untitled"))
        if hasattr(self, "_new_tab_btn"):
            meta = action_meta(ActionId.VIEW_NEW_TAB)
            text = meta.get("text", "New Tab")
            shortcut = meta.get("shortcut", "")
            self._new_tab_btn.setToolTip(f"{text} ({shortcut})" if shortcut else text)

    def _build_doc_toolbar(self):
        build_doc_toolbar(self)

    # ── 탭 관리 ────────────────────────────────────────────────────

    _TAB_CLOSE_BTN_STYLE = (
        "QPushButton { font-size: 11px; font-weight: 700; border: none; border-radius: 3px;"
        "  background: transparent; color: #9ca3af; padding: 0; min-width: 16px; max-width: 16px;"
        "  min-height: 16px; max-height: 16px; }"
        "QPushButton:hover { background: #fca5a5; color: #ef4444; }"
        "QPushButton:pressed { background: #fecaca; }"
    )

    def _attach_tab_close_btn(self, idx: int):
        """탭에 × 닫기 버튼을 붙인다."""
        btn = QPushButton("×")
        btn.setStyleSheet(self._TAB_CLOSE_BTN_STYLE)
        btn.setToolTip("탭 닫기")
        btn.clicked.connect(lambda: self._close_tab_by_btn(btn))
        self._tab_widget.tabBar().setTabButton(
            idx, QTabBar.ButtonPosition.RightSide, btn
        )

    def _close_tab_by_btn(self, btn: "QPushButton"):
        """× 버튼으로 탭 닫기 — 버튼이 속한 탭 인덱스를 찾아서 닫는다."""
        bar = self._tab_widget.tabBar()
        for i in range(bar.count()):
            w = bar.tabButton(i, QTabBar.ButtonPosition.RightSide)
            if w is btn:
                self._close_tab(i)
                return

    def _make_tab(self) -> "_DocTab":
        """새 _DocTab(doc·renderer·canvas·thumbs·splitter)을 생성하여 반환."""
        doc = PdfDocument()
        renderer = PageRenderer(doc)
        canvas = PdfCanvasView(doc, renderer)
        canvas.set_settings(self._settings)
        thumbs = ThumbnailPanel(doc, renderer)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(thumbs)
        splitter.addWidget(canvas)
        splitter.setSizes([180, 1000])
        return _DocTab(doc, renderer, canvas, thumbs, splitter)

    def _connect_tab_signals(self, tab: "_DocTab"):
        # 중복 연결 방지: 먼저 해제 후 연결
        self._disconnect_tab_signals(tab)
        tab.doc.opened.connect(self._on_doc_opened)
        tab.doc.structure_changed.connect(self._on_structure_changed)
        tab.doc.saved.connect(self._on_doc_saved)  # lambda 금지 → disconnect 가능
        tab.canvas.page_changed.connect(self._on_page_changed)
        tab.canvas.pending_count_changed.connect(self._on_pending_count)
        tab.canvas.annot_committed.connect(self._on_annot_committed)
        tab.canvas.region_captured.connect(self._on_region_captured)
        tab.canvas.context_menu_requested.connect(self._show_canvas_context_menu)
        tab.thumbs.page_selected.connect(self._on_thumbnail_page_selected)

    def _disconnect_tab_signals(self, tab: "_DocTab"):
        for sig, slot in [
            (tab.doc.opened, self._on_doc_opened),
            (tab.doc.structure_changed, self._on_structure_changed),
            (tab.doc.saved, self._on_doc_saved),
            (tab.canvas.page_changed, self._on_page_changed),
            (tab.canvas.pending_count_changed, self._on_pending_count),
            (tab.canvas.annot_committed, self._on_annot_committed),
            (tab.canvas.region_captured, self._on_region_captured),
            (tab.canvas.context_menu_requested, self._show_canvas_context_menu),
            (tab.thumbs.page_selected, self._on_thumbnail_page_selected),
        ]:
            try:
                sig.disconnect(slot)
            except RuntimeError:
                pass

    def _remove_tab_widget(self, idx: int):
        self._tab_widget.blockSignals(True)
        self._tab_widget.removeTab(idx)
        self._tab_widget.blockSignals(False)

    def _select_tab_after_close(self, closed_idx: int):
        if self._tab_widget.count() > 0:
            new_idx = max(0, min(closed_idx, self._tab_widget.count() - 1))
            self._tab_widget.blockSignals(True)
            self._tab_widget.setCurrentIndex(new_idx)
            self._tab_widget.blockSignals(False)
            self._on_tab_changed(new_idx)

    def _dispose_pdf_tab(self, tab: "_DocTab"):
        temp_path = tab.temp_path if tab.source == "hwp_export" else ""
        if tab.doc.is_open:
            tab.doc.close()
        tab.renderer.close()
        tab.splitter.deleteLater()
        if temp_path:
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except Exception:
                pass

    def _prepare_pdf_tab_for_close(self, tab: "_DocTab"):
        try:
            tab.canvas._stop_scroll_worker()
        except Exception:
            pass
        for name in (
            "_dict_timer",
            "_hq_timer",
            "_scroll_batch_timer",
            "_scroll_window_timer",
            "_hud_hide_timer",
        ):
            timer = getattr(tab.canvas, name, None)
            if timer is not None:
                timer.stop()

    def _new_tab(
        self, path: str | None = None, source: str = "pdf", temp_path: str = ""
    ):
        """새 탭을 생성하고 포커스를 이동한다."""
        tab = self._make_tab()
        tab.source = source
        tab.temp_path = temp_path
        self._tabs.append(tab)
        label = Path(path).name if path else tr("tab.untitled")
        idx = self._tab_widget.addTab(tab.splitter, label)
        self._attach_tab_close_btn(idx)
        # 시그널 연결은 _on_tab_changed 에서 처리 (setCurrentIndex 가 currentChanged 발화)
        self._tab_widget.setCurrentIndex(idx)
        if path:
            ext = Path(path).suffix.lower()
            if ext in getattr(self, "_IMAGE_EXTS", set()):
                tab.doc.open_image(path)
            else:
                tab.doc.open(path)

    def _close_tab(self, idx: int):
        """탭을 닫는다. 마지막 PDF 탭이면 문서만 닫고 탭은 유지."""

        if idx < 0 or idx >= self._tab_widget.count():
            return

        self._in_tab_close = True
        try:
            # ── HWP 탭인 경우: 바로 제거 ─────────────────────────────────
            if self._is_hwp_tab(idx):
                w = self._tab_widget.widget(idx)
                if hasattr(w, "dispose"):
                    w.dispose()
                self._remove_tab_widget(idx)
                w.deleteLater()
                self._select_tab_after_close(idx)
                return

            # ── PDF 탭 ───────────────────────────────────────────────────
            pdf_idx = self._pdf_tab_idx(idx)

            if len(self._tabs) <= 1:
                # 마지막 PDF 탭: 문서만 닫고 탭은 유지
                tab = self._tabs[0]
                if tab.doc.is_open:
                    if not self._confirm_discard():
                        return
                    tab.doc.close()
                    # 마지막 PDF 탭의 widget 인덱스를 찾아서 제목 변경
                    widget_idx = self._tab_widget.indexOf(tab.splitter)
                    if widget_idx >= 0:
                        self._tab_widget.setTabText(widget_idx, tr("tab.untitled"))
                return

            tab = self._tabs[pdf_idx]
            # 미저장 변경사항 확인
            if tab.doc.is_open:
                pending = tab.canvas.pending_layer().count()
                if tab.doc.dirty or pending > 0:
                    if idx == self._current_tab_idx:
                        if not self._confirm_discard():
                            return
                    else:
                        name = (
                            Path(tab.doc.path).name
                            if tab.doc.path
                            else tr("tab.untitled")
                        )
                        ans = QMessageBox.question(
                            self,
                            "탭 닫기",
                            f'"{name}"에 저장되지 않은 변경사항이 있습니다.\n저장하지 않고 닫으시겠습니까?',
                            QMessageBox.StandardButton.Yes
                            | QMessageBox.StandardButton.No,
                            QMessageBox.StandardButton.No,
                        )
                        if ans != QMessageBox.StandardButton.Yes:
                            return

            self._prepare_pdf_tab_for_close(tab)
            self._disconnect_tab_signals(tab)
            self._remove_tab_widget(idx)
            self._tabs.pop(pdf_idx)
            self._dispose_pdf_tab(tab)
            self._select_tab_after_close(idx)
        finally:
            self._in_tab_close = False

    def _on_tab_changed(self, idx: int):
        """탭이 전환될 때 alias를 갱신하고 UI를 동기화한다."""
        if idx < 0:
            return

        # ── HWP 탭인 경우 ─────────────────────────────────────────────
        if self._is_hwp_tab(idx):
            # 이전 PDF 탭 시그널 해제
            prev = self._current_tab_idx
            if prev != idx and not self._is_hwp_tab(prev):
                prev_pdf = self._pdf_tab_idx(prev)
                if 0 <= prev_pdf < len(self._tabs):
                    self._disconnect_tab_signals(self._tabs[prev_pdf])
            self._current_tab_idx = idx

            from ui.hwp_panel import HwpPanel

            panel: HwpPanel = self._tab_widget.widget(idx)
            name = Path(panel.current_path()).name if panel.is_open() else "HWP 편집기"
            self.setWindowTitle(_cfg.window_title(name))
            self._page_lbl.setText("HWP")
            self._on_pending_count(0)
            # 어노테이션 툴바는 HWP 탭에서 숨김
            if hasattr(self, "_annot_bar"):
                self._annot_bar.setVisible(False)
            if hasattr(self, "_view_toolbar"):
                self._view_toolbar.setVisible(False)
            if hasattr(self, "_doc_toolbar"):
                self._doc_toolbar.setVisible(False)
            return

        # ── PDF 탭인 경우 ─────────────────────────────────────────────
        # 어노테이션 툴바 복원
        if hasattr(self, "_annot_bar"):
            self._annot_bar.setVisible(True)
        if hasattr(self, "_view_toolbar"):
            self._view_toolbar.setVisible(True)
        if hasattr(self, "_doc_toolbar"):
            self._doc_toolbar.setVisible(True)

        pdf_idx = self._pdf_tab_idx(idx)
        if pdf_idx < 0 or pdf_idx >= len(self._tabs):
            return

        # 이전 탭 시그널 해제
        prev_idx = self._current_tab_idx
        if prev_idx != idx and not self._is_hwp_tab(prev_idx):
            prev_pdf = self._pdf_tab_idx(prev_idx)
            if 0 <= prev_pdf < len(self._tabs):
                self._disconnect_tab_signals(self._tabs[prev_pdf])

        self._current_tab_idx = idx
        tab = self._tabs[pdf_idx]

        # ── 새 탭 시그널 연결 ────────────────────────────────────────
        self._connect_tab_signals(tab)

        # ── alias 갱신 ────────────────────────────────────────────
        self._doc = tab.doc
        self._renderer = tab.renderer
        self._canvas = tab.canvas
        self._thumbs = tab.thumbs
        self._splitter = tab.splitter

        # 어노테이션 툴바를 새 캔버스에 연결
        if hasattr(self, "_annot_bar"):
            self._annot_bar.set_canvas(tab.canvas)

        # OCR 패널도 현재 탭 문서·캔버스로 갱신
        ocr = getattr(self, "_ocr_panel", None)
        if ocr is not None:
            ocr._doc = tab.doc
            ocr._canvas = tab.canvas

        # PDF 번역 패널 문서 갱신
        trans = getattr(self, "_trans_panel", None)
        if trans is not None:
            trans.set_doc(tab.doc)

        # ── UI 상태 동기화 ────────────────────────────────────────
        if tab.doc.is_open:
            name = Path(tab.doc.path).name if tab.doc.path else ""
            self.setWindowTitle(_cfg.window_title(name))
            n = tab.doc.page_count()
            if hasattr(self, "_page_spin"):
                self._page_spin.setMaximum(max(1, n))
                self._page_spin.setValue(tab.canvas.current_page() + 1)
            self._page_lbl.setText(f"{tab.canvas.current_page() + 1} / {n}")
            pending = tab.canvas.pending_layer().count()
            self._on_pending_count(pending)
        else:
            self.setWindowTitle(_cfg.window_title())
            if hasattr(self, "_page_spin"):
                self._page_spin.setMaximum(1)
                self._page_spin.setValue(1)
            self._page_lbl.setText("")
            self._on_pending_count(0)

    def _update_current_tab_title(self):
        """현재 탭의 제목을 문서 파일명으로 갱신한다."""
        idx = self._tab_widget.currentIndex()
        if idx < 0:
            return
        if self._is_hwp_tab(idx):
            return  # HWP 탭 제목은 load_file 시 설정됨
        pdf_idx = self._pdf_tab_idx(idx)
        if pdf_idx >= len(self._tabs):
            return
        doc = self._tabs[pdf_idx].doc
        if doc.is_open and doc.path:
            title = Path(doc.path).name
        else:
            title = tr("tab.untitled")
        self._tab_widget.setTabText(idx, title)

    def _toggle_tab_bar(self):
        """탭 바를 켜거나 끈다."""
        visible = not self._tab_widget.tabBar().isVisible()
        self._tab_widget.tabBar().setVisible(visible)
        self._new_tab_btn.setVisible(visible)
        self._settings.tabs_enabled = visible
        self._settings.save()
        if hasattr(self, "_tab_toggle_action"):
            self._tab_toggle_action.setChecked(visible)

    def _ensure_ocr_panel(self, resize: bool = True):
        if self._ocr_panel is not None:
            return self._ocr_panel
        from ui.ocr_panel import OcrPanel

        panel = OcrPanel(self._doc, self._canvas, self._settings, self)
        self._ocr_panel = panel
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, panel)
        panel.setVisible(False)
        self._install_large_dock_titlebars()
        if resize:
            self.resizeDocks([panel], [500], Qt.Orientation.Horizontal)
        return panel

    def _prewarm_ocr_panel(self):
        """앱 시작 직후 OCR 패널을 미리 생성해 둔다 (숨김 상태).

        resizeDocks 를 건너뛰어 레이아웃 재계산에 의한 화면 버벅임을 방지한다.
        실제 패널 크기 조정은 처음 열릴 때 수행된다.
        """
        try:
            self._ensure_ocr_panel(resize=False)
        except Exception:
            pass  # 실패해도 무시 — 클릭 시 재시도

    def _check_cuda_upgrade(self):
        """GPU 감지 시 CUDA torch 업그레이드를 안내한다.

        should_offer_upgrade() 내부에서 import torch 가 발생하므로
        백그라운드 스레드에서 체크한 뒤 결과만 메인 스레드로 전달한다.
        """
        import threading

        def _bg_check():
            try:
                from utils.cuda_upgrade import should_offer_upgrade

                offer, gpu_name = should_offer_upgrade()
                if offer:
                    # 다이얼로그는 반드시 메인 스레드에서 열어야 한다
                    QTimer.singleShot(
                        0, lambda: self._show_cuda_upgrade_dialog(gpu_name)
                    )
            except Exception:
                pass

        threading.Thread(target=_bg_check, daemon=True).start()

    def _show_cuda_upgrade_dialog(self, gpu_name: str):
        """CUDA 업그레이드 안내 다이얼로그를 메인 스레드에서 표시한다."""
        try:
            from ui.dialogs.cuda_upgrade_dialog import CudaUpgradeDialog

            dlg = CudaUpgradeDialog(gpu_name, parent=self)
            dlg.exec()
            if dlg.declined_forever():
                self._settings.cuda_upgrade_declined = True
                self._settings.save()
        except Exception:
            pass

    def _prewarm_translator(self):
        """앱 시작 직후 백그라운드에서 torch/transformers를 미리 import 한다.

        Python은 한 번 import된 모듈을 sys.modules에 캐시하므로,
        이후 번역 창을 열 때 is_transformers_available() 등이 즉시 반환된다.
        """
        import threading

        def _load():
            try:
                import torch  # noqa  — 가장 무거운 모듈 먼저
                import transformers  # noqa
                import sentencepiece  # noqa

                # 캐시 결과도 미리 세팅
                from utils.translator import is_transformers_available

                is_transformers_available()
                logger.debug("translator pre-warm 완료")
            except Exception:
                pass  # 미설치여도 무시 — 번역 창에서 별도 안내

        threading.Thread(target=_load, daemon=True).start()

    def _open_text_trans_window(self):
        """텍스트 번역 창을 싱글톤으로 열고 앞으로 가져온다."""
        from ui.text_translate_panel import TextTranslateWindow

        if self._text_trans_window is None:
            self._text_trans_window = TextTranslateWindow(
                self._settings,
                page_callbacks=self._make_translate_page_callbacks(),
                parent=None,
            )
        self._text_trans_window.show()
        self._text_trans_window.raise_()
        self._text_trans_window.activateWindow()

    def _open_ollama_window(self):
        """Ollama 분석 창을 싱글톤으로 열고 앞으로 가져온다."""
        from ui.ollama_panel import OllamaAnalysisWindow

        if self._ollama_window is None:
            self._ollama_window = OllamaAnalysisWindow(
                self._settings,
                page_callbacks=self._make_translate_page_callbacks(),
                parent=None,
            )
        self._ollama_window.show()
        self._ollama_window.raise_()
        self._ollama_window.activateWindow()

    def _make_translate_page_callbacks(self) -> dict:
        """번역창에 넘길 콜백 모음."""

        def is_open():
            return self._doc.is_open

        def page_count():
            return self._doc.page_count() if self._doc.is_open else 0

        def current_page():
            return self._canvas.current_page()

        def get_page_data(pages: list[int]):
            """메인 스레드에서 호출 — fitz 안전, 텍스트 추출 or 이미지 렌더링.

            OCR 패널 fast 모드와 동일한 extract_page_text() 를 사용하므로
            '페이지 번역'과 'OCR 뽑기 → 번역' 결과가 일치한다.
            """
            from utils.fitz_qt_bridge import render_page, extract_page_text
            from workers.ocr_worker import qimage_to_np

            result = []
            for idx in pages:
                try:
                    page = self._doc.fitz_page(idx)
                    text = extract_page_text(page)
                    if text:
                        result.append((idx, text))
                    else:
                        # 스캔 PDF → OCR 렌더링
                        img = render_page(page, zoom=2.0)
                        result.append((idx, qimage_to_np(img)))
                except Exception:
                    pass
            return result

        return {
            "is_open": is_open,
            "page_count": page_count,
            "current_page": current_page,
            "get_page_data": get_page_data,
        }

    def _ensure_trans_panel(self):
        """PDF 번역 패널 지연 생성 (최초 호출 시에만 생성)."""
        if self._trans_panel is not None:
            return self._trans_panel
        from ui.translate_panel import TranslatePanel

        panel = TranslatePanel(self._doc, self._settings, self)
        self._trans_panel = panel
        panel.open_requested.connect(self._open_translated_pdf)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, panel)
        panel.setVisible(False)
        self._install_large_dock_titlebars()
        self.resizeDocks([panel], [340], Qt.Orientation.Horizontal)
        return panel

    def _toggle_trans_panel(self):
        """PDF 번역 패널 열기·닫기 (토글)."""
        panel = self._ensure_trans_panel()
        visible = not panel.isVisible()
        panel.setVisible(visible)
        if visible:
            panel.raise_()

    def _open_translated_pdf(self, path: str):
        """번역된 PDF를 새 탭에서 연다."""
        self._new_tab()
        self._doc.open(path)

    def _toggle_snapshot_panel(self):
        """스냅샷/클립보드 패널 열기·닫기 (토글)."""
        visible = not self._clip_dock.isVisible()
        self._clip_dock.setVisible(visible)
        if visible:
            self._clip_dock.raise_()
        if hasattr(self, "_clip_corner_btn"):
            self._clip_corner_btn.setChecked(visible)

    def _toggle_ocr(self):
        panel = self._ensure_ocr_panel()
        visible = not panel.isVisible()
        panel.setVisible(visible)
        if visible:
            panel.raise_()
        if hasattr(self, "_ocr_corner_btn"):
            self._ocr_corner_btn.setChecked(visible)

    # ── 찾기 (Ctrl+F) ─────────────────────────────────────────────

    def _open_find_bar(self):
        self._find_dock.show()
        self._find_bar.focus_input()

    def _close_find_bar(self):
        self._find_dock.hide()
        self._canvas.clear_search_hits()
        self._search_hits.clear()
        self._search_cursor = -1
        self._find_bar.set_status("")
        self._find_bar.set_ocr_hint("")

    def _on_find_query_changed(self, text: str):
        self._do_search(text)

    def _do_search(self, query: str):
        self._search_hits.clear()
        self._search_cursor = -1
        self._canvas.clear_search_hits()
        self._find_bar.highlight_input(False)
        self._find_bar.set_ocr_hint("")

        if not query or not self._doc.is_open:
            self._find_bar.set_status("")
            return

        n_pages = self._doc.page_count()
        for pi in range(n_pages):
            try:
                fitz_page = self._doc.fitz_page(pi)
                quads = fitz_page.search_for(query, quads=True)
                rects = [q.rect for q in quads] if quads else []
            except Exception:
                rects = []

            if rects:
                self._search_hits.append((pi, rects))
            else:
                ocr_text = self._ocr_text_for_page(pi)
                if ocr_text and query.lower() in ocr_text.lower():
                    self._search_hits.append((pi, None))

        total = len(self._search_hits)
        if total == 0:
            self._find_bar.set_status("결과 없음", error=True)
            self._find_bar.highlight_input(True)
            # OCR 안 된 경우 힌트
            if self._ocr_panel is None or not getattr(
                self._ocr_panel, "pages_text", {}
            ):
                self._find_bar.set_ocr_hint(
                    "이미지 스캔본은 OCR 후 검색 가능 (Ctrl+Shift+O)"
                )
            return

        self._search_cursor = 0
        self._go_to_hit(0)

    def _nav_hit(self, direction: int):
        if not self._search_hits:
            self._open_find_bar()
            return
        self._search_cursor = (self._search_cursor + direction) % len(self._search_hits)
        self._go_to_hit(self._search_cursor)

    def _go_to_hit(self, idx: int):
        if idx < 0 or idx >= len(self._search_hits):
            return
        page_idx, rects = self._search_hits[idx]
        total = len(self._search_hits)
        self._find_bar.set_status(f"{idx + 1} / {total}")
        # 페이지 이동
        self._page_spin.setValue(page_idx + 1)
        self._go_to_page_from_nav()
        self._canvas.clear_search_hits()
        if rects:
            # 렌더링 완료 후 하이라이트 적용 (스크롤 모드는 더 기다림)
            delay = 150 if self._canvas._scroll_mode else 50
            QTimer.singleShot(
                delay, lambda r=rects, p=page_idx: self._canvas.set_search_hits(r, p)
            )
        else:
            self._find_bar.set_ocr_hint("OCR 위치 정보 없음 — 페이지로만 이동")

    def _ocr_text_for_page(self, page_idx: int) -> str:
        if self._ocr_panel is None:
            return ""
        return getattr(self._ocr_panel, "pages_text", {}).get(page_idx, "")

    def _toggle_book_view(self):
        if not self._doc.is_open:
            return
        if self._reflow_active:
            idx = self._leave_reflow_mode()
            self._canvas.show_page(idx)
        self._book_view_active = not self._book_view_active
        active = self._book_view_active
        self._view_mode = (
            view_mode_label("book") if active else view_mode_label("single")
        )
        if hasattr(self, "_book_btn"):
            self._book_btn.setChecked(active)
        if hasattr(self, "_view_cb"):
            self._view_cb.blockSignals(True)
            self._view_cb.setCurrentText(self._view_mode)
            self._view_cb.blockSignals(False)
        self._canvas.set_book_view_enabled(active)
        if active:
            self._enter_book_ui()
            left = max(0, self._canvas.current_page())
            if left % 2 == 1:
                left -= 1
            self._canvas.show_double(left)
            QTimer.singleShot(50, self._canvas.fit_width)
        else:
            # 책보기 종료 → 항상 세로 스크롤 모드로 복원
            self._view_mode = view_mode_label("scroll")
            if hasattr(self, "_view_cb"):
                _populate_view_mode_combo(self._view_cb, "scroll")
            self._restore_book_ui()
            self._canvas.show_scroll()
            # show_scroll() 내부가 책보기 zoom을 그대로 복원하므로 1.0 으로 덮어씀
            QTimer.singleShot(0, lambda: self._canvas.set_zoom(1.0))

    def _go_prev_page(self):
        if not self._doc.is_open:
            return
        if self._reflow_active:
            self._reflow_view.prev_page()
            return
        cur = self._canvas.current_page()
        view_mode = view_mode_id(getattr(self, "_view_mode", UI.VIEW_SINGLE))
        if view_mode == "segment":
            self._canvas.step_segment(False)
        elif view_mode in ("book", "double"):
            left = cur if cur % 2 == 0 else cur - 1
            self._canvas.show_double(max(0, left - 2))
        elif view_mode == "scroll":
            self._canvas.goto_in_scroll(max(0, cur - 1))
        else:
            self._canvas.show_page(max(0, cur - 1))

    def _go_next_page(self):
        if not self._doc.is_open:
            return
        if self._reflow_active:
            self._reflow_view.next_page()
            return
        cur = self._canvas.current_page()
        last = max(0, self._doc.page_count() - 1)
        view_mode = view_mode_id(getattr(self, "_view_mode", UI.VIEW_SINGLE))
        if view_mode == "segment":
            self._canvas.step_segment(True)
        elif view_mode in ("book", "double"):
            left = cur if cur % 2 == 0 else cur - 1
            self._canvas.show_double(min(max(0, last - 1), left + 2))
        elif view_mode == "scroll":
            self._canvas.goto_in_scroll(min(last, cur + 1))
        else:
            self._canvas.show_page(min(last, cur + 1))

    def _go_to_page_from_nav(self):
        if not self._doc.is_open or not hasattr(self, "_page_spin"):
            return
        target = max(0, min(self._doc.page_count() - 1, self._page_spin.value() - 1))
        if self._reflow_active:
            self._reflow_view.go_to_page(target)
            return
        view_mode = view_mode_id(getattr(self, "_view_mode", UI.VIEW_SINGLE))
        if view_mode == "segment":
            self._canvas.show_segment(target, 0, 2)
        elif view_mode in ("book", "double"):
            left = target if target % 2 == 0 else target - 1
            self._canvas.show_double(max(0, left))
        elif view_mode == "scroll":
            self._canvas.goto_in_scroll(target)
        else:
            self._canvas.show_page(target)

    def _fit_width(self):
        if self._reflow_active:
            return
        self._canvas.fit_width()

    def _actual_size(self):
        if self._reflow_active:
            return
        self._canvas.set_zoom(1.0)

    def _apply_pending(self):
        if not self._doc.is_open:
            return
        if not self._canvas.commit_all_pending():
            QMessageBox.warning(
                self,
                "적용 오류",
                "일부 미확정 어노테이션을 PDF에 적용하지 못했습니다. 문제 항목을 확인한 뒤 다시 시도하세요.",
            )

    def _discard_pending(self):
        if not self._doc.is_open:
            return
        self._canvas.discard_all_pending()

    def _request_app_close(self):
        self._app_close_requested = True
        self.close()

    def _add_action(self, menu, text, slot, shortcut=None, action_id=None):
        act = QAction(text, self)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        act.triggered.connect(slot)
        menu.addAction(act)
        if action_id:
            self._actions[action_id] = act
        return act

    # ── 파일 동작 ────────────────────────────────────────────────────
    def _enter_text_draft_mode(self):
        self._doc.close()
        self._text_draft.new_document()
        self._text_draft_active = True
        self._central_stack.setCurrentWidget(self._text_draft)
        self._annot_bar.setVisible(False)
        if hasattr(self, "_view_toolbar"):
            self._view_toolbar.setVisible(False)
        if hasattr(self, "_doc_toolbar"):
            self._doc_toolbar.setVisible(False)
        self._page_lbl.setText("")
        self._pending_lbl.setText("")
        self._status_lbl.setText("새 문서 작성 모드")
        self.setWindowTitle(_cfg.window_title("새 문서 작성"))
        self._on_text_draft_cursor_changed(1, 1)

    def _leave_text_draft_mode(self):
        self._text_draft_active = False
        self._central_stack.setCurrentWidget(self._tab_widget)
        self._annot_bar.setVisible(True)
        if hasattr(self, "_view_toolbar"):
            self._view_toolbar.setVisible(True)
        if hasattr(self, "_doc_toolbar"):
            self._doc_toolbar.setVisible(True)

    def _exit_text_draft_mode_requested(self):
        if not self._text_draft_active:
            return
        if not self._confirm_discard():
            return
        self._leave_text_draft_mode()
        self._page_lbl.setText("")
        self._pending_lbl.setText("")
        self._status_lbl.setText(" ")
        self.setWindowTitle(_cfg.window_title())

    def _enter_reflow_mode(self, start_page: int | None = None, force: bool = False):
        if not self._doc.is_open:
            return
        start = self._canvas.current_page() if start_page is None else int(start_page)
        self._reflow_active = True
        self._central_stack.setCurrentWidget(self._reflow_view)
        self._annot_bar.setVisible(False)
        self._reflow_view.load_document(
            self._doc.fitz_doc(), self._doc.path, start_page=start, force=force
        )

    def _leave_reflow_mode(self, target_page: int | None = None) -> int:
        page = (
            self._reflow_view.current_page()
            if target_page is None
            else int(target_page)
        )
        self._reflow_active = False
        self._central_stack.setCurrentWidget(self._tab_widget)
        self._annot_bar.setVisible(True)
        return max(0, page)

    def _save_text_draft(self, override_path=None) -> bool:
        path = override_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self, "다른 이름으로 저장", "", "PDF 파일 (*.pdf)"
            )
            if not path:
                return False
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            self._text_draft.export_pdf(path)
        except Exception as e:
            QMessageBox.critical(self, "저장 오류", str(e))
            return False
        if not self._doc.open(path):
            QMessageBox.critical(self, "오류", f"생성한 PDF를 열 수 없습니다.\n{path}")
            return False
        self._settings.add_recent(path)
        self._settings.save()
        self._status_lbl.setText(f"새 문서 저장 완료: {path}")
        return True

    def _new(self):
        if not self._confirm_discard():
            return
        self._enter_text_draft_mode()

    _IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".tif", ".webp", ".gif"}

    _HWP_EXTS = {".hwp", ".hwpx"}
    _WORD_EXTS = {".docx"}

    def _open(self):
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "파일 열기",
            "",
            "지원 파일 (*.pdf *.png *.jpg *.jpeg *.bmp *.tiff *.tif *.webp *.gif *.hwp *.hwpx *.docx);;"
            "PDF 파일 (*.pdf);;"
            "한글 파일 (*.hwp *.hwpx);;"
            "Word 파일 (*.docx);;"
            "이미지 파일 (*.png *.jpg *.jpeg *.bmp *.tiff *.tif *.webp *.gif)",
        )
        if not path:
            return
        ext = Path(path).suffix.lower()
        if ext in self._WORD_EXTS:
            self._open_docx_as_pdf(path)
            return
        if ext in self._HWP_EXTS:
            self._open_hwp_document(path)
            return

        # ── Magika 파일 타입 검증 ────────────────────────────────
        try:
            from utils.file_type import check_mismatch, FileCheckResult

            result = check_mismatch(path)
            if result.severity == FileCheckResult.BLOCK:
                QMessageBox.critical(self, "파일 열기 차단", result.message)
                return  # 완전 차단 — 열지 않음
            elif result.severity == FileCheckResult.ASK:
                btn = QMessageBox.question(
                    self,
                    "파일 형식 불일치",
                    result.message,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if btn == QMessageBox.StandardButton.Yes:
                    ok = self._doc.open(path)
                    if not ok:
                        QMessageBox.critical(
                            self, "오류", f"PDF를 열 수 없습니다:\n{path}"
                        )
                        return
                    self._settings.add_recent(path)
                    self._settings.save()
                    return
                # No → 이미지로 그냥 열기 (아래 흐름 계속)
            elif result.severity == FileCheckResult.WARN:
                QMessageBox.warning(self, "파일 형식 경고", result.message)
        except Exception:
            pass  # Magika 미설치 또는 오류 → 무시하고 계속

        if ext in self._IMAGE_EXTS:
            ok = self._doc.open_image(path)
            if not ok:
                QMessageBox.critical(self, "오류", f"이미지를 열 수 없습니다:\n{path}")
                return
        else:
            # ── PDF 내부 악성 콘텐츠 스캔 ────────────────────────────
            try:
                from utils.pdf_scanner import scan as _pdf_scan

                scan_result = _pdf_scan(path)
                if not scan_result.is_clean:
                    btn = QMessageBox.warning(
                        self,
                        "PDF 보안 경고",
                        scan_result.summary(),
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    if btn != QMessageBox.StandardButton.Yes:
                        return
            except Exception:
                pass  # 스캔 실패해도 열기는 계속

            ok = self._doc.open(path)
            if not ok:
                QMessageBox.critical(
                    self, "오류", f"PDF 파일을 열 수 없습니다:\n{path}"
                )
                return
        self._settings.add_recent(path)
        self._settings.save()

    def _open_in_new_tab(self):
        """새 탭에서 파일을 열기."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "새 탭에서 열기",
            "",
            "PDF 파일 (*.pdf);;이미지 파일 (*.png *.jpg *.jpeg *.bmp *.tiff *.tif *.webp *.gif)",
        )
        if not path:
            return
        # ── Magika 위장 탐지 ─────────────────────────────────────────
        try:
            from utils.file_type import check_mismatch, FileCheckResult

            result = check_mismatch(path)
            if result.severity == FileCheckResult.BLOCK:
                QMessageBox.critical(self, "파일 열기 차단", result.message)
                return
            elif result.severity == FileCheckResult.WARN:
                QMessageBox.warning(self, "파일 형식 경고", result.message)
        except Exception:
            pass
        # ── PDF 내부 악성 콘텐츠 스캔 ───────────────────────────────
        ext = Path(path).suffix.lower()
        if ext not in self._IMAGE_EXTS:
            try:
                from utils.pdf_scanner import scan as _pdf_scan

                scan_result = _pdf_scan(path)
                if not scan_result.is_clean:
                    btn = QMessageBox.warning(
                        self,
                        "PDF 보안 경고",
                        scan_result.summary(),
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    if btn != QMessageBox.StandardButton.Yes:
                        return
            except Exception:
                pass
        self._new_tab(path)

    # ── HWP 탭 헬퍼 ───────────────────────────────────────────────────────

    def _open_docx_as_pdf(self, path: str):
        """DOCX는 LibreOffice로 PDF 변환해서 원본 레이아웃에 가깝게 연다."""
        from ui.hwp_panel import _find_soffice
        import tempfile, subprocess, shutil

        soffice = _find_soffice()
        if not soffice:
            from ui.setup_dialogs import LibreOfficeSetupDialog

            dlg = LibreOfficeSetupDialog(parent=self)
            dlg.exec()
            soffice = _find_soffice()
            if not soffice:
                return

        stem = Path(path).stem
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                result = subprocess.run(
                    [
                        soffice,
                        "--headless",
                        "--norestore",
                        "--nofirststartwizard",
                        "--convert-to",
                        "pdf",
                        "--outdir",
                        tmpdir,
                        path,
                    ],
                    capture_output=True,
                    timeout=120,
                )
                pdf_tmp = os.path.join(tmpdir, f"{stem}.pdf")
                if result.returncode != 0 or not os.path.isfile(pdf_tmp):
                    err = result.stderr.decode("utf-8", errors="replace")
                    QMessageBox.warning(
                        self, "DOCX 열기 실패", err or "LibreOffice PDF 변환 실패"
                    )
                    return
                pdf_path = os.path.join(
                    tempfile.gettempdir(), f"docx2pdf_{stem}_{os.getpid()}.pdf"
                )
                shutil.copy2(pdf_tmp, pdf_path)
            self._new_tab(pdf_path, source="hwp_export", temp_path=pdf_path)
            self._status_lbl.setText(f"DOCX→PDF 변환 완료: {pdf_path}")
        except Exception as e:
            QMessageBox.warning(self, "DOCX 열기 실패", str(e))

    def _is_hwp_tab(self, widget_idx: int) -> bool:
        """widget_idx 위치의 탭이 HWP 패널 탭인지 확인."""
        from ui.hwp_panel import HwpPanel

        return isinstance(self._tab_widget.widget(widget_idx), HwpPanel)

    def _pdf_tab_idx(self, widget_idx: int) -> int:
        """widget_idx → self._tabs 리스트 인덱스.
        HWP 탭은 self._tabs에 포함되지 않으므로, 그 이전 HWP 탭 수를 뺀다."""
        from ui.hwp_panel import HwpPanel

        return sum(
            1
            for i in range(widget_idx)
            if not isinstance(self._tab_widget.widget(i), HwpPanel)
        )

    def _open_hwp_document(self, path: str):
        """HWP/HWPX/DOCX 파일을 메인 창의 탭으로 표시."""
        from ui.hwp_panel import HwpPanel

        # 이미 같은 파일 탭이 열려있으면 전환
        for i in range(self._tab_widget.count()):
            w = self._tab_widget.widget(i)
            if isinstance(w, HwpPanel) and w.current_path() == path:
                self._tab_widget.setCurrentIndex(i)
                return

        panel = HwpPanel(self)

        # PDF 변환 완료 시 새 PDF 탭으로 오픈
        panel.pdf_export_ready.connect(self._open_pdf_from_hwp)

        tab_name = Path(path).name
        idx = self._tab_widget.addTab(panel, f"📝 {tab_name}")
        self._attach_tab_close_btn(idx)
        self._tab_widget.tabBar().setVisible(True)
        self._tab_widget.setCurrentIndex(idx)

        # 파일 로드 (WASM 초기화 후 자동으로 열림)
        panel.load_file(path)

    def _open_pdf_from_hwp(self, pdf_path: str):
        """HWP→PDF 변환 완료 후 새 PDF 탭에서 오픈."""
        self._new_tab(pdf_path, source="hwp_export", temp_path=pdf_path)
        self._status_lbl.setText(f"HWP→PDF 변환 완료: {pdf_path}")

    def _open_as_draft_document(self, html_body: str):
        """DocViewerDialog에서 전달된 HTML을 편집 가능한 새 문서로 열기."""
        if not self._confirm_discard():
            return
        self._enter_text_draft_mode()
        editor = self._text_draft.editor()
        editor.setHtml(html_body)

        # HTML의 폰트 크기가 작을 수 있으므로 전체 텍스트에 기본 크기 적용
        # bold/italic/underline은 mergeCharFormat으로 유지됨
        from PySide6.QtGui import QTextCharFormat, QTextCursor

        base_font = self._text_draft._base_font
        fmt = QTextCharFormat()
        fmt.setFontFamily(base_font.family())
        fmt.setFontPointSize(float(base_font.pointSize()))
        cursor = editor.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeCharFormat(fmt)
        cursor.clearSelection()
        editor.setTextCursor(cursor)

        editor.document().setModified(False)
        self._status_lbl.setText("새 문서 작성 모드  -  불러옴")

    def _open_pdf_from_bytes(self, pdf_bytes: bytes, source_path: str = ""):
        """DocViewerDialog에서 변환된 PDF 바이트를 에디터에 새 문서로 열기."""
        import tempfile, os

        # 임시 파일에 쓴 뒤 fitz로 열기 (메모리 스트림 직접 지원은 document.py 수정 불필요)
        suffix = Path(source_path).stem if source_path else "document"
        tmp = tempfile.NamedTemporaryFile(
            suffix=".pdf", prefix=f"{suffix}_", delete=False
        )
        try:
            tmp.write(pdf_bytes)
            tmp.flush()
            tmp.close()
            ok = self._doc.open(tmp.name)
            if ok:
                self._settings.add_recent(tmp.name)
                self._settings.save()
                self._status_lbl.setText(f"PDF 변환 완료: {Path(source_path).name}")
            else:
                QMessageBox.critical(self, "열기 오류", "PDF를 열 수 없습니다.")
                os.unlink(tmp.name)
        except Exception as e:
            QMessageBox.critical(self, "열기 오류", f"오류:\n{e}")
            try:
                os.unlink(tmp.name)
            except Exception:
                pass

    def _save(self):
        if self._text_draft_active:
            self._save_text_draft(None)
            return
        if not self._doc.is_open:
            return
        if not self._doc.path:
            self._save_as()
        else:
            self._do_save(None)

    def _do_save(self, override_path=None):
        """실제 저장 처리. dual copy 옵션 + 미확정 어노테이션 처리."""
        import shutil

        n = self._canvas.pending_layer().count()
        if n > 0:
            from PySide6.QtWidgets import QMessageBox

            msg = QMessageBox(self)
            msg.setWindowTitle("미확정 어노테이션")
            msg.setText(
                f"미확정 어노테이션이 {n}개 있습니다.\n"
                "저장 시 PDF에 포함할지 선택하세요."
            )
            btn_apply = msg.addButton(
                "PDF에 적용 후 저장", QMessageBox.ButtonRole.AcceptRole
            )
            msg.addButton(
                "그대로 저장 (미포함)", QMessageBox.ButtonRole.DestructiveRole
            )
            btn_cancel = msg.addButton("취소", QMessageBox.ButtonRole.RejectRole)
            msg.setDefaultButton(btn_apply)
            msg.exec()
            clicked = msg.clickedButton()
            if clicked == btn_cancel:
                return False
            if clicked == btn_apply and not self._canvas.commit_all_pending():
                QMessageBox.warning(
                    self,
                    "적용 오류",
                    "일부 미확정 어노테이션을 PDF에 적용하지 못했습니다. 문제 항목을 확인한 뒤 다시 저장하세요.",
                )
                return False

        target = override_path or self._doc.path
        if self._settings.save_dual_copy and target:
            src = Path(target)
            if src.exists():
                backup = src.with_stem(src.stem + "_original")
                try:
                    shutil.copy2(src, backup)
                    self._status_lbl.setText(f"백업 생성: {backup.name}")
                except Exception as e:
                    print(f"[MainWindow] 백업 오류: {e}")
        try:
            self._doc.save(override_path)
            self._clear_autosave()
            self._status_lbl.setText(f"저장 완료: {self._doc.path}")
            return True
        except Exception as e:
            QMessageBox.critical(self, "저장 오류", f"저장에 실패했습니다:\n{e}")
            return False

    def _save_as(self):
        if self._text_draft_active:
            self._save_text_draft(None)
            return
        if not self._doc.is_open:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "다른 이름으로 저장", "", "PDF 파일 (*.pdf)"
        )
        if path:
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
            self._do_save(path)

    def _is_text_pdf(self) -> bool:
        """PDF에 내장 텍스트가 있는지 확인 (최대 5페이지 샘플링)."""
        fitz_doc = self._doc.fitz_doc()
        n = min(5, fitz_doc.page_count)
        for i in range(n):
            if fitz_doc[i].get_text("text").strip():
                return True
        return False

    def _export_ocr_docx(self):
        """OCR로 추출된 텍스트를 DOCX 파일로 저장."""
        if not self._doc.is_open:
            return
        # OCR 결과 확인
        pages_text = {}
        if self._ocr_panel is not None:
            pages_text = getattr(self._ocr_panel, "pages_text", {})
        if not pages_text:
            QMessageBox.information(
                self,
                "OCR 결과 없음",
                "OCR 추출 결과가 없습니다.\n\n"
                "Ctrl+Shift+O 를 눌러 OCR 텍스트 추출을 먼저 실행한 뒤\n"
                "다시 시도해 주세요.",
            )
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "OCR 결과를 Word로 저장", "", "Word 문서 (*.docx)"
        )
        if not path:
            return
        try:
            self._exporter.ocr_to_docx(pages_text, path)
            self._status_lbl.setText(f"OCR→DOCX 저장: {path}")
            QMessageBox.information(
                self,
                "저장 완료",
                f"OCR 추출 텍스트를 Word 파일로 저장했습니다:\n{path}",
            )
        except PermissionError:
            QMessageBox.warning(
                self,
                "저장 실패",
                f"파일을 저장할 수 없습니다:\n{path}\n\n"
                "해당 파일이 Word에서 열려 있으면 먼저 닫아 주세요.",
            )
            self._status_lbl.setText("OCR→DOCX 저장 실패 (파일 사용 중)")
        except Exception:
            import traceback

            QMessageBox.critical(
                self,
                "저장 오류",
                f"저장 중 오류가 발생했습니다:\n{traceback.format_exc()}",
            )
            self._status_lbl.setText("OCR→DOCX 저장 실패")

    def _export_hwp(self):
        if not self._doc.is_open:
            return
        if self._doc.is_image_doc or not self._is_text_pdf():
            if self._doc.is_image_doc:
                msg = (
                    "스캔 이미지 기반 PDF는 HWP로 바로 내보낼 수 없습니다.\n\n"
                    "OCR 텍스트 추출(Ctrl+Shift+O)을 먼저 실행한 뒤\n"
                    "다시 HWP로 내보내 주세요."
                )
            else:
                msg = (
                    "이 PDF는 텍스트 층이 없습니다 (스캔 문서 가능성).\n"
                    "OCR 텍스트 추출(Ctrl+Shift+O)을 먼저 실행한 뒤\n"
                    "다시 HWP로 내보내 주세요."
                )
            QMessageBox.information(self, "내보내기 안내", msg)
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "한글(HWP)로 내보내기", "", "한글 문서 (*.hwp)"
        )
        if not path:
            return

        self._status_lbl.setText("HWP 변환 중… 잠시 기다려 주세요.")
        QApplication.processEvents()

        try:
            self._exporter.to_hwp(self._doc.fitz_doc(), path)
            self._status_lbl.setText(f"HWP 내보냄: {path}")
            QMessageBox.information(
                self, "HWP 내보내기 완료", f"한글 파일로 저장되었습니다:\n{path}"
            )
        except RuntimeError as e:
            QMessageBox.critical(self, "HWP 내보내기 오류", str(e))
            self._status_lbl.setText("HWP 내보내기 실패")
        except Exception:
            import traceback

            QMessageBox.critical(
                self,
                "HWP 내보내기 오류",
                f"변환 중 오류가 발생했습니다:\n{traceback.format_exc()}",
            )
            self._status_lbl.setText("HWP 내보내기 실패")

    def _export_docx(self):
        if not self._doc.is_open:
            return
        if self._doc.is_image_doc or not self._is_text_pdf():
            msg = (
                "스캔 이미지(JPG/PNG 기반)와 같은 문서\n"
                "Word로 바로 내보낼 수 없습니다.\n\n"
                "‘OCR 텍스트 추출’(Ctrl+Shift+O)을 먼저 실행한 뒤\n"
                "다시 Word로 내보내 주세요."
                if self._doc.is_image_doc
                else "이 PDF는 텍스트 층이 없습니다 (스캔 문서 가능성).\n"
                "Word로 바로 내보낼 수 없어 내용이 비어 있을 수 있습니다.\n\n"
                "‘OCR 텍스트 추출’(Ctrl+Shift+O)을 먼저 실행한 뒤\n"
                "다시 Word로 내보내 주세요."
            )
            QMessageBox.information(self, "내보내기 안내", msg)
            return
        # 구조 보존 여부 선택 (커스텀 버튼 텍스트)
        dlg = QMessageBox(self)
        dlg.setWindowTitle("Word 내보내기 방식")
        dlg.setText("내보내기 방식을 선택하세요.")
        dlg.setInformativeText(
            '테이블·볼드·이탤릭·제목 스타일을 보존하려면\n"구조 보존"을 선택하세요.'
        )
        btn_structure = dlg.addButton(
            "구조 보존 (권장)", QMessageBox.ButtonRole.AcceptRole
        )
        btn_basic = dlg.addButton("기본 (텍스트만)", QMessageBox.ButtonRole.ActionRole)
        dlg.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        dlg.setDefaultButton(btn_structure)
        dlg.exec()

        clicked = dlg.clickedButton()
        if clicked is None or clicked.text() == "취소":
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Word로 내보내기", "", "Word 문서 (*.docx)"
        )
        if path:
            try:
                if clicked is btn_structure:
                    self._exporter.to_docx_hq(self._doc.fitz_doc(), path)
                    self._status_lbl.setText(f"DOCX(고품질) 내보냄: {path}")
                else:
                    self._exporter.to_docx(self._doc.fitz_doc(), path)
                    self._status_lbl.setText(f"DOCX 내보냄: {path}")
            except PermissionError:
                QMessageBox.warning(
                    self,
                    "DOCX 저장 실패",
                    f"파일을 저장할 수 없습니다:\n{path}\n\n"
                    "해당 파일이 Word 또는 다른 프로그램에서 열려 있으면\n"
                    "먼저 닫은 뒤 다시 시도해 주세요.",
                )
                self._status_lbl.setText("DOCX 내보내기 실패 (파일 사용 중)")
            except Exception:
                import traceback

                QMessageBox.critical(
                    self,
                    "DOCX 내보내기 오류",
                    f"변환 중 오류가 발생했습니다:\n{traceback.format_exc()}",
                )
                self._status_lbl.setText("DOCX 내보내기 실패")

    def _export_md(self):
        if not self._doc.is_open:
            return
        if self._doc.is_image_doc or not self._is_text_pdf():
            msg = (
                "스캔 이미지(JPG/PNG 기반)와 같은 문서\n"
                "Markdown으로 바로 내보낼 수 없습니다.\n\n"
                "‘OCR 텍스트 추출’(Ctrl+Shift+O)을 먼저 실행한 뒤\n"
                "다시 Markdown으로 내보내 주세요."
                if self._doc.is_image_doc
                else "이 PDF는 텍스트 층이 없습니다 (스캔 문서 가능성).\n"
                "Markdown으로 바로 내보낼 수 없어 내용이 비어 있을 수 있습니다.\n\n"
                "‘OCR 텍스트 추출’(Ctrl+Shift+O)을 먼저 실행한 뒤\n"
                "다시 Markdown으로 내보내 주세요."
            )
            QMessageBox.information(self, "Markdown 내보내기 안내", msg)
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Markdown으로 내보내기", "", "Markdown (*.md)"
        )
        if path:
            self._exporter.to_markdown(self._doc.fitz_doc(), path)
            self._status_lbl.setText(f"MD 내보냄: {path}")

    def _export_md_with_tables(self):
        if not self._doc.is_open:
            return
        if self._doc.is_image_doc or not self._is_text_pdf():
            QMessageBox.information(
                self,
                "Markdown (테이블 포함) 내보내기 안내",
                "텍스트 층이 없는 문서입니다.\nOCR 텍스트 추출을 먼저 실행한 뒤 다시 시도해 주세요.",
            )
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Markdown (테이블 포함)으로 내보내기", "", "Markdown (*.md)"
        )
        if path:
            self._exporter.to_markdown_with_tables(self._doc.fitz_doc(), path)
            self._status_lbl.setText(f"MD(테이블) 내보냄: {path}")

    def _img_to_pdf(self):
        from ui.dialogs.image_to_pdf_dialog import ImageToPdfDialog

        dlg = ImageToPdfDialog(self)
        if dlg.exec() and dlg.image_paths():
            path, _ = QFileDialog.getSaveFileName(
                self, "저장 경로", "", "PDF 파일 (*.pdf)"
            )
            if path:
                if not path.lower().endswith(".pdf"):
                    path += ".pdf"
                ImageToPdfDialog.convert(
                    dlg.image_paths(), path, dlg.page_size(), dlg.fit_to_page()
                )
                self._status_lbl.setText(f"변환 완료: {path}")
                if (
                    QMessageBox.question(
                        self,
                        "열기",
                        "변환된 PDF를 여시겠습니까?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    )
                    == QMessageBox.StandardButton.Yes
                ):
                    self._doc.open(path)

    def _export_image(self):
        if not self._doc.is_open:
            return
        from ui.dialogs.export_image_dialog import ExportImageDialog

        dlg = ExportImageDialog(self._doc, self._canvas.current_page(), self)
        if dlg.exec():
            dlg.export()
            self._status_lbl.setText("이미지 내보내기 완료")

    # ── PDF 유틸리티 ─────────────────────────────────────────────────

    def _export_flattened_image_pdf(self):
        if not self._doc.is_open:
            return
        default_name = "flattened_export.pdf"
        if self._doc.path:
            src = Path(self._doc.path)
            default_name = f"{src.stem}_flattened.pdf"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "플래튼하고 이미지 PDF로 내보내기",
            default_name,
            "PDF 파일 (*.pdf)",
        )
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            if (
                self._doc.path
                and Path(path).resolve() == Path(self._doc.path).resolve()
            ):
                raise ValueError(
                    "원본 PDF와 같은 경로로는 이미지 PDF를 내보낼 수 없습니다."
                )
            self._write_flattened_image_pdf(path)
        except Exception as e:
            QMessageBox.critical(
                self,
                "이미지 PDF 내보내기 오류",
                f"이미지 PDF를 만들지 못했습니다:\n{e}",
            )
            return
        self._status_lbl.setText(f"이미지 PDF 내보내기 완료: {path}")
        QMessageBox.information(
            self,
            "이미지 PDF 내보내기 완료",
            "현재 보이는 상태 그대로 새 이미지 PDF를 만들었습니다.\n"
            "텍스트 선택이나 검색은 원본 PDF와 다를 수 있습니다.",
        )

    def _write_flattened_image_pdf(self, path: str):
        import fitz

        out_doc = fitz.open()
        try:
            try:
                out_doc.set_metadata(
                    {
                        "title": "",
                        "author": "",
                        "subject": "",
                        "keywords": "",
                        "creator": "",
                        "producer": "",
                        "creationDate": "",
                        "modDate": "",
                        "trapped": "",
                    }
                )
            except Exception:
                pass
            export_zoom = 3.0
            for page_index in range(self._doc.page_count()):
                source_page = self._doc.fitz_page(page_index)
                image = self._render_flattened_page_image(page_index, export_zoom)
                image_bytes = self._qimage_to_png_bytes(image)
                out_page = out_doc.new_page(
                    width=source_page.rect.width, height=source_page.rect.height
                )
                out_page.insert_image(source_page.rect, stream=image_bytes)
            out_doc.save(path, garbage=4, deflate=True, deflate_images=True)
        finally:
            out_doc.close()

    def _render_flattened_page_image(self, page_index: int, zoom: float):
        import fitz
        from PySide6.QtGui import QPainter, QPixmap
        from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsScene
        from ui.canvas_view import _make_pending_item
        from utils.fitz_qt_bridge import pixmap_to_qimage

        page = self._doc.fitz_page(page_index)
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, annots=True)
        base_image = pixmap_to_qimage(pix)
        del pix

        pending_items = list(self._canvas.pending_layer().for_page(page_index))
        if not pending_items:
            return base_image

        scene = QGraphicsScene()
        bg_item = QGraphicsPixmapItem(QPixmap.fromImage(base_image))
        scene.addItem(bg_item)
        scene.setSceneRect(0, 0, base_image.width(), base_image.height())

        for pending in pending_items:
            item = _make_pending_item(pending, QPointF(0, 0), zoom)
            if item is None:
                continue
            item.setZValue(20)
            scene.addItem(item)

        out = base_image.copy()
        painter = QPainter(out)
        try:
            scene.render(painter)
        finally:
            painter.end()
        return out

    def _qimage_to_png_bytes(self, image) -> bytes:
        from PySide6.QtCore import QByteArray, QBuffer, QIODevice

        buffer = QByteArray()
        device = QBuffer(buffer)
        if not device.open(QIODevice.OpenModeFlag.WriteOnly):
            raise RuntimeError("이미지를 PNG 버퍼로 열지 못했습니다.")
        try:
            if not image.save(device, "PNG"):
                raise RuntimeError("이미지를 PNG로 저장하지 못했습니다.")
        finally:
            device.close()
        return bytes(buffer)

    def _prepare_annots_export(self) -> bool:
        if not self._doc.is_open:
            return False
        pending_n = self._canvas.pending_layer().count()
        if pending_n <= 0:
            return True
        msg = QMessageBox(self)
        msg.setWindowTitle("미확정 어노테이션")
        msg.setText(
            f"미확정 어노테이션 {pending_n}개가 있습니다.\n"
            "저장 시 PDF에 포함할지 선택하세요."
        )
        btn_apply = msg.addButton(
            "PDF에 적용 후 저장", QMessageBox.ButtonRole.AcceptRole
        )
        msg.addButton("그대로 저장 (미포함)", QMessageBox.ButtonRole.ActionRole)
        btn_cancel = msg.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(btn_apply)
        msg.exec()
        clicked = msg.clickedButton()
        if clicked == btn_cancel:
            return False
        if clicked == btn_apply and not self._canvas.commit_all_pending():
            QMessageBox.warning(
                self,
                "적용 오류",
                "일부 미확정 어노테이션을 PDF에 적용하지 못했습니다. 문제 항목을 확인한 뒤 다시 시도하세요.",
            )
            return False
        return True

    def _export_fdf(self):
        if not self._prepare_annots_export():
            return
        path, _ = QFileDialog.getSaveFileName(self, "FDF ", "", "FDF  (*.fdf)")
        if not path:
            return
        if not path.lower().endswith(".fdf"):
            path += ".fdf"
        self._exporter.export_fdf(self._doc.fitz_doc(), path)
        self._status_lbl.setText(f"FDF 저장: {path}")

    def _export_xfdf(self):
        if not self._prepare_annots_export():
            return
        path, _ = QFileDialog.getSaveFileName(self, "XFDF ", "", "XFDF  (*.xfdf)")
        if not path:
            return
        if not path.lower().endswith(".xfdf"):
            path += ".xfdf"
        self._exporter.export_xfdf(self._doc.fitz_doc(), path)
        self._status_lbl.setText(f"XFDF 저장: {path}")

    def _compress_pdf(self):
        if not self._doc.is_open:
            return
        from ui.dialogs.compress_pdf_dialog import CompressPdfDialog

        dlg = CompressPdfDialog(self._doc.fitz_doc(), self._doc.path, self)
        dlg.exec()

    def _image_pdf_merge(self):
        from ui.dialogs.image_pdf_merge_dialog import ImagePdfMergeDialog

        ImagePdfMergeDialog(self).exec()

    def _split_by_size(self):
        if not self._doc.is_open:
            return
        from ui.dialogs.split_by_size_dialog import SplitBySizeDialog

        dlg = SplitBySizeDialog(self._doc.fitz_doc(), self._doc.path, self)
        dlg.exec()

    # ── 페이지 동작 ──────────────────────────────────────────────────
    def _insert_blank(self):
        if not self._doc.is_open:
            return
        self._doc.insert_blank_page(self._canvas.current_page() + 1)

    def _insert_img_page(self):
        if not self._doc.is_open:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "이미지 선택", "", "이미지 (*.png *.jpg *.jpeg *.bmp *.webp *.tiff)"
        )
        if path:
            self._doc.insert_image_as_page(self._canvas.current_page() + 1, path)

    def _delete_page(self):
        if not self._doc.is_open or self._doc.page_count() <= 1:
            return
        idx = self._canvas.current_page()
        if (
            QMessageBox.question(
                self,
                "페이지 삭제",
                f"페이지 {idx + 1}을 삭제하시겠습니까?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self._doc.delete_page(idx)

    def _crop_page(self):
        if not self._doc.is_open:
            return
        from ui.dialogs.crop_dialog import CropDialog

        idx = self._canvas.current_page()
        page = self._doc.fitz_page(idx)
        dlg = CropDialog(page, zoom=self._canvas.zoom(), parent=self)
        if dlg.exec() and dlg.crop_rect():
            self._doc.crop_page(idx, dlg.crop_rect())
            self._canvas.refresh_page()

    def _rotate_cw(self):
        if self._doc.is_open:
            self._doc.rotate_page(self._canvas.current_page(), 90)
            self._renderer.invalidate(self._canvas.current_page())
            self._canvas.refresh_page()

    def _rotate_ccw(self):
        if self._doc.is_open:
            self._doc.rotate_page(self._canvas.current_page(), -90)
            self._renderer.invalidate(self._canvas.current_page())
            self._canvas.refresh_page()

    def _split_pdf(self):
        if not self._doc.is_open:
            return
        from ui.dialogs.split_pdf_dialog import SplitPdfDialog

        dlg = SplitPdfDialog(self._doc.page_count(), self)
        if dlg.exec():
            dlg.split(self._doc.fitz_doc())

    def _merge_pdf(self):
        from ui.dialogs.merge_pdf_dialog import MergePdfDialog

        MergePdfDialog(self).exec()

    # ── 구성 ─────────────────────────────────────────────────────────
    def _add_watermark(self):
        if not self._doc.is_open:
            return
        from ui.dialogs.watermark_dialog import WatermarkDialog

        dlg = WatermarkDialog(self)
        if dlg.exec():
            fitz_doc = self._doc.fitz_doc()
            pages = (
                list(range(fitz_doc.page_count))
                if dlg.all_pages()
                else [self._canvas.current_page()]
            )
            if dlg.mode() == "image":
                if not dlg.image_path():
                    QMessageBox.warning(self, "오류", "이미지 파일을 먼저 선택하세요.")
                    return
                WatermarkDialog.apply_image(
                    fitz_doc, dlg.image_path(), dlg.image_scale(), dlg.angle(), pages
                )
            else:
                WatermarkDialog.apply_text(
                    fitz_doc,
                    dlg.text(),
                    dlg.font_size(),
                    dlg.opacity(),
                    dlg.angle(),
                    dlg.color(),
                    pages,
                )
            self._renderer.invalidate_all()
            self._canvas.refresh_page()
            self._status_lbl.setText("워터마크 추가 완료")

    def _header_footer(self):
        if not self._doc.is_open:
            return
        from ui.dialogs.header_footer_dialog import HeaderFooterDialog

        dlg = HeaderFooterDialog(self)
        if dlg.exec():
            HeaderFooterDialog.apply(
                self._doc.fitz_doc(),
                dlg.header_text(),
                dlg.footer_text(),
                dlg.hdr_margin(),
                dlg.ftr_margin(),
                dlg.font_size(),
            )
            self._renderer.invalidate_all()
            self._canvas.refresh_page()
            self._status_lbl.setText("머리글/바닥글 적용 완료")

    # ── 일반 텍스트 에디터 ────────────────────────────────────────────────
    def _open_text_editor(self):
        """독립 텍스트 에디터 창 열기 (메모장 스타일, 비모달)."""
        from ui.dialogs.simple_text_editor import SimpleTextEditor

        if self._simple_text_editor is None:
            ed = SimpleTextEditor(parent=None)
            ed.destroyed.connect(lambda *_: setattr(self, "_simple_text_editor", None))
            self._simple_text_editor = ed
        self._simple_text_editor.show()
        self._simple_text_editor.raise_()
        self._simple_text_editor.activateWindow()

    def _text_editor(self):
        if not self._doc.is_open:
            return
        from ui.dialogs.text_editor_dialog import TextEditorDialog

        dlg = TextEditorDialog(self._doc.fitz_doc(), self._canvas.current_page(), self)
        dlg.exec()
        if dlg.was_applied():
            self._doc.mark_dirty()
            self._renderer.invalidate_all()
            self._canvas.refresh_page()
            self._status_lbl.setText("텍스트 수정 완료 — 저장해 주세요.")

    # ── 텍스트 찾아 교체 ────────────────────────────────────────────────
    def _text_replace(self):
        if not self._doc.is_open:
            return
        from ui.dialogs.text_replace_dialog import TextReplaceDialog

        dlg = TextReplaceDialog(self._doc.fitz_doc(), self._canvas.current_page(), self)
        dlg.exec()
        if dlg.replaced_count() > 0:
            self._doc.mark_dirty()
            self._renderer.invalidate_all()
            self._canvas.refresh_page()
            self._status_lbl.setText(
                f"텍스트 {dlg.replaced_count()}군데 교체 완료 — 저장해 주세요."
            )

    # ── 기본 설정 ────────────────────────────────────────────────────────
    def _open_preferences(self):
        from ui.dialogs.preferences_dialog import PreferencesDialog

        dlg = PreferencesDialog(self._settings, self)
        if dlg.exec():
            self._canvas.set_settings(self._settings)
            self._apply_dict_settings()
            if self._dict_window is not None:
                if hasattr(self._dict_window, "_apply_font"):
                    self._dict_window._apply_font()
                if hasattr(self._dict_window, "reload_sources"):
                    self._dict_window.reload_sources()

    def _open_dict_window(self, word: str = ""):
        """사전 창을 싱글톤으로 열고 word를 검색."""
        from ui.dict_window import DictWindow

        if self._dict_window is None:
            self._dict_window = DictWindow(settings=self._settings, parent=None)
        if word:
            self._dict_window.lookup(word)
        else:
            self._dict_window.show()
            self._dict_window.raise_()
            self._dict_window.activateWindow()

    def _apply_dict_settings(self):
        """저장된 사전 설정 적용 (시작 시 자동 로드)."""
        from utils.dict_manager import dict_manager

        dm = dict_manager()
        online_mode = getattr(self._settings, "dict_online_mode", False)
        # 온라인 모드일 때는 로컬 파일 없이도 hover 감지가 동작해야 하므로 enabled = True
        dm.enabled = self._settings.dict_enabled or online_mode
        if self._settings.dict_path and self._settings.dict_enabled and not online_mode:
            ok, msg = dm.load(self._settings.dict_path)
            if not ok:
                self._settings.dict_path = ""
                self._settings.save()

    # ── 보기 ─────────────────────────────────────────────────────────
    def _undo(self):
        if self._text_draft_active:
            self._text_draft.editor().undo()
            return
        if not self._doc.is_open:
            return
        self._canvas.undo_last_annot()

    def _install_large_dock_titlebars(self):
        docks = [
            dock
            for dock in [
                getattr(self, "_ocr_panel", None),
                getattr(self, "_clip_dock", None),
                getattr(self, "_note_dock", None),
            ]
            if dock is not None
        ]
        for dock in docks:
            if dock.titleBarWidget() is not None:  # 이미 설치됨 → 건너뜀
                continue
            title = dock.windowTitle() or ""
            bar = QWidget(dock)
            layout = QHBoxLayout(bar)
            layout.setContentsMargins(10, 4, 4, 4)
            layout.setSpacing(4)

            label = QLabel(title, bar)
            label.setStyleSheet("font-weight: bold; font-size: 13px; color: #1e2532;")
            layout.addWidget(label)
            layout.addStretch(1)

            _dock_btn_style = (
                "QPushButton { font-size: 14px; font-weight: bold; color: #4b5563;"
                "  border: 1px solid #d1d5db; border-radius: 5px;"
                "  background: #ffffff; padding: 0px; }"
                "QPushButton:hover { background: #e5e7eb; color: #1e2532; border-color: #9ca3af; }"
                "QPushButton:pressed { background: #d1d5db; }"
            )
            _close_btn_style = (
                "QPushButton { font-size: 14px; font-weight: bold; color: #6b7280;"
                "  border: 1px solid #d1d5db; border-radius: 5px;"
                "  background: #ffffff; padding: 0px; }"
                "QPushButton:hover { background: #fee2e2; color: #dc2626; border-color: #fca5a5; }"
                "QPushButton:pressed { background: #fecaca; }"
            )

            float_btn = QPushButton("⧉", bar)
            float_btn.setToolTip("분리 / 도킹")
            float_btn.setFixedSize(28, 26)
            float_btn.setStyleSheet(_dock_btn_style)
            float_btn.clicked.connect(
                lambda checked=False, d=dock: d.setFloating(not d.isFloating())
            )
            layout.addWidget(float_btn)

            close_btn = QPushButton("✕", bar)
            close_btn.setToolTip("닫기")
            close_btn.setFixedSize(28, 26)
            close_btn.setStyleSheet(_close_btn_style)
            close_btn.clicked.connect(dock.hide)
            layout.addWidget(close_btn)

            bar.setStyleSheet(
                "QWidget { background: #f0f2f5; border-bottom: 1px solid #e0e3e8; }"
            )
            dock.setTitleBarWidget(bar)

    def _do_snapshot(self):
        """📷 찍기 버튼 — PDF 캔버스 캡처 → 스냅샷 창에 저장 후 자동 표시."""
        if not self._doc.is_open:
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.information(self, "스냅샷", "PDF 파일을 먼저 열어주세요.")
            return
        self._snapshot()
        # 스냅샷 창이 닫혀 있으면 열기
        if not self._clip_dock.isVisible():
            self._clip_dock.show()
            self._clip_dock.raise_()
        # 스냅샷 탭으로 전환
        self._clipboard_panel.show_snapshots()

    def _snapshot(self):
        """현재 화면을 PNG 스냅샷으로 저장하고 복사한다."""
        if not self._doc.is_open:
            return
        px = self._canvas.grab()
        self._clipboard_panel.add_snapshot(px)
        self._clipboard_guard = True
        QApplication.clipboard().setPixmap(px)
        self._clipboard_guard = False
        self._status_lbl.setText(
            "스냅샷 저장 완료 — 스냅샷 창에서 항목을 더블클릭하면 클립보드로 복사됩니다."
        )

    # ── 영역 캡처 ───────────────────────────────────────────────────
    def _start_region_capture(self):
        """영역 선택 캡처 모드 진입."""
        if not self._doc.is_open:
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.information(self, "영역 캡처", "PDF 파일을 먼저 열어주세요.")
            return
        self._canvas.start_region_capture()
        self._status_lbl.setText(
            "✂ 영역 캡처: 캔버스 위에서 드래그로 원하는 영역을 선택하세요."
        )
        # 스냅샷 창이 닫혀 있으면 열기
        if not self._clip_dock.isVisible():
            self._clip_dock.show()
            self._clip_dock.raise_()
        self._clipboard_panel.show_snapshots()

    def _on_region_captured(self, px: "QPixmap"):
        """영역 캡처 완료 시 스냅샷에 추가."""
        self._clipboard_panel.add_snapshot(px)
        self._clipboard_guard = True
        QApplication.clipboard().setPixmap(px)
        self._clipboard_guard = False
        self._status_lbl.setText(
            f"영역 캡처 완료 ({px.width()}×{px.height()}) — "
            "스냅샷 창에서 항목을 더블클릭하면 클립보드로 복사됩니다."
        )

    # ── 스냅샷 파일 저장 ────────────────────────────────────────────
    def _save_snapshot_to_file(self, px: "QPixmap"):
        """스냅샷을 PNG/JPG 파일로 저장."""
        from PySide6.QtWidgets import QFileDialog

        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "스냅샷 저장",
            "",
            "PNG 이미지 (*.png);;JPEG 이미지 (*.jpg *.jpeg);;모든 파일 (*)",
        )
        if not path:
            return
        # 확장자가 없으면 PNG 기본
        import os

        ext = os.path.splitext(path)[1].lower()
        if not ext:
            path += ".png"
            ext = ".png"
        fmt = "JPEG" if ext in (".jpg", ".jpeg") else "PNG"
        quality = 92 if fmt == "JPEG" else -1
        if px.save(path, fmt, quality):
            self._status_lbl.setText(f"스냅샷 저장 완료: {path}")
        else:
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.warning(
                self, "저장 실패", f"파일을 저장할 수 없습니다:\n{path}"
            )

    # ── 스냅샷 → PDF 삽입 ──────────────────────────────────────────
    def _insert_snapshot_to_pdf(self, px: "QPixmap"):
        """스냅샷을 현재 PDF 페이지 중앙에 이미지 어노테이션으로 삽입."""
        import os, tempfile
        import fitz
        from utils.pending_layer import PendingAnnotation

        if not self._doc.is_open:
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.information(self, "PDF 삽입", "PDF 파일을 먼저 열어주세요.")
            return

        # QPixmap → 임시 PNG 파일
        fd, tmp_path = tempfile.mkstemp(suffix=".png", prefix="snap_")
        os.close(fd)
        if not px.save(tmp_path, "PNG"):
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.warning(self, "PDF 삽입", "이미지 변환에 실패했습니다.")
            return
        self._snapshot_tmp_files.append(tmp_path)

        # 현재 페이지 크기(PDF point)에서 60% 크기 사각형을 중앙에 배치
        cur = self._canvas.current_page()
        page = self._doc.fitz_doc().load_page(cur)
        pw, ph = page.rect.width, page.rect.height

        # 이미지 비율 유지하여 최대 60% 영역에 맞춤
        img_ratio = px.width() / max(1, px.height())
        target_w = pw * 0.60
        target_h = target_w / img_ratio
        if target_h > ph * 0.60:
            target_h = ph * 0.60
            target_w = target_h * img_ratio

        x0 = (pw - target_w) / 2.0
        y0 = (ph - target_h) / 2.0
        frect = fitz.Rect(x0, y0, x0 + target_w, y0 + target_h)

        uid = self._canvas.pending_layer().next_uid()
        pa = PendingAnnotation(
            uid=uid,
            page_index=cur,
            tool_name="snapshot",
            annot_type="image",
            fitz_rect=frect,
            image_path=tmp_path,
        )
        self._canvas.pending_layer().add(pa)
        self._canvas.refresh_page()
        self._canvas.notify_pending_changed()
        self._status_lbl.setText(
            f"스냅샷이 페이지 {cur + 1}에 삽입됐습니다. "
            '"변경사항 PDF에 적용"으로 저장하세요.'
        )

    # ── 스냅샷 비교 ─────────────────────────────────────────────────
    def _open_snapshot_compare(self, snapshots: list):
        """스냅샷 비교 다이얼로그 열기."""
        from ui.dialogs.snapshot_compare_dialog import SnapshotCompareDialog

        dlg = SnapshotCompareDialog(snapshots, self)
        dlg.exec()

    def _show_snapshot_panel(self):
        self._toggle_snapshot_panel()
        self._clipboard_panel.show_snapshots()

    def _show_clipboard_panel(self):
        self._clip_dock.show()
        self._clip_dock.raise_()
        self._clipboard_panel.show_clipboard()

    def _toggle_clipboard_panel(self):
        visible = not self._clip_dock.isVisible()
        self._clip_dock.setVisible(visible)
        if visible:
            self._clip_dock.raise_()
            self._clipboard_panel.show_snapshots()

    def _open_calculator(self, mode: int = 0, legal_tab: int | None = None):
        from ui.dialogs.calculator_dialog import CalculatorDialog

        dlg = CalculatorDialog(mode, self)
        if mode == CalculatorDialog.MODE_LEGAL and legal_tab is not None:
            legal = dlg.legal_widget()
            if legal is not None:
                legal.set_tab(legal_tab)
        dlg.exec()

    def _print_windows(self):
        if not self._doc.is_open:
            return
        import os
        import tempfile
        from pathlib import Path as _Path
        from PySide6.QtWidgets import QMessageBox

        if not self._prepare_annots_export():
            return

        target = self._doc.path
        if not target or self._doc.dirty:
            temp_dir = _Path(tempfile.gettempdir()) / "oasis_pdf_print"
            temp_dir.mkdir(parents=True, exist_ok=True)
            temp_path = temp_dir / "print_temp.pdf"
            self._doc.save(str(temp_path))
            target = str(temp_path)

        try:
            os.startfile(target, "print")
            self._status_lbl.setText(f"Windows 인쇄 요청 완료: {target}")
        except Exception as e:
            QMessageBox.critical(self, "인쇄 오류", f"인쇄 요청에 실패했습니다:\n{e}")

    def _show_note_panel(self):
        if self._note_dock.isVisible():
            self._note_dock.hide()
            return
        self._refresh_note_panel()
        self._note_dock.show()
        self._note_dock.raise_()

    def _collect_note_entries(self):
        entries = []
        if self._doc.is_open:
            for page_idx in range(self._doc.page_count()):
                try:
                    page = self._doc.fitz_page(page_idx)
                    annots = page.annots()
                    if annots is not None:
                        for annot in annots:
                            try:
                                atype = (
                                    annot.type[1]
                                    if isinstance(annot.type, tuple)
                                    else str(annot.type)
                                )
                                if str(atype).lower() != "text":
                                    continue
                                info = annot.info or {}
                                memo_text = (
                                    info.get("content")
                                    or info.get("subject")
                                    or info.get("title")
                                    or ""
                                ).strip()
                                if not memo_text:
                                    memo_text = "(empty memo)"
                                entries.append(
                                    {
                                        "page_index": page_idx,
                                        "text": memo_text,
                                        "source": "saved",
                                        "xref": getattr(annot, "xref", 0),
                                    }
                                )
                            except Exception:
                                continue
                except Exception:
                    continue

        for pa in self._canvas.pending_layer().all():
            if getattr(pa, "tool_name", "") != "note":
                continue
            entries.append(
                {
                    "page_index": pa.page_index,
                    "text": (pa.text or "").strip() or "(empty memo)",
                    "source": "pending",
                    "uid": pa.uid,
                }
            )

        entries.sort(
            key=lambda e: (
                e.get("page_index", 0),
                0 if e.get("source") == "pending" else 1,
                (e.get("text") or "").lower(),
            )
        )
        return entries

    def _refresh_note_panel(self):
        self._note_panel.set_notes(self._collect_note_entries())

    def _open_note_entry(self, page_index: int):
        if not self._doc.is_open:
            return
        if self._reflow_active:
            self._reflow_view.go_to_page(page_index)
        else:
            view_mode = view_mode_id(getattr(self, "_view_mode", UI.VIEW_SINGLE))
            if view_mode == "segment":
                self._canvas.show_segment(page_index, 0, 2)
            else:
                self._canvas.show_page(page_index)
        self._status_lbl.setText(f"??? ?? {page_index + 1}???? ??????.")

    def _on_thumbnail_page_selected(self, page_index: int):
        if self._text_draft_active or not self._doc.is_open:
            return
        if self._reflow_active:
            self._reflow_view.go_to_page(page_index)
            return
        view_mode = view_mode_id(getattr(self, "_view_mode", UI.VIEW_SINGLE))
        if view_mode == "segment":
            self._canvas.show_segment(page_index, 0, 2)
        elif view_mode in ("double", "book"):
            left = page_index if page_index % 2 == 0 else page_index - 1
            self._canvas.show_double(max(0, left))
        else:
            self._canvas.show_page(page_index)

    def _on_clipboard_changed(self):
        if self._clipboard_guard:
            return
        cb = QApplication.clipboard()
        mime = cb.mimeData()
        if mime is None:
            return
        if mime.hasImage():
            px = cb.pixmap()
            if not px.isNull():
                self._clipboard_panel.add_clipboard_image(px)
                return
        if mime.hasText():
            self._clipboard_panel.add_clipboard_text(cb.text())

    def _restore_clipboard_text(self, text: str):
        self._clipboard_guard = True
        QApplication.clipboard().setText(text, QClipboard.Mode.Clipboard)
        self._clipboard_guard = False
        self._status_lbl.setText("클립보드 텍스트를 복원했습니다.")

    def _restore_clipboard_image(self, pixmap: QPixmap):
        if pixmap.isNull():
            return
        self._clipboard_guard = True
        QApplication.clipboard().setPixmap(pixmap, QClipboard.Mode.Clipboard)
        self._clipboard_guard = False
        self._status_lbl.setText("클립보드 이미지를 복원했습니다.")

    def _restore_book_ui(self):
        """책 보기 종료 시 이전 상태로 UI를 복원."""
        prev = self._book_view_prev or {}
        if prev.get("menubar_visible", True):
            self._menubar.show()
        if prev.get("annot_bar_visible", True):
            self._annot_bar.show()
        if prev.get("view_toolbar_visible", True) and hasattr(self, "_view_toolbar"):
            self._view_toolbar.show()
        if prev.get("doc_toolbar_visible", True) and hasattr(self, "_doc_toolbar"):
            self._doc_toolbar.show()
        if prev.get("statusbar_visible", True):
            self.statusBar().show()
        self._thumbs.show()
        prev_sizes = prev.get("splitter_sizes")
        if prev_sizes:
            self._splitter.setSizes(prev_sizes)
        else:
            self._splitter.setSizes([180, 1000])
        # 탭 바 복원 (책보기 전 상태로)
        tabs_were_visible = prev.get(
            "tab_bar_visible", getattr(self._settings, "tabs_enabled", True)
        )
        if hasattr(self, "_tab_widget"):
            self._tab_widget.tabBar().setVisible(tabs_were_visible)
        if hasattr(self, "_new_tab_btn"):
            self._new_tab_btn.setVisible(tabs_were_visible)
        if prev.get("was_fullscreen", False):
            self.showFullScreen()
        elif prev.get("was_maximized", False):
            self.showMaximized()
        else:
            self.showNormal()
            geometry = prev.get("geometry")
            if geometry:
                self.restoreGeometry(geometry)

    def _enter_book_ui(self):
        tab_bar_visible = (
            hasattr(self, "_tab_widget") and self._tab_widget.tabBar().isVisible()
        )
        self._book_view_prev = {
            "thumbs_visible": self._thumbs.isVisible(),
            "splitter_sizes": self._splitter.sizes(),
            "menubar_visible": self._menubar.isVisible(),
            "annot_bar_visible": self._annot_bar.isVisible(),
            "view_toolbar_visible": self._view_toolbar.isVisible()
            if hasattr(self, "_view_toolbar")
            else True,
            "doc_toolbar_visible": self._doc_toolbar.isVisible()
            if hasattr(self, "_doc_toolbar")
            else True,
            "statusbar_visible": self.statusBar().isVisible(),
            "was_fullscreen": self.isFullScreen(),
            "was_maximized": self.isMaximized(),
            "geometry": self.saveGeometry(),
            "tab_bar_visible": tab_bar_visible,
            "view_mode": getattr(
                self, "_view_mode", UI.VIEW_SINGLE
            ),  # 책보기 종료 시 복원용
        }
        self._menubar.hide()
        self._annot_bar.hide()
        if hasattr(self, "_view_toolbar"):
            self._view_toolbar.hide()
        if hasattr(self, "_doc_toolbar"):
            self._doc_toolbar.hide()
        self.statusBar().hide()
        self._thumbs.hide()
        self._splitter.setSizes([0, 1])
        # 책보기 모드에서는 탭 바 숨김
        if hasattr(self, "_tab_widget"):
            self._tab_widget.tabBar().setVisible(False)
        if hasattr(self, "_new_tab_btn"):
            self._new_tab_btn.setVisible(False)

        # 활성 도구를 선택 도구로 리셋 (스탬프 등 우클릭 필요한 도구 해제)
        if hasattr(self._annot_bar, "_tools"):
            sel = self._annot_bar._tools.get("select")
            if sel:
                self._canvas.set_tool(sel)
                self._annot_bar._restore_active_btn()

        self.showFullScreen()

    def _on_view_mode(self, text: str):
        if not self._doc.is_open:
            return
        idx = self._canvas.current_page()
        prev_mode = view_mode_id(getattr(self, "_view_mode", UI.VIEW_SINGLE))
        was_book = self._book_view_active
        was_segment = prev_mode == "segment"
        was_scroll = prev_mode == "scroll"
        was_immersive = was_book or was_segment
        leaving_spread = prev_mode in ("double", "book")
        mode_id = view_mode_id(text)
        self._view_mode = view_mode_label(mode_id)

        if mode_id == "single":
            self._book_view_active = False
            if hasattr(self, "_book_btn"):
                self._book_btn.setChecked(False)
            self._canvas.set_book_view_enabled(False)
            if was_immersive:
                self._restore_book_ui()
            self._canvas.show_page(idx)
            if was_segment:
                QTimer.singleShot(0, self._canvas.fit_page)
            elif leaving_spread:
                QTimer.singleShot(0, lambda: self._canvas.set_zoom(1.0))
            elif was_scroll:
                QTimer.singleShot(
                    0, lambda: self._canvas.centerOn(self._canvas.sceneRect().center())
                )

        elif mode_id == "double":
            self._book_view_active = False
            if hasattr(self, "_book_btn"):
                self._book_btn.setChecked(False)
            self._canvas.set_book_view_enabled(False)
            if was_immersive:
                self._restore_book_ui()
            left = idx if idx % 2 == 0 else idx - 1
            self._canvas.show_double(max(0, left))
            QTimer.singleShot(0, self._canvas.fit_page)

        elif mode_id == "segment":
            self._book_view_active = False
            if hasattr(self, "_book_btn"):
                self._book_btn.setChecked(False)
            if not was_immersive:
                self._enter_book_ui()
            self._canvas.set_book_view_enabled(True)
            self._canvas.show_segment(idx, 0, 2)
            QTimer.singleShot(50, self._canvas.fit_width)

        elif mode_id == "book":
            if not was_immersive:
                self._enter_book_ui()
            self._book_view_active = True
            if hasattr(self, "_book_btn"):
                self._book_btn.setChecked(True)
            self._canvas.set_book_view_enabled(True)
            left = idx if idx % 2 == 0 else idx - 1
            self._canvas.show_double(max(0, left))
            QTimer.singleShot(50, self._canvas.fit_width)

        elif mode_id == "scroll":
            self._book_view_active = False
            if hasattr(self, "_book_btn"):
                self._book_btn.setChecked(False)
            self._canvas.set_book_view_enabled(False)
            if was_immersive:
                self._restore_book_ui()
            self._canvas.show_scroll()
            if leaving_spread:
                QTimer.singleShot(0, lambda: self._canvas.set_zoom(1.0))

    def _on_zoom_changed(self, text: str):
        if text == "":
            self._canvas.fit_page()
        elif text == "":
            self._canvas.fit_width()
        elif text == "":
            self._canvas.set_zoom(1.0)
        else:
            try:
                pct = float(text.replace("%", ""))
                self._canvas.set_zoom(pct / 100)
            except ValueError:
                pass

    # 문서 열림 관련 처리 ── ────────────────────────────────────────
    def _on_doc_opened(self, path: str):
        self._leave_text_draft_mode()
        name = Path(path).name if path else " "
        ext = Path(path).suffix.lower() if path else ""
        is_image = ext in getattr(self, "_IMAGE_EXTS", set())
        if is_image:
            self.setWindowTitle(_cfg.window_title(f"{name} (PDF)"))
            self._status_lbl.setText(f" : {path}   PDF  [  ]")
        else:
            self.setWindowTitle(_cfg.window_title(name))
            self._status_lbl.setText(f": {path}" if path else " ")
        self._canvas.discard_all_pending()
        self._renderer.invalidate_all()
        self._thumbs.reload()
        self._reflow_active = False
        self._central_stack.setCurrentWidget(self._tab_widget)
        self._annot_bar.setVisible(True)
        # 탭 제목 업데이트
        self._update_current_tab_title()
        n = self._doc.page_count()
        if hasattr(self, "_page_spin"):
            self._page_spin.setMaximum(max(1, n))
            self._page_spin.setValue(1)
        view_mode = view_mode_id(getattr(self, "_view_mode", UI.VIEW_SCROLL))
        if view_mode == "scroll":
            self._canvas.show_scroll()
        elif view_mode in ("double", "book"):
            self._canvas.show_double(0)
        else:
            self._canvas.show_page(0)
        QTimer.singleShot(50, self._actual_size)

    def _on_structure_changed(self):
        self._thumbs.reload()
        self._canvas.refresh_page()
        self._refresh_note_panel()

    def _on_text_draft_cursor_changed(self, line_no: int, col_no: int):
        if self._text_draft_active:
            self._page_lbl.setText(f"줄 {line_no}, 열 {col_no}")

    def _on_text_draft_modified(self, modified: bool):
        if self._text_draft_active:
            state = "수정됨" if modified else "준비"
            self._status_lbl.setText(f"새 문서 작성 모드  -  {state}")

    def _on_page_changed(self, idx: int):
        if self._text_draft_active:
            return
        n = self._doc.page_count()
        self._page_lbl.setText(f"{idx + 1} / {n}")
        if hasattr(self, "_page_spin"):
            self._page_spin.blockSignals(True)
            self._page_spin.setValue(idx + 1)
            self._page_spin.blockSignals(False)

    def _on_pending_count(self, count: int):
        if self._text_draft_active:
            self._pending_lbl.setText("")
            if hasattr(self, "_apply_btn"):
                self._apply_btn.setEnabled(False)
            if hasattr(self, "_discard_btn"):
                self._discard_btn.setEnabled(False)
            return
        self._pending_lbl.setText(f"미확정 {count}개" if count > 0 else "")
        if hasattr(self, "_apply_btn"):
            self._apply_btn.setEnabled(count > 0)
        if hasattr(self, "_discard_btn"):
            self._discard_btn.setEnabled(count > 0)

    def _on_doc_saved(self, path: str):
        """저장 완료 시 상태바 + 탭 제목 갱신."""
        self._status_lbl.setText(f"저장 완료: {path}")
        self._update_current_tab_title()

    def _on_annot_committed(self):
        if self._text_draft_active:
            return
        self._status_lbl.setText("PDF에 적용됨  (Ctrl+S로 저장)")
        QTimer.singleShot(
            2000,
            lambda: (
                self._status_lbl.setText(
                    f": {self._doc.path}" if self._doc.path else " "
                )
                if self._doc.is_open
                else None
            ),
        )

    def _confirm_discard(self) -> bool:
        if self._text_draft_active:
            if not self._text_draft.is_modified():
                return True
            msg = QMessageBox(self)
            msg.setWindowTitle("저장되지 않은 변경사항")
            msg.setText("새 문서 내용이 변경되었습니다. 저장할까요?")
            btn_save = msg.addButton("저장", QMessageBox.ButtonRole.AcceptRole)
            btn_discard = msg.addButton(
                "버리기", QMessageBox.ButtonRole.DestructiveRole
            )
            msg.addButton("취소", QMessageBox.ButtonRole.RejectRole)
            msg.setDefaultButton(btn_save)
            msg.exec()
            clicked = msg.clickedButton()
            if clicked == btn_save:
                return self._save_text_draft(None)
            if clicked == btn_discard:
                return True
            return False

        pending_n = self._canvas.pending_layer().count()
        if self._doc.dirty or pending_n > 0:
            msg = QMessageBox(self)
            msg.setWindowTitle("저장되지 않은 변경사항")
            if pending_n > 0:
                msg.setText(
                    f"저장되지 않은 변경사항과 미확정 어노테이션 {pending_n}개가 있습니다. 저장할까요?"
                )
            else:
                msg.setText("저장되지 않은 변경사항이 있습니다. 저장할까요?")
            btn_save = msg.addButton("저장", QMessageBox.ButtonRole.AcceptRole)
            btn_discard = msg.addButton(
                "버리기", QMessageBox.ButtonRole.DestructiveRole
            )
            msg.addButton("취소", QMessageBox.ButtonRole.RejectRole)
            msg.setDefaultButton(btn_save)
            msg.exec()
            clicked = msg.clickedButton()
            if clicked == btn_save:
                if not self._doc.path:
                    self._save_as()
                    return (
                        not self._doc.dirty
                    ) and self._canvas.pending_layer().count() == 0
                return self._do_save(None)
            if clicked == btn_discard:
                return True
            return False
        return True

    def _show_canvas_context_menu(self, scene_pos, global_pos):
        from PySide6.QtWidgets import QMenu
        from utils.annot_mapper import scene_to_fitz_pt

        menu = QMenu(self)
        page_idx = self._canvas.current_page()
        hit_pending = None
        hit_xref = None

        if self._doc.is_open:
            fitz_pt = scene_to_fitz_pt(scene_pos, self._canvas.zoom())
            page = self._doc.fitz_page(page_idx)
            tol = 8.0

            for pa in self._canvas.pending_layer().all():
                if pa.page_index != page_idx:
                    continue
                rect = pa.bounding_fitz_rect()
                if rect is None:
                    continue
                if (
                    rect.x0 - tol <= fitz_pt.x <= rect.x1 + tol
                    and rect.y0 - tol <= fitz_pt.y <= rect.y1 + tol
                ):
                    hit_pending = pa
                    break

            if hit_pending is None:
                annots = page.annots()
                if annots is not None:
                    for annot in annots:
                        try:
                            rect = annot.rect
                            if (
                                rect.x0 - tol <= fitz_pt.x <= rect.x1 + tol
                                and rect.y0 - tol <= fitz_pt.y <= rect.y1 + tol
                            ):
                                hit_xref = annot.xref
                                break
                        except Exception:
                            continue

            if hit_pending is not None:
                del_act = menu.addAction("🗑 어노테이션 삭제")
                del_act.triggered.connect(
                    lambda checked=False, _pa=hit_pending: self._delete_pending_annot(
                        _pa
                    )
                )
                flat_act = menu.addAction("▣ 개별 플래튼")
                flat_act.triggered.connect(
                    lambda checked=False, _pa=hit_pending: self._flatten_pending_annot(
                        _pa
                    )
                )
                menu.addSeparator()
            elif hit_xref is not None:
                del_act = menu.addAction("🗑 어노테이션 삭제")
                del_act.triggered.connect(
                    lambda checked=False, _idx=page_idx, _xref=hit_xref: (
                        self._delete_committed_annot(_idx, _xref)
                    )
                )
                flat_act = menu.addAction("▣ 개별 플래튼")
                flat_act.triggered.connect(
                    lambda checked=False, _idx=page_idx, _xref=hit_xref: (
                        self._flatten_committed_annot(_idx, _xref)
                    )
                )
                menu.addSeparator()

            word = self._canvas.selected_text_for_dict() or self._canvas.word_at_scene(
                scene_pos
            )
            if word:
                dict_act = menu.addAction(UI.CTX_DICT.format(word=word))
                dict_act.triggered.connect(
                    lambda checked=False, w=word: self._open_dict_window(w)
                )
                menu.addSeparator()

            for label, tool in self._annot_bar.tool_items():
                act = menu.addAction(label)
                act.triggered.connect(
                    lambda checked=False, t=tool: self._canvas.set_tool(t)
                )
        else:
            for label, tool in self._annot_bar.tool_items():
                act = menu.addAction(label)
                act.triggered.connect(
                    lambda checked=False, t=tool: self._canvas.set_tool(t)
                )

        menu.addSeparator()
        menu.addAction(UI.ACT_FIT_PAGE, self._canvas.fit_page)
        menu.addAction(UI.ACT_FIT_WIDTH, self._canvas.fit_width)
        menu.addAction("100%", lambda: self._canvas.set_zoom(1.0))

        menu.addSeparator()
        book_act = menu.addAction(
            "📖 책 보기 끄기" if self._book_view_active else "📖 책 보기"
        )
        book_act.setCheckable(True)
        book_act.setChecked(self._book_view_active)
        book_act.triggered.connect(self._toggle_book_view)

        gp = global_pos.toPoint() if hasattr(global_pos, "toPoint") else global_pos
        menu.exec(gp)

    def _delete_pending_annot(self, pa):
        pa.remove_from_scene()
        self._canvas.pending_layer().remove_uid(pa.uid)
        self._canvas.notify_pending_changed()

    def _delete_committed_annot(self, page_idx: int, xref: int):
        page = self._doc.fitz_page(page_idx)
        annots = page.annots()
        if annots is None:
            return
        for annot in annots:
            try:
                if annot.xref != xref:
                    continue
                page.delete_annot(annot)
                self._doc.mark_dirty()
                self._canvas._renderer.invalidate(page_idx)
                self._canvas.refresh_page()
                break
            except Exception:
                continue

    def _flatten_committed_annot(
        self, page_idx: int, xref: int, refresh: bool = True
    ) -> bool:
        import fitz

        page = self._doc.fitz_page(page_idx)
        annots = page.annots()
        if annots is None:
            return False
        target = None
        for annot in annots:
            try:
                if annot.xref == xref:
                    target = annot
                    break
            except Exception:
                continue
        if target is None:
            return False
        try:
            rect = fitz.Rect(target.rect)
            pix = target.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=True)
            page.insert_image(
                rect, stream=pix.tobytes("png"), keep_proportion=False, overlay=True
            )
            page.delete_annot(target)
            self._doc.mark_dirty()
            self._canvas._renderer.invalidate(page_idx)
            if refresh:
                self._canvas.refresh_page()
            return True
        except Exception as exc:
            QMessageBox.warning(
                self, "플래튼 실패", f"어노테이션을 플래튼할 수 없습니다.\n{exc}"
            )
            return False

    def _flatten_pending_annot(self, pa):
        page_idx = pa.page_index
        page = self._doc.fitz_page(page_idx)
        before = set()
        annots = page.annots()
        if annots is not None:
            for annot in annots:
                try:
                    before.add(annot.xref)
                except Exception:
                    continue
        try:
            pa.commit(page)
        except Exception as exc:
            QMessageBox.warning(
                self, "플래튼 실패", f"어노테이션을 플래튼할 수 없습니다.\n{exc}"
            )
            return

        pa.remove_from_scene()
        self._canvas.pending_layer().remove_uid(pa.uid)
        self._canvas.notify_pending_changed()
        self._doc.mark_dirty()

        new_xref = None
        annots = page.annots()
        if annots is not None:
            for annot in annots:
                try:
                    if annot.xref not in before:
                        new_xref = annot.xref
                        break
                except Exception:
                    continue

        self._canvas._renderer.invalidate(page_idx)
        if new_xref is not None:
            if self._flatten_committed_annot(page_idx, new_xref, refresh=False):
                self._canvas.refresh_page()
                return
        self._canvas.refresh_page()

    def _insert_note(self, scene_pos):
        if not self._doc.is_open:
            return
        from PySide6.QtWidgets import (
            QInputDialog,
            QGraphicsRectItem,
            QGraphicsItemGroup,
            QGraphicsTextItem,
        )
        from PySide6.QtGui import QPen, QBrush, QColor, QFont
        from utils.annot_mapper import scene_to_fitz_pt
        from utils.pending_layer import PendingAnnotation
        import fitz as _fitz

        text, ok = QInputDialog.getMultiLineText(
            self, "메모 입력", "메모 내용을 입력하세요:"
        )
        if not ok or not text.strip():
            return
        text = text.strip()
        fitz_pt = scene_to_fitz_pt(scene_pos, self._canvas.zoom())
        rect = _fitz.Rect(fitz_pt.x, fitz_pt.y, fitz_pt.x + 20, fitz_pt.y + 20)
        pa = PendingAnnotation(
            uid=self._canvas.pending_layer().next_uid(),
            page_index=self._canvas.current_page(),
            tool_name="note",
            annot_type="text",
            fitz_rect=rect,
            text=text,
        )
        self._canvas.pending_layer().add(pa)
        self._doc.mark_dirty()
        off = self._canvas._page_offsets.get(self._canvas.current_page(), QPointF(0, 0))
        zoom = self._canvas.zoom()
        x = rect.x0 * zoom + off.x()
        y = rect.y0 * zoom + off.y()
        pw = 180.0
        ph = 60.0
        group = QGraphicsItemGroup()
        bg = QGraphicsRectItem(x, y, pw, ph)
        bg.setPen(QPen(QColor("#ffa000"), 1.5, Qt.PenStyle.DashLine))
        bg.setBrush(QBrush(QColor(255, 250, 200, 210)))
        group.addToGroup(bg)
        header = QGraphicsTextItem("📌 메모")
        hf = QFont("Malgun Gothic")
        hf.setPixelSize(16)
        hf.setBold(True)
        header.setFont(hf)
        header.setDefaultTextColor(QColor("#e65100"))
        header.setPos(x + 4, y + 2)
        group.addToGroup(header)
        body = QGraphicsTextItem(text)
        bf = QFont("Malgun Gothic")
        bf.setPixelSize(15)
        body.setFont(bf)
        body.setPos(x + 6, y + 22)
        body.setTextWidth(pw - 8)
        group.addToGroup(body)
        group.setZValue(20)
        self._canvas.scene().addItem(group)
        pa.q_item = group
        self._canvas.notify_pending_changed()

    def _insert_text(self, scene_pos):
        if not self._doc.is_open:
            return
        from PySide6.QtWidgets import (
            QGraphicsRectItem,
            QGraphicsItemGroup,
            QGraphicsTextItem,
        )
        from PySide6.QtGui import QPen, QBrush, QColor, QFont
        from utils.annot_mapper import scene_to_fitz_pt
        from utils.pending_layer import PendingAnnotation
        from tools.text_tool import _TextInsertDialog
        import fitz as _fitz

        text_tool = None
        if hasattr(self._annot_bar, "_tools"):
            text_tool = self._annot_bar._tools.get("text")
        default_family = getattr(text_tool, "_font_family", "Malgun Gothic")
        default_size = int(getattr(text_tool, "_font_size", 12))
        dlg = _TextInsertDialog(default_family, default_size, self)
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        text = dlg.text().strip()
        if not text:
            return
        fontfile, fontname, qt_family = dlg.font_option()
        font_size = dlg.font_size()
        if text_tool is not None:
            text_tool._font_family = qt_family
            text_tool._font_size = font_size
        fitz_pt = scene_to_fitz_pt(scene_pos, self._canvas.zoom())
        lines_ = text.splitlines() or [""]
        longest = max(len(line) for line in lines_)
        w = max(180, longest * font_size * 0.62 + 12)
        h = max(font_size + 8, len(lines_) * (font_size + 4) + 8)
        rect = _fitz.Rect(fitz_pt.x, fitz_pt.y, fitz_pt.x + w, fitz_pt.y + h)
        pa = PendingAnnotation(
            uid=self._canvas.pending_layer().next_uid(),
            page_index=self._canvas.current_page(),
            tool_name="text",
            annot_type="direct_text",
            fitz_rect=rect,
            text=text,
            fontsize=float(font_size),
            fontname=fontname,
            fontfile=fontfile,
            text_color=(0.0, 0.0, 0.0),
            text_align=_fitz.TEXT_ALIGN_LEFT,
        )
        self._canvas.pending_layer().add(pa)
        self._doc.mark_dirty()
        off = self._canvas._page_offsets.get(self._canvas.current_page(), QPointF(0, 0))
        zoom = self._canvas.zoom()
        x = rect.x0 * zoom + off.x()
        y = rect.y0 * zoom + off.y()
        pw = rect.width * zoom
        ph = rect.height * zoom
        group = QGraphicsItemGroup()
        bg = QGraphicsRectItem(x, y, pw, ph)
        bg.setPen(QPen(QColor("#1a7fc1"), 1.5, Qt.PenStyle.DashLine))
        bg.setBrush(QBrush(QColor(255, 255, 200, 180)))
        group.addToGroup(bg)
        txt_item = QGraphicsTextItem(text)
        f = QFont(qt_family)
        f.setPixelSize(max(8, int(font_size * zoom)))
        txt_item.setFont(f)
        txt_item.setDefaultTextColor(QColor("#202020"))
        txt_item.setPos(x + 3, y + 1)
        txt_item.setTextWidth(max(1, pw - 6))
        group.addToGroup(txt_item)
        group.setZValue(20)
        self._canvas.scene().addItem(group)
        pa.q_item = group
        self._canvas.notify_pending_changed()

    def _auto_save(self):
        if self._text_draft_active:
            return
        if not self._doc.is_open or not self._doc.dirty:
            return
        try:
            os.makedirs(_AUTOSAVE_DIR, exist_ok=True)
            self._doc.save_copy(_AUTOSAVE_PDF)
            with open(_AUTOSAVE_META, "w", encoding="utf-8") as f:
                f.write(self._doc.path or "")
            self._status_lbl.setText(f"자동 저장: {_AUTOSAVE_PDF}")
            QTimer.singleShot(
                3000,
                lambda: (
                    self._status_lbl.setText(
                        f": {self._doc.path}" if self._doc.path else " "
                    )
                    if self._doc.is_open and not self._text_draft_active
                    else None
                ),
            )
        except Exception as e:
            print(f"[AutoSave] error: {e}")

    def _clear_autosave(self):
        for p in (_AUTOSAVE_PDF, _AUTOSAVE_META):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass

    def _check_recovery(self):
        if self._text_draft_active:
            return
        if not os.path.exists(_AUTOSAVE_PDF):
            return
        orig_path = ""
        try:
            if os.path.exists(_AUTOSAVE_META):
                with open(_AUTOSAVE_META, "r", encoding="utf-8") as f:
                    orig_path = f.read().strip()
        except Exception:
            pass
        import time

        mtime = os.path.getmtime(_AUTOSAVE_PDF)
        time_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mtime))
        detail = f"저장 시각: {time_str}"
        if orig_path:
            detail += f"\n원본 파일: {orig_path}"
        ans = QMessageBox.question(
            self,
            "자동 저장 파일 발견",
            f"이전 작업의 자동 저장 파일이 있습니다.\n{detail}\n\n복구하시겠습니까?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            if self._doc.open(_AUTOSAVE_PDF):
                self._status_lbl.setText(
                    f"자동 저장 파일로 복구됨  - 원본: {orig_path or '(없음)'}"
                )
            else:
                QMessageBox.critical(
                    self,
                    "복구 오류",
                    f"자동 저장 파일을 열 수 없습니다.\n{_AUTOSAVE_PDF}",
                )
        else:
            self._clear_autosave()

    def _emergency_save(self):
        if self._text_draft_active:
            return
        if not self._doc.is_open:
            return
        try:
            os.makedirs(_AUTOSAVE_DIR, exist_ok=True)
            self._doc.save_copy(_AUTOSAVE_PDF)
            with open(_AUTOSAVE_META, "w", encoding="utf-8") as f:
                f.write(self._doc.path or "")
            print(f"[EmergencySave] saved: {_AUTOSAVE_PDF}")
        except Exception as e:
            print(f"[EmergencySave] error: {e}")

    # ── 드래그·드롭으로 파일 열기 ──────────────────────────────────

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            exts = {
                ".pdf",
                ".png",
                ".jpg",
                ".jpeg",
                ".bmp",
                ".tiff",
                ".tif",
                ".webp",
                ".gif",
            }
            if any(Path(u.toLocalFile()).suffix.lower() in exts for u in urls):
                event.acceptProposedAction()
                return
        event.ignore()

    def dropEvent(self, event):
        urls = [
            u.toLocalFile()
            for u in event.mimeData().urls()
            if Path(u.toLocalFile()).suffix.lower()
            in {
                ".pdf",
                ".png",
                ".jpg",
                ".jpeg",
                ".bmp",
                ".tiff",
                ".tif",
                ".webp",
                ".gif",
            }
        ]
        if not urls:
            return
        first, *rest = urls
        # 첫 번째 파일: 현재 탭이 빈 탭이면 현재 탭에, 아니면 새 탭에 열기
        if self._doc.is_open:
            self._new_tab(first)
        else:
            ext = Path(first).suffix.lower()
            if ext in getattr(self, "_IMAGE_EXTS", set()):
                self._doc.open_image(first)
            else:
                self._doc.open(first)
        # 나머지 파일은 각각 새 탭에
        for path in rest:
            self._new_tab(path)
        event.acceptProposedAction()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self._book_view_active:
            self._toggle_book_view()
            event.accept()
            return
        if (
            event.key() == Qt.Key.Key_Escape
            and view_mode_id(getattr(self, "_view_mode", UI.VIEW_SINGLE)) == "segment"
        ):
            if hasattr(self, "_view_cb"):
                _populate_view_mode_combo(self._view_cb, "single")
            self._on_view_mode(view_mode_label("single"))
            event.accept()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_glass_buttons"):
            QTimer.singleShot(0, self._refresh_glass_backdrop_cache)

    def closeEvent(self, event):
        if getattr(self, "_in_tab_close", False):
            event.ignore()
            return

        # 명시적 종료(파일>종료/Ctrl+Q) 외에는 사용자 확인 없이 앱을 닫지 않음
        if not getattr(self, "_app_close_requested", False):
            ans = QMessageBox.question(
                self,
                "종료 확인",
                "앱을 종료하시겠습니까?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return

        self._app_close_requested = False
        if self._text_draft_active:
            if not self._confirm_discard():
                event.ignore()
                return
            self._leave_text_draft_mode()
            self._page_lbl.setText("")
            self._pending_lbl.setText("")
            self._status_lbl.setText(" ")
            self.setWindowTitle(_cfg.window_title())
            event.ignore()
            return
        # 여러 탭에 미저장 변경사항이 있는지 확인
        dirty_tabs = [
            tab
            for tab in self._tabs
            if tab.doc.is_open
            and (tab.doc.dirty or tab.canvas.pending_layer().count() > 0)
        ]
        if dirty_tabs:
            # 현재 탭을 포함하면 _confirm_discard 로 처리
            if not self._confirm_discard():
                event.ignore()
                return
        # 자동 저장 타이머 즉시 중단 — emergency_save와 충돌 방지
        if hasattr(self, "_autosave_timer"):
            self._autosave_timer.stop()
        # 백그라운드 warmup 스레드 — 200ms만 기다리고 종료
        # (setExpiryTimeout(0)으로 유휴 스레드는 이미 해제된 상태)
        from PySide6.QtCore import QThreadPool

        QThreadPool.globalInstance().waitForDone(200)
        self._settings.window_w = self.width()
        self._settings.window_h = self.height()
        self._settings.save()
        if self._doc.is_open and (
            self._doc.dirty or self._canvas.pending_layer().count() > 0
        ):
            self._emergency_save()
        else:
            self._clear_autosave()
        import os as _os

        for _tmp in getattr(self, "_snapshot_tmp_files", []):
            try:
                if _os.path.exists(_tmp):
                    _os.remove(_tmp)
            except Exception:
                pass
        event.accept()
