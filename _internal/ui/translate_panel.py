# ui/translate_panel.py — PDF 번역 패널 (pdf2zh)
from __future__ import annotations
import os
from PySide6.QtCore import QThreadPool, Signal
from PySide6.QtWidgets import (
    QDockWidget,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QComboBox,
    QLineEdit,
    QCheckBox,
    QProgressBar,
    QGroupBox,
    QFormLayout,
    QFrame,
)
from workers.pdf2zh_worker import (
    SERVICES,
    LANG_PAIRS,
    DEFAULT_OLLAMA_HOST,
    DEFAULT_OLLAMA_MODEL,
    is_pdf2zh_available,
    Pdf2ZhWorker,
)
from ui.i18n import normalize_translation_pair_id, translation_pair_items
from utils.settings import AppSettings


class TranslatePanel(QDockWidget):
    """pdf2zh 기반 PDF 전체 번역 패널.

    온라인: Google, Bing, DeepL, OpenAI, DeepSeek
    오프라인: Ollama (로컬 LLM)

    번역 완료 시 open_requested(path) 시그널로 결과 PDF 경로를 알린다.
    """

    open_requested = Signal(str)  # 번역 결과 PDF 를 앱에서 열도록 요청

    def __init__(self, doc, settings: AppSettings, parent=None):
        super().__init__("PDF 번역 (pdf2zh)", parent)
        self._doc = doc
        self._settings = settings
        self._pool = QThreadPool.globalInstance()
        self._mono_path = ""
        self._dual_path = ""

        root = QWidget()
        lay = QVBoxLayout(root)
        lay.setSpacing(6)

        # ── 서비스 선택 ──────────────────────────────────────────────
        svc_row = QHBoxLayout()
        svc_row.addWidget(QLabel("서비스:"))
        self._svc_cb = QComboBox()
        self._svc_cb.addItems(list(SERVICES.keys()))
        self._svc_cb.setToolTip(
            "Google / Bing: 무료, 인터넷 필요\n"
            "DeepL / OpenAI / DeepSeek: API 키 필요\n"
            "Ollama: 완전 오프라인 (로컬 LLM)"
        )
        self._svc_cb.currentTextChanged.connect(self._on_svc_changed)
        svc_row.addWidget(self._svc_cb, stretch=1)
        lay.addLayout(svc_row)

        # API 키 입력 (유료 서비스 선택 시만 표시)
        self._key_widget = QWidget()
        key_row = QHBoxLayout(self._key_widget)
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.addWidget(QLabel("API 키:"))
        self._api_key_edit = QLineEdit()
        self._api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key_edit.setPlaceholderText("서비스 API 키 입력")
        key_row.addWidget(self._api_key_edit)
        lay.addWidget(self._key_widget)

        # Ollama 설정 (Ollama 선택 시만 표시)
        self._ollama_box = QGroupBox("Ollama 설정")
        ollama_form = QFormLayout(self._ollama_box)
        ollama_form.setSpacing(4)
        self._ollama_host_edit = QLineEdit(DEFAULT_OLLAMA_HOST)
        self._ollama_model_edit = QLineEdit(DEFAULT_OLLAMA_MODEL)
        self._ollama_model_edit.setPlaceholderText("예: gemma4:e4b  llama3.2  mistral")
        ollama_form.addRow("호스트:", self._ollama_host_edit)
        ollama_form.addRow("모델:", self._ollama_model_edit)
        lay.addWidget(self._ollama_box)

        # ── 번역 방향 ────────────────────────────────────────────────
        lang_row = QHBoxLayout()
        lang_row.addWidget(QLabel("방향:"))
        self._lang_cb = QComboBox()
        for pair_id, label in translation_pair_items(settings.ui_language):
            self._lang_cb.addItem(label, pair_id)
        lang_row.addWidget(self._lang_cb, stretch=1)
        lay.addLayout(lang_row)

        # ── 출력 형식 ────────────────────────────────────────────────
        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("출력:"))
        self._chk_mono = QCheckBox("번역본")
        self._chk_dual = QCheckBox("이중 (원문+번역)")
        self._chk_mono.setToolTip("번역문만 있는 PDF")
        self._chk_dual.setToolTip("원문과 번역문을 나란히 보여주는 PDF")
        self._chk_mono.setChecked(True)
        self._chk_dual.setChecked(True)
        out_row.addWidget(self._chk_mono)
        out_row.addWidget(self._chk_dual)
        out_row.addStretch()
        lay.addLayout(out_row)

        # 구분선
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #45475a;")
        lay.addWidget(sep)

        # ── 실행 버튼 ────────────────────────────────────────────────
        btn_row = QHBoxLayout()
        self._run_btn = QPushButton("▶ 번역 시작")
        self._run_btn.setToolTip(
            "현재 열린 PDF 파일 전체를 번역합니다\n"
            "수식·표·레이아웃은 원본 그대로 유지됩니다"
        )
        self._run_btn.clicked.connect(self._run)
        btn_row.addWidget(self._run_btn)
        btn_row.addStretch()
        lay.addLayout(btn_row)

        # pdf2zh 미설치 안내
        self._warn = QLabel("⚠ pdf2zh 미설치 — pip install pdf2zh")
        self._warn.setStyleSheet("color: #f38ba8; font-size: 11px;")
        self._warn.setVisible(not is_pdf2zh_available())
        lay.addWidget(self._warn)

        # 진행 바 + 상태 메시지
        self._progress = QProgressBar()
        self._progress.setMaximum(0)  # indeterminate
        self._progress.setVisible(False)
        lay.addWidget(self._progress)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        lay.addWidget(self._status)

        # ── 결과 열기 버튼 ───────────────────────────────────────────
        result_row = QHBoxLayout()
        self._open_mono_btn = QPushButton("📄 번역본 열기")
        self._open_mono_btn.setToolTip("번역된 PDF를 앱에서 엽니다")
        self._open_mono_btn.setEnabled(False)
        self._open_mono_btn.clicked.connect(lambda: self._open_result(self._mono_path))
        self._open_dual_btn = QPushButton("📑 이중본 열기")
        self._open_dual_btn.setToolTip("원문+번역 나란히 보기 PDF를 앱에서 엽니다")
        self._open_dual_btn.setEnabled(False)
        self._open_dual_btn.clicked.connect(lambda: self._open_result(self._dual_path))
        result_row.addWidget(self._open_mono_btn)
        result_row.addWidget(self._open_dual_btn)
        result_row.addStretch()
        lay.addLayout(result_row)

        lay.addStretch()
        self.setWidget(root)
        self.setMinimumWidth(300)

        self._load_settings()
        self._on_svc_changed(self._svc_cb.currentText())

    # ── 설정 저장/복원 ───────────────────────────────────────────────

    def _load_settings(self):
        for cb in (self._svc_cb, self._lang_cb):
            cb.blockSignals(True)
        try:
            if self._settings.pdf2zh_service in SERVICES:
                self._svc_cb.setCurrentText(self._settings.pdf2zh_service)
            pair_id = normalize_translation_pair_id(self._settings.pdf2zh_lang)
            idx = self._lang_cb.findData(pair_id)
            if idx >= 0:
                self._lang_cb.setCurrentIndex(idx)
            if self._settings.pdf2zh_ollama_host:
                self._ollama_host_edit.setText(self._settings.pdf2zh_ollama_host)
            if self._settings.pdf2zh_ollama_model:
                self._ollama_model_edit.setText(self._settings.pdf2zh_ollama_model)
            self._chk_mono.setChecked(self._settings.pdf2zh_output_mono)
            self._chk_dual.setChecked(self._settings.pdf2zh_output_dual)
        finally:
            for cb in (self._svc_cb, self._lang_cb):
                cb.blockSignals(False)

    def _save_settings(self):
        self._settings.pdf2zh_service = self._svc_cb.currentText()
        self._settings.pdf2zh_lang = self._lang_cb.currentData()
        self._settings.pdf2zh_ollama_host = self._ollama_host_edit.text().strip()
        self._settings.pdf2zh_ollama_model = self._ollama_model_edit.text().strip()
        self._settings.pdf2zh_output_mono = self._chk_mono.isChecked()
        self._settings.pdf2zh_output_dual = self._chk_dual.isChecked()
        self._settings.save()

    # ── 서비스 콤보 변경 ─────────────────────────────────────────────

    def _on_svc_changed(self, name: str):
        info = SERVICES.get(name, {})
        self._key_widget.setVisible(bool(info.get("key_env")))
        self._ollama_box.setVisible(info.get("id") == "ollama")
        self._save_settings()

    # ── 번역 실행 ────────────────────────────────────────────────────

    def _run(self):
        if not self._doc.is_open:
            self._status.setText("⚠ 열린 PDF가 없습니다.")
            return
        if not is_pdf2zh_available():
            self._status.setText("⚠ pdf2zh 미설치 — pip install pdf2zh")
            return

        pdf_path = getattr(self._doc, "path", None)
        if not pdf_path:
            self._status.setText("⚠ 파일 경로를 찾을 수 없습니다.")
            return
        if not (self._chk_mono.isChecked() or self._chk_dual.isChecked()):
            self._status.setText("⚠ 출력 형식을 하나 이상 선택하세요.")
            return

        svc_name = self._svc_cb.currentText()
        svc_info = SERVICES[svc_name]
        lang_in, lang_out = LANG_PAIRS[self._lang_cb.currentData()]

        # API 키 확인 (유료 서비스)
        api_key = ""
        if svc_info.get("key_env"):
            api_key = self._api_key_edit.text().strip()
            if not api_key:
                self._status.setText(f"⚠ {svc_name} API 키를 입력하세요.")
                return

        self._save_settings()
        self._run_btn.setEnabled(False)
        self._open_mono_btn.setEnabled(False)
        self._open_dual_btn.setEnabled(False)
        self._mono_path = ""
        self._dual_path = ""
        self._progress.setVisible(True)
        self._status.setText("번역 준비 중…")

        worker = Pdf2ZhWorker(
            pdf_path=str(pdf_path),
            lang_in=lang_in,
            lang_out=lang_out,
            service_id=svc_info["id"],
            api_key=api_key,
            ollama_host=self._ollama_host_edit.text().strip(),
            ollama_model=self._ollama_model_edit.text().strip(),
        )
        worker.signals.status.connect(self._status.setText)
        worker.signals.finished.connect(self._on_finished)
        worker.signals.error.connect(self._on_error)
        self._pool.start(worker)

    # ── 완료/오류 핸들러 ─────────────────────────────────────────────

    def _on_finished(self, mono_path: str, dual_path: str):
        self._progress.setVisible(False)
        self._run_btn.setEnabled(True)
        self._mono_path = mono_path
        self._dual_path = dual_path

        parts = []
        if mono_path and os.path.exists(mono_path):
            self._open_mono_btn.setEnabled(True)
            parts.append("번역본")
        if dual_path and os.path.exists(dual_path):
            self._open_dual_btn.setEnabled(True)
            parts.append("이중본")

        self._status.setText(
            f"✅ 번역 완료 — {', '.join(parts)} 생성됨\n"
            f"📁 {os.path.dirname(mono_path or dual_path)}"
        )

    def _on_error(self, err: str):
        self._progress.setVisible(False)
        self._run_btn.setEnabled(True)
        self._status.setText(f"⚠ 오류: {err}")

    def _open_result(self, path: str):
        if path and os.path.exists(path):
            self.open_requested.emit(path)
        else:
            self._status.setText("⚠ 파일을 찾을 수 없습니다.")

    # ── 탭 전환 시 호출 ──────────────────────────────────────────────

    def set_doc(self, doc) -> None:
        """탭 전환 시 현재 문서를 교체한다."""
        self._doc = doc
