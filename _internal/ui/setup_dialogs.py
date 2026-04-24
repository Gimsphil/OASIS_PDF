# ui/setup_dialogs.py
"""
선택적 외부 의존성 자동 설치 다이얼로그.

흐름:
  1. LibreOffice  → 첫 실행 시 권장 (DOCX→HWP 변환 품질 향상)
  2. Ollama       → Vision OCR / 로컬 번역 첫 사용 시
  3. 번역 모델   → 번역 탭 최초 사용 시

외부에서 사용하는 API:
    from ui.setup_dialogs import DependencyManager

    # 앱 시작 후 (main_window.py)
    DependencyManager.instance().check_first_run(self)

    # 기능 사용 직전
    if not DependencyManager.instance().ensure_libreoffice(self):
        return   # 사용자가 거부
    if not DependencyManager.instance().ensure_ollama(self, '번역'):
        return
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from PySide6.QtCore import Qt, QObject, QSettings, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import logging

logger = logging.getLogger("pdf_editor.setup")

# ── 스타일 (Catppuccin Mocha) ───────────────────────────────────────────
_BG = "#1e1e2e"
_SURFACE = "#313244"
_TEXT = "#cdd6f4"
_SUBTEXT = "#a6adc8"
_ACCENT = "#89b4fa"
_GREEN = "#a6e3a1"
_YELLOW = "#f9e2af"
_RED = "#f38ba8"

_DIALOG_SS = f"""
QDialog   {{ background: {_BG}; color: {_TEXT}; }}
QWidget   {{ color: {_TEXT}; }}
QLabel    {{ background: transparent; color: {_TEXT}; }}
QTextEdit {{
    background: #11111b; color: #6c7086;
    border: 1px solid {_SURFACE}; border-radius: 4px;
    font-family: Consolas, monospace; font-size: 11px;
}}
QProgressBar {{
    background: {_SURFACE}; border: none; border-radius: 4px;
    height: 8px; text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background: {_ACCENT}; border-radius: 4px; }}
QFrame[frameShape="4"] {{ color: {_SURFACE}; max-height: 1px; }}
"""

_BTN_PRIMARY = f"""
QPushButton {{
    background: {_ACCENT}; color: #11111b; border: none;
    border-radius: 6px; padding: 8px 22px;
    font-weight: bold; font-size: 13px;
}}
QPushButton:hover   {{ background: #b4d0ff; }}
QPushButton:pressed {{ background: #6ba3f5; }}
QPushButton:disabled {{ background: {_SURFACE}; color: {_SUBTEXT}; }}
"""

_BTN_SECONDARY = f"""
QPushButton {{
    background: transparent; color: {_SUBTEXT};
    border: 1px solid {_SURFACE}; border-radius: 6px;
    padding: 8px 16px; font-size: 13px;
}}
QPushButton:hover {{ border-color: {_ACCENT}; color: {_TEXT}; }}
"""

_BTN_LINK = f"""
QPushButton {{
    background: transparent; color: {_RED};
    border: none; padding: 8px 16px; font-size: 12px;
}}
QPushButton:hover {{ color: #ff8fa3; text-decoration: underline; }}
"""

_CARD_SS = f"""
QWidget {{ background: {_SURFACE}; border-radius: 8px; }}
QLabel  {{ background: transparent; }}
"""


# ──────────────────────────────────────────────────────────────────────────────
# 유틸
# ──────────────────────────────────────────────────────────────────────────────


def _find_soffice() -> str | None:
    """LibreOffice soffice.exe 경로 반환. 없으면 None."""
    candidates = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return shutil.which("soffice") or shutil.which("libreoffice")


def _winget_ok() -> bool:
    """winget 명령을 사용할 수 있는지 확인."""
    return shutil.which("winget") is not None


def _ollama_ok() -> bool:
    """ollama 명령이 존재하는지 확인."""
    return shutil.which("ollama") is not None


def _strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*[mGKHFJ]|\r", "", text)


# ──────────────────────────────────────────────────────────────────────────────
# 워커 스레드
# ──────────────────────────────────────────────────────────────────────────────


class _WingetThread(QThread):
    """winget 으로 패키지를 설치한다."""

    status = Signal(str)
    log = Signal(str)
    ok = Signal()
    err = Signal(str)

    # winget 이미 설치됨 반환 코드
    _ALREADY = {-1978335189, 0x8A150022}

    def __init__(self, pkg_id: str, *, parent=None):
        super().__init__(parent)
        self._pkg = pkg_id

    def run(self):
        try:
            self.status.emit("다운로드 및 설치 중…")
            self.log.emit(f"▶ winget install --id {self._pkg}")
            proc = subprocess.Popen(
                [
                    "winget",
                    "install",
                    "--id",
                    self._pkg,
                    "--silent",
                    "--accept-package-agreements",
                    "--accept-source-agreements",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for raw in proc.stdout:
                line = _strip_ansi(raw).strip()
                if line:
                    self.log.emit(line)
            proc.wait()
            if proc.returncode in self._ALREADY or proc.returncode == 0:
                self.ok.emit()
            else:
                self.err.emit(f"winget 종료 코드: {proc.returncode}")
        except Exception as e:
            self.err.emit(str(e))


class _DownloadThread(QThread):
    """URL → 파일 다운로드 (진행률 포함)."""

    progress = Signal(int, int, float)  # downloaded, total, KB/s
    status = Signal(str)
    log = Signal(str)
    done = Signal(str)  # 저장된 경로
    err = Signal(str)

    def __init__(self, url: str, dest: str, *, parent=None):
        super().__init__(parent)
        self._url = url
        self._dest = dest
        self._stop = False

    def cancel(self):
        self._stop = True

    def run(self):
        try:
            self.status.emit("설치 파일 다운로드 중…")
            self.log.emit(f"▶ 다운로드: {self._url}")
            req = urllib.request.Request(
                self._url, headers={"User-Agent": "OASIS PDF/2.0"}
            )
            with (
                urllib.request.urlopen(req, timeout=60) as resp,
                open(self._dest, "wb") as f,
            ):
                total = int(resp.headers.get("Content-Length", 0))
                done = 0
                t0 = time.time()
                while True:
                    if self._stop:
                        self.err.emit("취소됨")
                        return
                    chunk = resp.read(131_072)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    elapsed = max(time.time() - t0, 0.001)
                    self.progress.emit(done, total, done / elapsed / 1024)
            self.log.emit(f"✔ 다운로드 완료 ({done / 1_048_576:.1f} MB)")
            self.done.emit(self._dest)
        except Exception as e:
            self.err.emit(str(e))


class _RunInstallThread(QThread):
    """설치 실행 파일 (MSI / EXE) 을 실행하고 완료를 기다린다."""

    status = Signal(str)
    log = Signal(str)
    ok = Signal()
    err = Signal(str)

    def __init__(self, cmd: list[str], *, use_msiexec=False, parent=None):
        super().__init__(parent)
        self._cmd = cmd
        self._use_msiexec = use_msiexec

    def run(self):
        try:
            if self._use_msiexec:
                self.status.emit("설치 중… (UAC 창이 나타나면 [예]를 눌러주세요)")
                self.log.emit(f'▶ msiexec /i "{self._cmd[0]}" /quiet /norestart')
                result = subprocess.run(
                    ["msiexec", "/i", self._cmd[0], "/quiet", "/norestart"],
                    capture_output=True,
                    timeout=600,
                )
            else:
                self.status.emit("설치 중…")
                self.log.emit(f"▶ {' '.join(self._cmd)}")
                result = subprocess.run(self._cmd, capture_output=True, timeout=300)
            if result.returncode == 0:
                self.log.emit("✔ 설치 완료")
                self.ok.emit()
            else:
                self.err.emit(f"설치 종료 코드: {result.returncode}")
        except subprocess.TimeoutExpired:
            self.err.emit("설치 시간이 너무 오래 걸립니다 (10분 초과)")
        except Exception as e:
            self.err.emit(str(e))


# ──────────────────────────────────────────────────────────────────────────────
# 공통 진행 다이얼로그
# ──────────────────────────────────────────────────────────────────────────────


class _ProgressDialog(QDialog):
    """설치/다운로드 진행 상황을 보여주는 다이얼로그."""

    def __init__(self, title: str, *, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setFixedWidth(500)
        self.setStyleSheet(_DIALOG_SS)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.CustomizeWindowHint
        )
        self._build_ui()
        self._threads: list[QThread] = []

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(10)

        self._lbl_status = QLabel("준비 중…")
        self._lbl_status.setFont(QFont("Malgun Gothic", 12, QFont.Weight.Bold))
        lay.addWidget(self._lbl_status)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        self._bar.setFixedHeight(10)
        lay.addWidget(self._bar)

        self._lbl_detail = QLabel("")
        self._lbl_detail.setStyleSheet(f"color: {_SUBTEXT}; font-size: 11px;")
        lay.addWidget(self._lbl_detail)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        lay.addWidget(sep)

        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setFixedHeight(130)
        lay.addWidget(self._log)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self._btn_cancel = QPushButton("취소")
        self._btn_cancel.setStyleSheet(_BTN_SECONDARY)
        btn_row.addWidget(self._btn_cancel)
        lay.addLayout(btn_row)

    # ── 공개 ────────────────────────────────────────────────────────

    def set_indeterminate(self):
        self._bar.setRange(0, 0)

    def set_progress(self, done: int, total: int, speed_kbs: float = 0):
        if total > 0:
            self._bar.setRange(0, 100)
            self._bar.setValue(int(done * 100 / total))
            done_mb = done / 1_048_576
            total_mb = total / 1_048_576
            speed_str = (
                f"{speed_kbs / 1024:.1f} MB/s"
                if speed_kbs > 1024
                else f"{speed_kbs:.0f} KB/s"
            )
            if speed_kbs > 0:
                eta = int((total - done) / speed_kbs / 1024)
                eta_str = f"{eta // 60}분 {eta % 60}초" if eta >= 60 else f"{eta}초"
            else:
                eta_str = "계산 중…"
            self._lbl_detail.setText(
                f"{done_mb:.0f} MB / {total_mb:.0f} MB"
                f"  ·  {speed_str}  ·  남은 시간: 약 {eta_str}"
            )
        else:
            self._bar.setRange(0, 0)

    def set_status(self, text: str):
        self._lbl_status.setText(text)

    def append_log(self, line: str):
        self._log.append(line)
        sb = self._log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def set_done(self, success: bool, message: str):
        self._bar.setRange(0, 100)
        self._bar.setValue(100 if success else 0)
        color = _GREEN if success else _RED
        self._lbl_status.setText(("✅ " if success else "❌ ") + message)
        self._lbl_status.setStyleSheet(
            f"color: {color}; font-size: 13px; font-weight: bold;"
        )
        self._lbl_detail.clear()
        self._btn_cancel.setText("닫기")
        try:
            self._btn_cancel.clicked.disconnect()
        except Exception:
            pass
        self._btn_cancel.clicked.connect(self.accept)

    def on_cancel(self, callback):
        try:
            self._btn_cancel.clicked.disconnect()
        except Exception:
            pass
        self._btn_cancel.clicked.connect(callback)

    def track(self, thread: QThread):
        """스레드를 등록해 GC 방지."""
        self._threads.append(thread)


# ──────────────────────────────────────────────────────────────────────────────
# 공통 정보 카드 위젯
# ──────────────────────────────────────────────────────────────────────────────


def _info_card(
    emoji: str, title: str, lines: list[str], title_color: str = _TEXT
) -> QWidget:
    w = QWidget()
    w.setStyleSheet(_CARD_SS)
    lay = QVBoxLayout(w)
    lay.setContentsMargins(14, 10, 14, 10)
    lay.setSpacing(4)

    top = QLabel(f"{emoji}  {title}")
    top.setFont(QFont("Malgun Gothic", 11, QFont.Weight.Bold))
    top.setStyleSheet(f"color: {title_color};")
    lay.addWidget(top)

    for line in lines:
        lbl = QLabel(f"   {line}")
        lbl.setStyleSheet(f"color: {_SUBTEXT}; font-size: 12px;")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

    return w


def _header_widget(emoji: str, title: str, subtitle: str) -> QWidget:
    w = QWidget()
    w.setStyleSheet(
        f"QWidget {{ background: {_SURFACE}; }} QLabel {{ background: transparent; }}"
    )
    lay = QHBoxLayout(w)
    lay.setContentsMargins(24, 18, 24, 18)
    lay.setSpacing(14)

    icon = QLabel(emoji)
    icon.setFont(QFont("Segoe UI Emoji", 34))
    icon.setFixedWidth(54)
    lay.addWidget(icon)

    txt = QVBoxLayout()
    t = QLabel(title)
    t.setFont(QFont("Malgun Gothic", 14, QFont.Weight.Bold))
    t.setStyleSheet(f"color: {_TEXT};")
    txt.addWidget(t)
    s = QLabel(subtitle)
    s.setStyleSheet(f"color: {_SUBTEXT}; font-size: 11px;")
    txt.addWidget(s)
    lay.addLayout(txt)
    return w


def _button_row(*buttons: QPushButton) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(24, 12, 24, 16)
    lay.setSpacing(8)
    for i, btn in enumerate(buttons):
        if i == 0:
            lay.addWidget(btn)
            lay.addStretch()
        else:
            lay.addWidget(btn)
    return w


# ──────────────────────────────────────────────────────────────────────────────
# LibreOffice 설치 다이얼로그
# ──────────────────────────────────────────────────────────────────────────────

# LibreOffice 26.2 stable MSI URL (winget 미사용 시 폴백)
_LO_VERSION = "26.2.2"
_LO_MSI_URL = (
    f"https://download.documentfoundation.org/libreoffice/stable/"
    f"{_LO_VERSION}/win/x86_64/LibreOffice_{_LO_VERSION}_Win_x86-64.msi"
)
_LO_WINGET_ID = "TheDocumentFoundation.LibreOffice"


class LibreOfficeSetupDialog(QDialog):
    """
    LibreOffice 설치를 안내하는 다이얼로그.

    [지금 설치] → winget 또는 MSI 직접 다운로드로 자동 설치.
    [나중에]    → 이번만 넘기기 (다음 실행 시 다시 물음).
    [사용 안 함] → QSettings에 기록, 이후 표시 안 함.
    """

    installed = Signal()

    def __init__(self, *, parent=None):
        super().__init__(parent)
        self.setWindowTitle("DOCX 파일 지원 설정")
        self.setFixedWidth(570)
        self.setStyleSheet(_DIALOG_SS)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.CustomizeWindowHint
        )
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(0)
        root.setContentsMargins(0, 0, 0, 0)

        # ── 헤더 ─────────────────────────────────────────────────
        root.addWidget(
            _header_widget(
                "📄",
                "DOCX 파일 완전 지원을 위한\nLibreOffice 설치",
                "무료 오픈소스 · 완전 로컬 동작 · 설치 후 인터넷 불필요",
            )
        )

        # ── 본문 ─────────────────────────────────────────────────
        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(20, 16, 20, 8)
        body_lay.setSpacing(10)

        body_lay.addWidget(
            _info_card(
                "✅",
                "설치하면 이런 점이 좋아집니다",
                [
                    "• DOCX 파일을 HWP로 정확하게 변환합니다",
                    "• 표, 이미지, 단락 서식이 그대로 유지됩니다",
                    "• 변환 품질이 크게 향상됩니다",
                ],
                title_color=_GREEN,
            )
        )

        body_lay.addWidget(
            _info_card(
                "⚠️",
                "설치하지 않으면",
                [
                    "• DOCX 파일을 열 수 있지만 텍스트만 가져옵니다",
                    "• 표, 이미지, 글꼴 서식이 사라집니다",
                    "• 나중에 언제든지 설정 메뉴에서 다시 설치할 수 있습니다",
                ],
                title_color=_YELLOW,
            )
        )

        body_lay.addWidget(
            _info_card(
                "ℹ️",
                "설치 정보",
                [
                    "• 제작사: The Document Foundation  |  라이선스: 무료 오픈소스 (MPL 2.0)",
                    "• 다운로드 크기: 약 350 MB  |  설치 후 크기: 약 800 MB",
                    "• 설치 시간: 인터넷 속도에 따라 3~15분 (자동 진행)",
                    "• 이미 LibreOffice가 설치되어 있다면 별도 설치 없이 자동 인식됩니다",
                ],
            )
        )

        root.addWidget(body)

        # ── 구분선 + 버튼 ─────────────────────────────────────────
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {_SURFACE};")
        root.addWidget(sep)

        skip_btn = QPushButton("이 기능 사용 안 함")
        skip_btn.setStyleSheet(_BTN_LINK)
        skip_btn.clicked.connect(self._on_skip)

        later_btn = QPushButton("나중에")
        later_btn.setStyleSheet(_BTN_SECONDARY)
        later_btn.clicked.connect(self.reject)

        self._install_btn = QPushButton("  ⬇  지금 설치  ")
        self._install_btn.setStyleSheet(_BTN_PRIMARY)
        self._install_btn.setDefault(True)
        self._install_btn.clicked.connect(self._on_install)

        root.addWidget(_button_row(skip_btn, later_btn, self._install_btn))

    # ── 슬롯 ────────────────────────────────────────────────────────

    def _on_skip(self):
        r = QMessageBox.question(
            self,
            "DOCX 기능 비활성화",
            "DOCX → HWP 변환 기능을 비활성화하시겠습니까?\n\n"
            '(설정 메뉴 → "DOCX 지원 설정"에서 언제든지 다시 켤 수 있습니다)',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if r == QMessageBox.StandardButton.Yes:
            QSettings().setValue("setup/libreoffice_skip", True)
            self.reject()

    def _on_install(self):
        self._install_btn.setEnabled(False)
        prog = _ProgressDialog("LibreOffice 설치 중", parent=self)
        prog.setModal(True)

        if _winget_ok():
            self._install_winget(prog)
        else:
            self._install_direct(prog)

        prog.exec()

        if _find_soffice():
            self.installed.emit()
            QMessageBox.information(
                self,
                "LibreOffice 설치 완료",
                "LibreOffice가 설치되었습니다.\n"
                "DOCX 파일을 열면 이제 서식이 정확하게 유지됩니다.",
            )
            self.accept()
        else:
            self._install_btn.setEnabled(True)

    def _install_winget(self, prog: _ProgressDialog):
        prog.set_indeterminate()
        prog.set_status("winget으로 LibreOffice 설치 중…")
        prog.append_log("💡 Windows 패키지 관리자(winget)를 사용합니다.")
        prog.append_log("   완전 자동으로 다운로드부터 설치까지 진행합니다.")
        prog.append_log("   UAC(사용자 계정 컨트롤) 창이 나타나면 [예]를 눌러주세요.\n")

        t = _WingetThread(_LO_WINGET_ID, parent=prog)
        t.status.connect(prog.set_status)
        t.log.connect(prog.append_log)
        t.ok.connect(lambda: prog.set_done(True, "LibreOffice 설치 완료!"))
        t.err.connect(
            lambda e: (
                prog.set_done(False, f"설치 실패: {e}"),
                prog.append_log("\n⚠️ 실패 시 [닫기] 후 다시 [지금 설치]를 눌러보세요."),
            )
        )
        prog.on_cancel(lambda: (t.terminate(), prog.reject()))
        prog.track(t)
        t.start()

    def _install_direct(self, prog: _ProgressDialog):
        """winget 없을 때: MSI 직접 다운로드 → msiexec 설치."""
        prog.set_status("LibreOffice 설치 파일 다운로드 중…")
        prog.append_log(f"💡 LibreOffice {_LO_VERSION} 공식 사이트에서 다운로드합니다.")
        prog.append_log(f"   크기: 약 350 MB\n")

        tmpdir = tempfile.mkdtemp(prefix="oasis_pdf_lo_")
        msi = os.path.join(tmpdir, f"LibreOffice_{_LO_VERSION}.msi")

        dl = _DownloadThread(_LO_MSI_URL, msi, parent=prog)
        dl.status.connect(prog.set_status)
        dl.log.connect(prog.append_log)
        dl.progress.connect(prog.set_progress)

        def _on_downloaded(path: str):
            prog.set_progress(100, 100)
            prog.append_log("\n▶ 설치 프로그램 실행 중…")
            inst = _RunInstallThread([path], use_msiexec=True, parent=prog)
            inst.status.connect(prog.set_status)
            inst.log.connect(prog.append_log)
            inst.ok.connect(lambda: prog.set_done(True, "LibreOffice 설치 완료!"))
            inst.err.connect(lambda e: prog.set_done(False, f"설치 실패: {e}"))
            prog.track(inst)
            inst.start()

        dl.done.connect(_on_downloaded)
        dl.err.connect(lambda e: prog.set_done(False, f"다운로드 실패: {e}"))
        prog.on_cancel(lambda: (dl.cancel(), prog.reject()))
        prog.track(dl)
        dl.start()


# ──────────────────────────────────────────────────────────────────────────────
# Ollama 설치 다이얼로그
# ──────────────────────────────────────────────────────────────────────────────

_OLLAMA_WINGET_ID = "Ollama.Ollama"
_OLLAMA_EXE_URL = "https://ollama.com/download/OllamaSetup.exe"


class OllamaSetupDialog(QDialog):
    """
    Ollama 설치를 안내하는 다이얼로그.
    Vision OCR 또는 로컬 번역 기능을 처음 사용할 때 표시.
    """

    installed = Signal()

    def __init__(self, feature: str = "AI 기능", *, parent=None):
        super().__init__(parent)
        self._feature = feature
        self.setWindowTitle("AI 기능 설정 — Ollama")
        self.setFixedWidth(570)
        self.setStyleSheet(_DIALOG_SS)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.CustomizeWindowHint
        )
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(0)
        root.setContentsMargins(0, 0, 0, 0)

        root.addWidget(
            _header_widget(
                "🤖",
                f"{self._feature}을(를) 사용하려면\nOllama가 필요합니다",
                "무료 AI 서버 · 완전 로컬 동작 · 개인정보 외부 전송 없음",
            )
        )

        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(20, 16, 20, 8)
        body_lay.setSpacing(10)

        body_lay.addWidget(
            _info_card(
                "🔍",
                "Ollama란?",
                [
                    "• 인공지능(AI) 모델을 내 컴퓨터에서 직접 실행하는 무료 프로그램입니다",
                    "• 인터넷 연결 없이 동작하며, 모든 데이터가 내 PC 안에서만 처리됩니다",
                    "• 개인정보가 외부 서버로 전송되지 않아 보안에 안전합니다",
                ],
            )
        )

        body_lay.addWidget(
            _info_card(
                "✅",
                "Ollama로 할 수 있는 일",
                [
                    "• Vision OCR: 이미지·스캔 문서에서 AI로 텍스트를 정확하게 추출",
                    "• 로컬 번역: 인터넷 없이 문서를 다국어로 번역",
                    "• 향후 추가될 AI 기능들을 모두 로컬에서 사용",
                ],
                title_color=_GREEN,
            )
        )

        body_lay.addWidget(
            _info_card(
                "ℹ️",
                "설치 정보",
                [
                    "• 제작사: Ollama Inc.  |  라이선스: 무료 (MIT 오픈소스)",
                    "• Ollama 앱 크기: 약 50 MB",
                    "• AI 모델은 별도로 다운로드합니다  (기능 선택 시 2~8 GB)",
                    "• 권장 사양: RAM 8 GB 이상, 여유 디스크 10 GB 이상",
                ],
            )
        )

        root.addWidget(body)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {_SURFACE};")
        root.addWidget(sep)

        skip_btn = QPushButton("다시 보지 않기")
        skip_btn.setStyleSheet(_BTN_LINK)
        skip_btn.clicked.connect(self._on_never)

        remind_btn = QPushButton("계속 알림")
        remind_btn.setStyleSheet(_BTN_SECONDARY)
        remind_btn.clicked.connect(self.reject)

        later_btn = QPushButton("나중에")
        later_btn.setStyleSheet(_BTN_SECONDARY)
        later_btn.clicked.connect(self.reject)

        self._install_btn = QPushButton("  ⬇  지금 설치  ")
        self._install_btn.setStyleSheet(_BTN_PRIMARY)
        self._install_btn.setDefault(True)
        self._install_btn.clicked.connect(self._on_install)

        root.addWidget(_button_row(skip_btn, remind_btn, later_btn, self._install_btn))

    def _on_never(self):
        QSettings().setValue("setup/ollama_never_prompt", True)
        self.reject()

    def _on_install(self):
        self._install_btn.setEnabled(False)
        prog = _ProgressDialog("Ollama 설치 중", parent=self)
        prog.setModal(True)

        if _winget_ok():
            prog.set_indeterminate()
            prog.set_status("winget으로 Ollama 설치 중…")
            prog.append_log("💡 Windows 패키지 관리자(winget)를 사용합니다.\n")

            t = _WingetThread(_OLLAMA_WINGET_ID, parent=prog)
            t.status.connect(prog.set_status)
            t.log.connect(prog.append_log)
            t.ok.connect(lambda: prog.set_done(True, "Ollama 설치 완료!"))
            t.err.connect(lambda e: prog.set_done(False, f"설치 실패: {e}"))
            prog.on_cancel(lambda: (t.terminate(), prog.reject()))
            prog.track(t)
            t.start()
        else:
            tmpdir = tempfile.mkdtemp(prefix="oasis_pdf_ollama_")
            dest = os.path.join(tmpdir, "OllamaSetup.exe")
            prog.set_status("Ollama 다운로드 중…")
            prog.append_log(f"▶ 다운로드: {_OLLAMA_EXE_URL}\n")

            dl = _DownloadThread(_OLLAMA_EXE_URL, dest, parent=prog)
            dl.status.connect(prog.set_status)
            dl.log.connect(prog.append_log)
            dl.progress.connect(prog.set_progress)

            def _on_dl_done(path: str):
                inst = _RunInstallThread([path, "/S"], parent=prog)
                inst.status.connect(prog.set_status)
                inst.log.connect(prog.append_log)
                inst.ok.connect(lambda: prog.set_done(True, "Ollama 설치 완료!"))
                inst.err.connect(lambda e: prog.set_done(False, f"설치 실패: {e}"))
                prog.track(inst)
                inst.start()

            dl.done.connect(_on_dl_done)
            dl.err.connect(lambda e: prog.set_done(False, f"다운로드 실패: {e}"))
            prog.on_cancel(lambda: (dl.cancel(), prog.reject()))
            prog.track(dl)
            dl.start()

        prog.exec()

        if _ollama_ok():
            self.installed.emit()
            QMessageBox.information(
                self,
                "Ollama 설치 완료",
                "Ollama가 설치되었습니다.\n"
                "AI 기능을 처음 사용할 때 필요한 모델을 자동으로 안내합니다.",
            )
            self.accept()
        else:
            self._install_btn.setEnabled(True)


# ──────────────────────────────────────────────────────────────────────────────
# 번역 모델 다운로드 다이얼로그
# ──────────────────────────────────────────────────────────────────────────────


class TranslationModelDialog(QDialog):
    """
    HuggingFace 번역 모델 다운로드 안내 다이얼로그.
    번역 탭 최초 사용 시 표시.
    """

    downloaded = Signal()

    def __init__(self, hf_home: str, *, parent=None):
        super().__init__(parent)
        self._hf_home = hf_home
        self.setWindowTitle("번역 모델 다운로드")
        self.setFixedWidth(570)
        self.setStyleSheet(_DIALOG_SS)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.CustomizeWindowHint
        )
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(0)
        root.setContentsMargins(0, 0, 0, 0)

        root.addWidget(
            _header_widget(
                "🌐",
                "번역 기능을 사용하려면\n번역 모델 다운로드가 필요합니다",
                "완전 로컬 동작 · 인터넷 없이 번역 · 개인정보 보호",
            )
        )

        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(20, 16, 20, 8)
        body_lay.setSpacing(10)

        body_lay.addWidget(
            _info_card(
                "📦",
                "다운로드할 모델",
                [
                    "• NLLB-200 (facebook/nllb-200-distilled-600M) — 약 1.2 GB",
                    "  200개 언어 지원, 한↔영, 한↔일, 한↔중 등 모두 지원",
                    "• Helsinki 한영 모델 (opus-mt-ko-en) — 약 300 MB",
                    "  빠른 한국어→영어 전용 번역",
                ],
            )
        )

        body_lay.addWidget(
            _info_card(
                "ℹ️",
                "다운로드 정보",
                [
                    "• 전체 크기: 약 1.5 GB",
                    "• 다운로드 위치: 앱 폴더 / hf_models/",
                    "• 한 번 다운로드하면 오프라인에서도 사용 가능합니다",
                    "• 공개 모델만 익명으로 다운로드하며 로그인 토큰은 사용하지 않습니다",
                    "• Meta AI / Helsinki-NLP 제공 — 무료 오픈소스 (CC-BY-NC)",
                ],
            )
        )

        root.addWidget(body)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {_SURFACE};")
        root.addWidget(sep)

        skip_btn = QPushButton("다시 보지 않기")
        skip_btn.setStyleSheet(_BTN_LINK)
        skip_btn.clicked.connect(self._on_never)

        remind_btn = QPushButton("계속 알림")
        remind_btn.setStyleSheet(_BTN_SECONDARY)
        remind_btn.clicked.connect(self.reject)

        later_btn = QPushButton("나중에")
        later_btn.setStyleSheet(_BTN_SECONDARY)
        later_btn.clicked.connect(self.reject)

        self._dl_btn = QPushButton("  ⬇  다운로드 시작  ")
        self._dl_btn.setStyleSheet(_BTN_PRIMARY)
        self._dl_btn.setDefault(True)
        self._dl_btn.clicked.connect(self._on_download)

        root.addWidget(_button_row(skip_btn, remind_btn, later_btn, self._dl_btn))

    def _on_never(self):
        QSettings().setValue("setup/translation_models_never_prompt", True)
        self.reject()

    def _on_download(self):
        self._dl_btn.setEnabled(False)
        prog = _ProgressDialog("번역 모델 다운로드", parent=self)
        prog.set_indeterminate()
        prog.set_status("번역 모델 다운로드 중…")
        prog.append_log("💡 HuggingFace Hub에서 번역 모델을 다운로드합니다.")
        prog.append_log(f"   저장 위치: {self._hf_home}\n")

        class _HfThread(QThread):
            log = Signal(str)
            ok = Signal()
            err = Signal(str)

            def __init__(self, hf_home: str, *, parent=None):
                super().__init__(parent)
                self._hf = hf_home

            def run(self):
                try:
                    os.environ["HF_HOME"] = self._hf
                    os.environ["HUGGINGFACE_HUB_CACHE"] = os.path.join(self._hf, "hub")
                    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
                    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
                    from huggingface_hub import snapshot_download

                    models = [
                        "facebook/nllb-200-distilled-600M",
                        "Helsinki-NLP/opus-mt-ko-en",
                    ]
                    for m in models:
                        self.log.emit(f"▶ 다운로드: {m}")
                        snapshot_download(m, token=False)
                        self.log.emit(f"✔ 완료: {m}")
                    self.ok.emit()
                except Exception as e:
                    self.err.emit(str(e))

        t = _HfThread(self._hf_home, parent=prog)
        t.log.connect(prog.append_log)
        t.ok.connect(lambda: prog.set_done(True, "번역 모델 다운로드 완료!"))
        t.err.connect(lambda e: prog.set_done(False, f"다운로드 실패: {e}"))
        prog.on_cancel(lambda: (t.terminate(), prog.reject()))
        prog.track(t)
        t.start()

        prog.exec()

        # 간단히 모델 폴더 존재 여부로 확인
        hub_dir = os.path.join(self._hf_home, "hub")
        if os.path.isdir(hub_dir) and os.listdir(hub_dir):
            self.downloaded.emit()
            self.accept()
        else:
            self._dl_btn.setEnabled(True)


# ──────────────────────────────────────────────────────────────────────────────
# DependencyManager 싱글턴
# ──────────────────────────────────────────────────────────────────────────────


class DependencyManager(QObject):
    """
    앱 전체에서 의존성 상태를 관리하는 싱글턴.

    사용 예:
        # main_window.py __init__ 끝 부분
        QTimer.singleShot(2000, lambda: DependencyManager.instance().check_first_run(self))

        # 기능 사용 직전
        if not DependencyManager.instance().ensure_libreoffice(self):
            return
    """

    _inst: "DependencyManager | None" = None

    @classmethod
    def instance(cls) -> "DependencyManager":
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self, parent=None):
        super().__init__(parent)
        self._s = QSettings()

    # ── LibreOffice ──────────────────────────────────────────────────────

    def check_first_run(self, parent: QWidget):
        """
        앱 첫 실행 시 LibreOffice 설치 권장 다이얼로그를 표시한다.
        이미 설치되어 있거나, 사용자가 한 번 응답했으면 표시하지 않는다.
        """
        if self._s.value("setup/libreoffice_prompted", False, bool):
            return
        self._s.setValue("setup/libreoffice_prompted", True)

        if _find_soffice():
            return  # 이미 설치됨
        if self._s.value("setup/libreoffice_skip", False, bool):
            return  # "사용 안 함" 선택됨

        dlg = LibreOfficeSetupDialog(parent=parent)
        dlg.exec()

    def ensure_libreoffice(self, parent: QWidget) -> bool:
        """
        LibreOffice 설치 여부 확인. 없으면 설치 다이얼로그를 표시한다.
        반환: LibreOffice 사용 가능 여부 (True/False)
        """
        if _find_soffice():
            return True
        if self._s.value("setup/libreoffice_skip", False, bool):
            return False

        dlg = LibreOfficeSetupDialog(parent=parent)
        dlg.exec()
        return _find_soffice() is not None

    def reset_libreoffice_prompt(self):
        """설정 초기화 — 다음 실행 시 다시 물음."""
        self._s.remove("setup/libreoffice_prompted")
        self._s.remove("setup/libreoffice_skip")

    # ── Ollama ───────────────────────────────────────────────────────────

    def ensure_ollama(self, parent: QWidget, feature: str = "AI 기능") -> bool:
        """
        Ollama 설치 여부 확인. 없으면 설치 다이얼로그를 표시한다.
        반환: Ollama 사용 가능 여부
        """
        if _ollama_ok():
            return True
        if self._s.value("setup/ollama_never_prompt", False, bool):
            return False

        dlg = OllamaSetupDialog(feature=feature, parent=parent)
        dlg.exec()
        return _ollama_ok()

    # ── 번역 모델 ────────────────────────────────────────────────────────

    def ensure_translation_models(self, parent: QWidget, hf_home: str) -> bool:
        """
        번역 모델 존재 여부 확인. 없으면 다운로드 다이얼로그를 표시한다.
        반환: 모델 사용 가능 여부
        """
        hub = os.path.join(hf_home, "hub")
        if os.path.isdir(hub) and any(
            d.startswith("models--") for d in os.listdir(hub)
        ):
            return True  # 이미 다운로드됨
        if self._s.value("setup/translation_models_never_prompt", False, bool):
            return False

        dlg = TranslationModelDialog(hf_home=hf_home, parent=parent)
        dlg.exec()
        return os.path.isdir(hub) and bool(os.listdir(hub))
