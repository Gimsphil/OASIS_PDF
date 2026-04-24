# ui/text_translate_panel.py — 번역 창
from __future__ import annotations
import subprocess
import sys
import webbrowser
from PySide6.QtCore import Qt, QThread, QThreadPool, QTimer, Signal, QSettings
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QTextEdit,
    QLabel,
    QComboBox,
    QProgressBar,
    QFrame,
    QTabWidget,
    QRadioButton,
    QButtonGroup,
    QSpinBox,
    QApplication,
)
from workers.translate_worker import (
    TranslateWorker,
    PageTranslateWorker,
    DownloadModelWorker,
)
from ui.i18n import normalize_translation_pair_id, translation_pair_items
from utils.translator import (
    LANG_PAIRS,
    MODELS,
    is_transformers_available,
    is_model_downloaded,
    is_ready,
    get_download_model_id,
    NLLB_MODEL_ID,
)
from utils.settings import AppSettings


class _TransformersInstallThread(QThread):
    """pip install transformers torch sentencepiece 를 백그라운드로 실행."""

    finished = Signal(bool, str)  # (성공, 오류메시지)

    def run(self):
        try:
            cmd = [
                sys.executable,
                "-m",
                "pip",
                "install",
                "transformers",
                "torch",
                "sentencepiece",
                "--upgrade",
            ]
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                creationflags=0x08000000 if sys.platform == "win32" else 0,
            )
            if result.returncode == 0:
                # 설치 완료 — 동일 프로세스에서 import 가능하도록 캐시 무효화
                import importlib

                importlib.invalidate_caches()
                import utils.translator as _t

                _t._transformers_available = None  # 재검사 강제
                self.finished.emit(True, "")
            else:
                err = result.stderr[-400:] if result.stderr else "알 수 없는 오류"
                self.finished.emit(False, err)
        except Exception as exc:
            self.finished.emit(False, str(exc))


# 오프라인 번역 단일 모델
_OFFLINE_MODEL = "NLLB-200 — 고품질 번역"
_DEFAULT_OLLAMA_MODEL = "gemma4:e4b"


class _OllamaPullThread(QThread):
    progress = Signal(str)
    finished = Signal(bool, str)

    def __init__(self, model: str, parent=None):
        super().__init__(parent)
        self._model = model

    def run(self):
        try:
            proc = subprocess.Popen(
                ["ollama", "pull", self._model],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=0x08000000 if sys.platform == "win32" else 0,
            )
            if proc.stdout:
                for raw in proc.stdout:
                    line = raw.strip()
                    if line:
                        self.progress.emit(line)
            proc.wait()
            if proc.returncode == 0:
                self.finished.emit(True, self._model)
            else:
                self.finished.emit(False, f"ollama pull 종료 코드: {proc.returncode}")
        except Exception as exc:
            self.finished.emit(False, str(exc))


# 온라인 번역 서비스 목록
_ONLINE_TRANS: dict[str, str] = {
    "Papago": "https://papago.naver.com/",
    "DeepL": "https://www.deepl.com/translator",
    "Google 번역": "https://translate.google.com/",
    "ChatGPT": "https://chatgpt.com/",
}


class TextTranslateWindow(QWidget):
    """번역 창.

    오프라인: NLLB-200-distilled-600M (최초 1회 1.2 GB 다운로드, 이후 완전 오프라인)
    온라인  : Papago / DeepL / Google 번역 / ChatGPT 브라우저로 열기 + 클립보드 자동 복사
    """

    def __init__(
        self, settings: AppSettings, page_callbacks: dict | None = None, parent=None
    ):
        """
        Args:
            settings:       앱 전역 설정.
            page_callbacks: PDF 페이지 접근 콜백 딕셔너리. None 이면 페이지 탭 비활성.
                - 'is_open':       () -> bool
                - 'page_count':    () -> int
                - 'current_page':  () -> int
                - 'get_page_data': (list[int]) -> list[tuple[int, str | np.ndarray]]
        """
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("번역")
        self.resize(480, 640)
        self._settings = settings
        self._page_callbacks = page_callbacks
        self._pool = QThreadPool.globalInstance()
        self._pending_translate = False
        self._pending_mode: str | None = None

        lay = QVBoxLayout(self)
        lay.setSpacing(6)
        lay.setContentsMargins(10, 10, 10, 10)

        # ── 번역 방향 ──────────────────────────────────────────────────
        top_row = QHBoxLayout()
        top_row.addWidget(QLabel("번역 방향:"))
        self._lang_cb = QComboBox()
        for pair_id, label in translation_pair_items(settings.ui_language):
            self._lang_cb.addItem(label, pair_id)
        self._lang_cb.currentTextChanged.connect(self._save_settings)
        top_row.addWidget(self._lang_cb, stretch=2)
        top_row.addStretch()
        lay.addLayout(top_row)

        # ── 탭 (페이지 / 텍스트 입력) ─────────────────────────────────
        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_page_tab(), "📄 페이지 번역")
        self._tabs.addTab(self._build_text_tab(), "✏ 텍스트 입력")
        lay.addWidget(self._tabs)

        # ── 실행 버튼 행 ───────────────────────────────────────────────
        action_row = QHBoxLayout()

        self._run_btn = QPushButton("▶ 오프라인 번역")
        self._run_btn.setToolTip(
            "NLLB-200 로컬 모델로 번역합니다.\n"
            "최초 1회 약 1.2 GB 다운로드 후 인터넷 없이 사용 가능."
        )
        self._run_btn.clicked.connect(self._run_offline)
        action_row.addWidget(self._run_btn)

        div = QLabel("|")
        div.setStyleSheet("color: #585b70; padding: 0 4px;")
        action_row.addWidget(div)

        action_row.addWidget(QLabel("🌐"))
        self._online_service_cb = QComboBox()
        self._online_service_cb.addItems(list(_ONLINE_TRANS.keys()))
        action_row.addWidget(self._online_service_cb)

        self._online_btn = QPushButton("온라인으로 열기")
        self._online_btn.setToolTip(
            "텍스트를 클립보드에 복사하고 선택한 서비스를 브라우저로 엽니다.\n"
            "브라우저에서 Ctrl+V 로 붙여넣기 하세요."
        )
        self._online_btn.clicked.connect(self._open_online)
        action_row.addWidget(self._online_btn)
        action_row.addStretch()
        lay.addLayout(action_row)

        # ── Ollama 번역 행 ─────────────────────────────────────────────
        ollama_row = QHBoxLayout()
        ollama_row.addWidget(QLabel("🦙 Ollama:"))
        self._ollama_model_cb = QComboBox()
        self._ollama_model_cb.setMinimumWidth(160)
        self._ollama_model_cb.setToolTip(
            "Ollama가 실행 중이어야 합니다 (ollama serve)\n"
            f"노트북 권장 기본 모델: {_DEFAULT_OLLAMA_MODEL}"
        )
        ollama_row.addWidget(self._ollama_model_cb, stretch=2)
        self._ollama_run_btn = QPushButton("▶ 번역")
        self._ollama_run_btn.setEnabled(False)
        self._ollama_run_btn.clicked.connect(self._run_ollama)
        ollama_row.addWidget(self._ollama_run_btn)
        self._ollama_refresh_btn = QPushButton("🔄")
        self._ollama_refresh_btn.setFixedWidth(28)
        self._ollama_refresh_btn.setToolTip("Ollama 모델 목록 새로고침")
        self._ollama_refresh_btn.clicked.connect(self._refresh_ollama_models)
        ollama_row.addWidget(self._ollama_refresh_btn)
        self._ollama_install_btn = QPushButton("⬇ 모델 설치")
        self._ollama_install_btn.setToolTip(
            f"{_DEFAULT_OLLAMA_MODEL} 모델을 다운로드합니다"
        )
        self._ollama_install_btn.clicked.connect(self._install_default_ollama_model)
        self._ollama_install_btn.setVisible(False)
        ollama_row.addWidget(self._ollama_install_btn)
        ollama_row.addStretch()
        lay.addLayout(ollama_row)

        self._ollama_status_lbl = QLabel("")
        self._ollama_status_lbl.setStyleSheet("color: #888; font-size: 11px;")
        lay.addWidget(self._ollama_status_lbl)

        # 창 열리고 0.5초 후 Ollama 모델 목록 자동 갱신
        QTimer.singleShot(500, self._refresh_ollama_models)

        # ── transformers 미설치 배너 ──────────────────────────────────
        self._trans_banner = self._build_transformers_banner()
        lay.addWidget(self._trans_banner)

        # ── 오프라인 모델 미설치 배너 ──────────────────────────────────
        self._model_banner = self._build_model_banner()
        lay.addWidget(self._model_banner)

        self._refresh_install_banners()

        # ── 진행 바 / 상태 ─────────────────────────────────────────────
        self._progress = QProgressBar()
        self._progress.setMaximum(0)
        self._progress.setVisible(False)
        lay.addWidget(self._progress)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        lay.addWidget(self._status)

        # ── 구분선 ─────────────────────────────────────────────────────
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #45475a;")
        lay.addWidget(sep)

        # ── 결과 영역 ──────────────────────────────────────────────────
        out_hdr = QHBoxLayout()
        out_hdr.addWidget(QLabel("결과:"))
        out_hdr.addStretch()
        self._copy_btn = QPushButton("📋")
        self._copy_btn.setFixedWidth(28)
        self._copy_btn.setToolTip("결과 복사")
        self._copy_btn.clicked.connect(self._copy_output)
        btn_clear_out = QPushButton("🗑")
        btn_clear_out.setFixedWidth(28)
        btn_clear_out.setToolTip("결과 지우기")
        out_hdr.addWidget(self._copy_btn)
        out_hdr.addWidget(btn_clear_out)
        lay.addLayout(out_hdr)

        self._output = QTextEdit()
        self._output.setReadOnly(False)
        self._output.setPlaceholderText("번역 결과가 여기에 표시됩니다.")
        self._output.setMinimumHeight(120)
        btn_clear_out.clicked.connect(self._output.clear)
        lay.addWidget(self._output, stretch=3)

        self._load_settings()

    # ── 탭 빌더 ──────────────────────────────────────────────────────

    def _build_page_tab(self) -> QWidget:
        """Tab 0: 페이지 번역 UI."""
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setSpacing(6)
        lay.setContentsMargins(6, 6, 6, 6)

        if self._page_callbacks is None:
            lbl = QLabel("⚠ PDF가 열려 있지 않습니다")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("color: #f38ba8;")
            lay.addWidget(lbl)
            lay.addStretch()
            return tab

        # 페이지 선택 라디오
        self._radio_group = QButtonGroup(self)
        self._radio_current = QRadioButton("현재 페이지")
        self._radio_all = QRadioButton("전체 페이지")
        self._radio_range = QRadioButton("범위 지정")
        self._radio_current.setChecked(True)
        self._radio_group.addButton(self._radio_current, 0)
        self._radio_group.addButton(self._radio_all, 1)
        self._radio_group.addButton(self._radio_range, 2)

        radio_row = QHBoxLayout()
        radio_row.addWidget(self._radio_current)
        radio_row.addWidget(self._radio_all)
        radio_row.addWidget(self._radio_range)
        radio_row.addStretch()
        lay.addLayout(radio_row)

        # 범위 스핀박스
        range_row = QHBoxLayout()
        range_row.addWidget(QLabel("페이지:"))
        self._from_spin = QSpinBox()
        self._from_spin.setMinimum(1)
        self._from_spin.setMaximum(9999)
        self._to_spin = QSpinBox()
        self._to_spin.setMinimum(1)
        self._to_spin.setMaximum(9999)
        range_row.addWidget(self._from_spin)
        range_row.addWidget(QLabel("~"))
        range_row.addWidget(self._to_spin)
        range_row.addStretch()
        self._range_widget = QWidget()
        self._range_widget.setLayout(range_row)
        self._range_widget.setVisible(False)
        lay.addWidget(self._range_widget)
        self._radio_range.toggled.connect(self._range_widget.setVisible)

        lay.addStretch()
        return tab

    def _build_text_tab(self) -> QWidget:
        """Tab 1: 텍스트 입력 번역 UI."""
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setSpacing(6)
        lay.setContentsMargins(6, 6, 6, 6)

        self._input = QTextEdit()
        self._input.setPlaceholderText("번역할 텍스트를 붙여넣으세요.")
        self._input.setMinimumHeight(120)
        lay.addWidget(self._input, stretch=2)

        btn_row = QHBoxLayout()
        btn_clear_in = QPushButton("🗑 입력 지우기")
        btn_clear_in.clicked.connect(self._input.clear)
        btn_row.addWidget(btn_clear_in)
        btn_row.addStretch()
        lay.addLayout(btn_row)

        return tab

    # ── 설정 저장/복원 ────────────────────────────────────────────────

    def _load_settings(self):
        self._lang_cb.blockSignals(True)
        try:
            pair_id = normalize_translation_pair_id(self._settings.translate_lang)
            idx = self._lang_cb.findData(pair_id)
            if idx >= 0:
                self._lang_cb.setCurrentIndex(idx)
        finally:
            self._lang_cb.blockSignals(False)

    def _save_settings(self):
        self._settings.translate_lang = self._lang_cb.currentData()
        self._settings.save()

    # ── 외부 인터페이스 ───────────────────────────────────────────────

    def set_input_text(self, text: str) -> None:
        """OCR 패널 등 외부에서 텍스트를 주입한다. 텍스트 탭으로 자동 전환."""
        self._tabs.setCurrentIndex(1)
        self._input.setPlainText(text)
        self._input.moveCursor(QTextCursor.MoveOperation.Start)

    # ── 오프라인 번역 ─────────────────────────────────────────────────

    def _run_offline(self):
        """현재 탭에 맞는 오프라인 번역을 시작한다."""
        if self._tabs.currentIndex() == 0:
            self._run_page()
        else:
            self._run_text()

    def _run_page(self):
        if self._page_callbacks is None:
            return
        if not self._page_callbacks["is_open"]():
            self._status.setText("⚠ PDF가 열려 있지 않습니다.")
            return
        if not is_transformers_available():
            self._status.setText("⚠ transformers/torch 미설치")
            return

        pages = self._selected_pages()
        if not pages:
            self._status.setText("⚠ 번역할 페이지가 없습니다.")
            return

        src, tgt = LANG_PAIRS[self._lang_cb.currentData()]
        self._save_settings()

        ready, msg = is_ready(_OFFLINE_MODEL, src, tgt)
        if not ready:
            model_id = get_download_model_id(_OFFLINE_MODEL, src, tgt)
            if model_id is None:
                self._status.setText(f"⚠ {msg}")
                return
            self._pending_translate = True
            self._pending_mode = "page"
            self._start_download(model_id, MODELS[_OFFLINE_MODEL]["type"])
        else:
            self._start_page_translate(src, tgt)

    def _selected_pages(self) -> list[int]:
        if self._page_callbacks is None:
            return []
        page_count = self._page_callbacks["page_count"]()
        if self._radio_current.isChecked():
            return [self._page_callbacks["current_page"]()]
        elif self._radio_all.isChecked():
            return list(range(page_count))
        else:
            from_p = max(1, min(self._from_spin.value(), page_count))
            to_p = max(from_p, min(self._to_spin.value(), page_count))
            return list(range(from_p - 1, to_p))

    def _start_page_translate(self, src: str, tgt: str):
        pages = self._selected_pages()
        self._status.setText("페이지 데이터 준비 중…")
        pages_data = self._page_callbacks["get_page_data"](pages)
        if not pages_data:
            self._status.setText("⚠ 페이지 데이터를 가져오지 못했습니다.")
            return

        self._set_busy(True)
        self._output.clear()

        worker = PageTranslateWorker(
            pages_data, src, tgt, MODELS[_OFFLINE_MODEL]["type"]
        )
        worker.signals.status.connect(self._status.setText)
        worker.signals.progress.connect(self._on_trans_progress)
        worker.signals.finished.connect(self._on_trans_done)
        worker.signals.error.connect(self._on_trans_error)
        self._pool.start(worker)

    def _run_text(self):
        text = self._input.toPlainText().strip()
        if not text:
            self._status.setText("⚠ 번역할 텍스트를 입력하세요.")
            return
        if not is_transformers_available():
            self._status.setText("⚠ transformers/torch 미설치")
            return

        src, tgt = LANG_PAIRS[self._lang_cb.currentData()]
        self._save_settings()

        ready, msg = is_ready(_OFFLINE_MODEL, src, tgt)
        if not ready:
            model_id = get_download_model_id(_OFFLINE_MODEL, src, tgt)
            if model_id is None:
                self._status.setText(f"⚠ {msg}")
                return
            self._pending_translate = True
            self._pending_mode = "text"
            self._start_download(model_id, MODELS[_OFFLINE_MODEL]["type"])
        else:
            self._start_text_translate(src, tgt)

    def _start_text_translate(self, src: str, tgt: str):
        text = self._input.toPlainText().strip()
        self._set_busy(True)
        self._output.clear()

        worker = TranslateWorker(text, src, tgt, MODELS[_OFFLINE_MODEL]["type"])
        worker.signals.status.connect(self._status.setText)
        worker.signals.progress.connect(self._on_trans_progress)
        worker.signals.finished.connect(self._on_trans_done)
        worker.signals.error.connect(self._on_trans_error)
        self._pool.start(worker)

    # ── 온라인 번역 ───────────────────────────────────────────────────

    def _open_online(self):
        """텍스트를 클립보드에 복사하고 선택한 서비스를 브라우저로 연다."""
        text = self._get_current_text()
        if not text:
            self._status.setText("⚠ 번역할 텍스트가 없습니다.")
            return

        QApplication.clipboard().setText(text)
        service = self._online_service_cb.currentText()
        url = _ONLINE_TRANS.get(service, "https://translate.google.com/")
        webbrowser.open(url)
        self._status.setText(
            f"📋 {len(text):,}자 복사됨 — {service} 열림. 브라우저에서 Ctrl+V 하세요."
        )

    def _get_current_text(self) -> str:
        """현재 탭에서 번역할 텍스트를 반환한다."""
        if self._tabs.currentIndex() == 0:
            # 페이지 탭 — 선택 페이지 텍스트 추출 (메인 스레드, fitz-safe)
            if self._page_callbacks is None or not self._page_callbacks["is_open"]():
                return ""
            pages = self._selected_pages()
            if not pages:
                return ""
            pages_data = self._page_callbacks["get_page_data"](pages)
            parts = [d for _, d in pages_data if isinstance(d, str) and d.strip()]
            return "\n\n".join(parts)
        else:
            return self._input.toPlainText().strip()

    # ── Ollama 번역 ───────────────────────────────────────────────────

    def _refresh_ollama_models(self):
        """Ollama 실행 여부 확인 후 모델 목록을 갱신한다."""
        from utils.ollama_client import is_running, get_text_models

        self._ollama_refresh_btn.setEnabled(False)
        try:
            if not is_running():
                self._ollama_model_cb.clear()
                self._ollama_run_btn.setEnabled(False)
                self._ollama_install_btn.setVisible(False)
                self._ollama_status_lbl.setText(
                    "⚪ Ollama 미실행 — 터미널에서 ollama serve 를 실행하세요"
                )
                return

            models = get_text_models()
            self._ollama_model_cb.clear()
            if models:
                self._ollama_model_cb.addItems(models)
                self._ollama_run_btn.setEnabled(True)
                self._ollama_install_btn.setVisible(False)
                self._ollama_status_lbl.setText(
                    f"🟢 Ollama 연결됨 — {len(models)}개 모델"
                )
            else:
                self._ollama_run_btn.setEnabled(False)
                self._ollama_install_btn.setVisible(True)
                self._ollama_status_lbl.setText(
                    f"🟡 Ollama 실행 중 — 모델 없음 ({_DEFAULT_OLLAMA_MODEL} 설치 권장)"
                )
        finally:
            self._ollama_refresh_btn.setEnabled(True)

    def _install_default_ollama_model(self):
        self._ollama_install_btn.setEnabled(False)
        self._ollama_refresh_btn.setEnabled(False)
        self._ollama_status_lbl.setText(f"📥 {_DEFAULT_OLLAMA_MODEL} 다운로드 중…")
        self._ollama_pull_thread = _OllamaPullThread(_DEFAULT_OLLAMA_MODEL, self)
        self._ollama_pull_thread.progress.connect(
            lambda msg: self._ollama_status_lbl.setText(f"📥 {msg[:80]}")
        )
        self._ollama_pull_thread.finished.connect(self._on_ollama_pull_done)
        self._ollama_pull_thread.start()

    def _on_ollama_pull_done(self, ok: bool, msg: str):
        self._ollama_install_btn.setEnabled(True)
        self._ollama_refresh_btn.setEnabled(True)
        if ok:
            self._ollama_status_lbl.setText(f"✅ {msg} 설치 완료")
            self._refresh_ollama_models()
        else:
            self._ollama_status_lbl.setText(f"⚠ 모델 설치 실패: {msg}")

    def _run_ollama(self):
        """현재 탭에 맞는 Ollama 번역을 시작한다."""
        model = self._ollama_model_cb.currentText()
        if not model or model.startswith("──"):
            self._status.setText("⚠ Ollama 모델을 선택하세요.")
            return
        src, tgt = LANG_PAIRS[self._lang_cb.currentData()]

        if self._tabs.currentIndex() == 0:
            self._start_ollama_page_translate(model, src, tgt)
        else:
            self._start_ollama_text_translate(model, src, tgt)

    def _start_ollama_text_translate(self, model: str, src: str, tgt: str):
        text = self._input.toPlainText().strip()
        if not text:
            self._status.setText("⚠ 번역할 텍스트를 입력하세요.")
            return
        self._set_busy(True)
        self._output.clear()

        from workers.ollama_worker import OllamaTranslateWorker

        worker = OllamaTranslateWorker(text, src, tgt, model)
        worker.signals.status.connect(self._status.setText)
        worker.signals.progress.connect(self._on_trans_progress)
        worker.signals.finished.connect(self._on_trans_done)
        worker.signals.error.connect(self._on_trans_error)
        self._pool.start(worker)

    def _start_ollama_page_translate(self, model: str, src: str, tgt: str):
        if self._page_callbacks is None or not self._page_callbacks["is_open"]():
            self._status.setText("⚠ PDF가 열려 있지 않습니다.")
            return
        pages = self._selected_pages()
        if not pages:
            return
        self._status.setText("페이지 데이터 준비 중…")
        pages_data = self._page_callbacks["get_page_data"](pages)
        if not pages_data:
            self._status.setText("⚠ 페이지 데이터를 가져오지 못했습니다.")
            return
        self._set_busy(True)
        self._output.clear()

        from workers.ollama_worker import OllamaPageTranslateWorker

        worker = OllamaPageTranslateWorker(pages_data, src, tgt, model)
        worker.signals.status.connect(self._status.setText)
        worker.signals.progress.connect(self._on_trans_progress)
        worker.signals.finished.connect(self._on_trans_done)
        worker.signals.error.connect(self._on_trans_error)
        self._pool.start(worker)

    # ── 모델 다운로드 ─────────────────────────────────────────────────

    def _start_download(self, model_id: str, model_type: str):
        self._set_busy(True)
        self._status.setText("📥 NLLB-200 모델 다운로드 중… (약 1.2 GB, 최초 1회)")

        worker = DownloadModelWorker(model_id, model_type)
        worker.signals.status.connect(self._status.setText)
        worker.signals.finished.connect(self._on_download_done)
        worker.signals.error.connect(self._on_download_error)
        self._pool.start(worker)

    def _on_download_done(self, _msg: str):
        if self._pending_translate:
            mode = self._pending_mode
            self._pending_translate = False
            self._pending_mode = None
            src, tgt = LANG_PAIRS[self._lang_cb.currentData()]
            if mode == "page":
                self._start_page_translate(src, tgt)
            else:
                self._start_text_translate(src, tgt)
        else:
            self._set_busy(False)
            self._status.setText("✅ 다운로드 완료 — 이제 오프라인으로 사용 가능합니다")

    def _on_download_error(self, err: str):
        self._pending_translate = False
        self._pending_mode = None
        self._set_busy(False)
        self._status.setText(f"⚠ 다운로드 실패: {err}")

    # ── 번역 진행/완료 핸들러 ─────────────────────────────────────────

    def _on_trans_progress(self, done: int, total: int):
        self._progress.setMaximum(total)
        self._progress.setValue(done)

    def _on_trans_done(self, text: str):
        self._set_busy(False)
        self._output.setPlainText(text)
        self._status.setText(f"✅ 번역 완료 — {len(text):,}자")

    def _on_trans_error(self, err: str):
        self._set_busy(False)
        self._status.setText(f"⚠ {err}")

    # ── 헬퍼 ──────────────────────────────────────────────────────────

    def _set_busy(self, busy: bool):
        self._progress.setMaximum(0 if busy else 100)
        self._progress.setVisible(busy)
        self._run_btn.setEnabled(not busy)
        self._online_btn.setEnabled(not busy)
        # Ollama 번역 버튼은 실제 모델이 선택돼 있을 때만 활성 (구분선 제외)
        cur = self._ollama_model_cb.currentText()
        has_model = bool(cur) and not cur.startswith("──")
        self._ollama_run_btn.setEnabled(not busy and has_model)
        self._ollama_refresh_btn.setEnabled(not busy)
        self._ollama_install_btn.setEnabled(not busy)

    def _copy_output(self):
        text = self._output.toPlainText()
        if text:
            QApplication.clipboard().setText(text)

    # ── 배너 표시 갱신 ────────────────────────────────────────────────

    def _refresh_install_banners(self):
        """transformers 설치 여부 → 모델 다운로드 여부 순서로 배너를 갱신."""
        settings = QSettings()
        trans_ok = is_transformers_available()
        hide_trans = settings.value(
            "setup/transformers_banner_never_prompt", False, bool
        )
        hide_model = settings.value(
            "setup/translation_models_never_prompt", False, bool
        )
        self._trans_banner.setVisible((not trans_ok) and (not hide_trans))
        if trans_ok:
            installed = is_model_downloaded(NLLB_MODEL_ID)
            self._model_banner.setVisible((not installed) and (not hide_model))
        else:
            self._model_banner.setVisible(False)

    # alias (예전 코드 호환)
    def _refresh_model_banner(self):
        self._refresh_install_banners()

    # ── transformers 설치 배너 ────────────────────────────────────────

    def _build_transformers_banner(self) -> QFrame:
        """transformers/torch 미설치 시 표시할 안내 배너."""
        banner = QFrame()
        banner.setObjectName("transBanner")
        banner.setStyleSheet(
            "QFrame#transBanner { background: #fff1f2; border: 1.5px solid #fb7185;"
            " border-radius: 8px; }"
            "QLabel { background: transparent; color: #9f1239; }"
        )
        col = QVBoxLayout(banner)
        col.setContentsMargins(12, 10, 12, 10)
        col.setSpacing(6)

        info = QLabel(
            "⚠ 오프라인 번역 엔진(transformers / torch)이 설치되어 있지 않습니다.\n"
            "설치하면 인터넷 없이 오프라인 번역을 사용할 수 있습니다. (약 300 MB)"
        )
        info.setWordWrap(True)
        info.setStyleSheet("font-size: 11px;")
        col.addWidget(info)

        self._trans_status_lbl = QLabel("")
        self._trans_status_lbl.setStyleSheet("font-size: 11px; color: #4361ee;")
        self._trans_status_lbl.setVisible(False)
        col.addWidget(self._trans_status_lbl)

        btn_row = QHBoxLayout()
        self._install_trans_btn = QPushButton("📥 지금 설치")
        self._install_trans_btn.setStyleSheet(
            "QPushButton { background: #fb7185; color: #fff; border: none;"
            " border-radius: 5px; padding: 5px 12px; font-weight: 700; font-size: 12px; }"
            "QPushButton:hover { background: #e11d48; }"
            "QPushButton:disabled { background: #fda4af; color: #fff; }"
        )
        self._install_trans_btn.clicked.connect(self._install_transformers)
        btn_row.addWidget(self._install_trans_btn)
        hide_btn = QPushButton("다시 보지 않기")
        hide_btn.setStyleSheet(
            "QPushButton { background: transparent; color: #9f1239; border: none;"
            " padding: 5px 8px; font-size: 11px; }"
            "QPushButton:hover { text-decoration: underline; }"
        )
        hide_btn.clicked.connect(self._hide_transformers_banner)
        btn_row.addWidget(hide_btn)
        btn_row.addStretch()
        col.addLayout(btn_row)
        return banner

    def _hide_transformers_banner(self):
        QSettings().setValue("setup/transformers_banner_never_prompt", True)
        self._trans_banner.setVisible(False)

    def _install_transformers(self):
        self._install_trans_btn.setEnabled(False)
        self._install_trans_btn.setText("⏳ 설치 중…")
        self._trans_status_lbl.setText("transformers · torch · sentencepiece 설치 중…")
        self._trans_status_lbl.setVisible(True)

        self._trans_thread = _TransformersInstallThread(self)
        self._trans_thread.finished.connect(self._on_transformers_installed)
        self._trans_thread.start()

    def _on_transformers_installed(self, ok: bool, err: str):
        if ok:
            self._trans_status_lbl.setStyleSheet(
                "font-size: 11px; color: #1a7a48; font-weight: 700;"
            )
            self._trans_status_lbl.setText("✅ 설치 완료!")
            QTimer.singleShot(1500, self._refresh_install_banners)
        else:
            self._trans_status_lbl.setStyleSheet("font-size: 11px; color: #d63060;")
            self._trans_status_lbl.setText(f"❌ 설치 실패: {err[:120]}")
            self._install_trans_btn.setText("다시 시도")
            self._install_trans_btn.setEnabled(True)

    # ── 오프라인 모델 배너 ─────────────────────────────────────────────

    def _build_model_banner(self) -> QFrame:
        """NLLB 모델 미설치 시 표시할 안내 배너를 생성한다."""
        from PySide6.QtWidgets import QFrame

        banner = QFrame()
        banner.setObjectName("modelBanner")
        banner.setStyleSheet(
            "QFrame#modelBanner { background: #fffbeb; border: 1.5px solid #f59e0b;"
            " border-radius: 8px; padding: 2px; }"
        )
        row = QHBoxLayout(banner)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(8)

        lbl = QLabel(
            "📦 오프라인 번역 모델이 설치되어 있지 않습니다.\n"
            "NLLB-200 모델 설치 후 인터넷 없이 번역할 수 있습니다. (약 1.2 GB)"
        )
        lbl.setStyleSheet("background: transparent; color: #92400e; font-size: 11px;")
        lbl.setWordWrap(True)
        row.addWidget(lbl, stretch=1)

        self._install_model_btn = QPushButton("📥 지금 설치")
        self._install_model_btn.setStyleSheet(
            "QPushButton { background: #f59e0b; color: #fff; border: none;"
            " border-radius: 5px; padding: 5px 12px; font-weight: 700; font-size: 12px; }"
            "QPushButton:hover { background: #d97706; }"
            "QPushButton:disabled { background: #fcd34d; color: #92400e; }"
        )
        self._install_model_btn.clicked.connect(self._install_model_now)
        row.addWidget(self._install_model_btn)

        hide_btn = QPushButton("다시 보지 않기")
        hide_btn.setStyleSheet(
            "QPushButton { background: transparent; color: #92400e; border: none;"
            " padding: 5px 8px; font-size: 11px; }"
            "QPushButton:hover { text-decoration: underline; }"
        )
        hide_btn.clicked.connect(self._hide_model_banner)
        row.addWidget(hide_btn)

        return banner

    def _hide_model_banner(self):
        QSettings().setValue("setup/translation_models_never_prompt", True)
        self._model_banner.setVisible(False)

    def _install_model_now(self):
        """배너의 설치 버튼 — 번역을 시작하지 않고 다운로드만 수행한다."""
        model_id = NLLB_MODEL_ID
        self._install_model_btn.setEnabled(False)
        self._install_model_btn.setText("⏳ 설치 중…")
        self._set_busy(True)
        self._status.setText("📥 NLLB-200 모델 다운로드 중… (약 1.2 GB, 최초 1회)")

        worker = DownloadModelWorker(model_id, "nllb")
        worker.signals.status.connect(self._status.setText)
        worker.signals.finished.connect(self._on_banner_download_done)
        worker.signals.error.connect(self._on_download_error)
        self._pool.start(worker)

    def _on_banner_download_done(self, _msg: str):
        self._set_busy(False)
        self._status.setText("✅ 설치 완료 — 오프라인 번역을 사용할 수 있습니다")
        self._refresh_model_banner()  # 배너 숨김
