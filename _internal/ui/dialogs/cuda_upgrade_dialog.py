# ui/dialogs/cuda_upgrade_dialog.py — CUDA 업그레이드 안내 다이얼로그
from __future__ import annotations
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QProgressBar, QFrame,
)


class _InstallThread(QThread):
    progress = Signal(str)
    finished = Signal(bool, str)   # (성공, 오류메시지)

    def run(self):
        from utils.cuda_upgrade import install_cuda_torch
        ok, err = install_cuda_torch(
            progress_callback=lambda msg: self.progress.emit(msg))
        self.finished.emit(ok, err)


class CudaUpgradeDialog(QDialog):
    """CUDA torch 업그레이드 안내 + 설치 진행 다이얼로그."""

    def __init__(self, gpu_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle('GPU 가속 번역 업그레이드')
        self.setMinimumWidth(480)
        self.setWindowFlags(
            self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.setContentsMargins(20, 20, 20, 20)

        # ── 헤더 ─────────────────────────────────────────────────────
        title = QLabel('🚀  GPU 가속 번역을 사용할 수 있습니다!')
        title.setStyleSheet('font-size: 14px; font-weight: 700; color: #1e2532;')
        lay.addWidget(title)

        # ── 안내 내용 ─────────────────────────────────────────────────
        box = QFrame()
        box.setStyleSheet(
            'QFrame { background: #f0f4ff; border: 1.5px solid #c5d0f8;'
            ' border-radius: 8px; }'
            'QLabel { background: transparent; color: #2e3555; }'
        )
        box_lay = QVBoxLayout(box)
        box_lay.setContentsMargins(14, 12, 14, 12)
        box_lay.setSpacing(6)

        gpu_lbl = QLabel(f'감지된 GPU:  <b>{gpu_name}</b>')
        gpu_lbl.setStyleSheet('font-size: 13px; background: transparent; color: #1e2532;')
        box_lay.addWidget(gpu_lbl)

        desc = QLabel(
            '현재 번역 엔진은 CPU 전용으로 설치돼 있습니다.\n'
            'CUDA 버전으로 업그레이드하면 번역 속도가 크게 빨라집니다.\n\n'
            '• CPU 번역:  문장당 약 10~30초\n'
            '• GPU 번역:  문장당 약 1~3초 (GPU 성능에 따라 다름)\n\n'
            '업그레이드는 약 2~3 GB 를 다운로드하며 수 분이 소요됩니다.\n'
            '한 번만 설치하면 이후에는 자동으로 GPU 가속이 적용됩니다.'
        )
        desc.setWordWrap(True)
        desc.setStyleSheet('font-size: 12px; background: transparent; color: #2e3555;')
        box_lay.addWidget(desc)
        lay.addWidget(box)

        # ── 진행 표시 ─────────────────────────────────────────────────
        self._status_lbl = QLabel('')
        self._status_lbl.setStyleSheet('font-size: 12px; color: #4361ee;')
        self._status_lbl.setVisible(False)
        lay.addWidget(self._status_lbl)

        self._progress = QProgressBar()
        self._progress.setMaximum(0)   # 인디케이터 모드
        self._progress.setMaximumHeight(6)
        self._progress.setVisible(False)
        lay.addWidget(self._progress)

        # ── 버튼 ─────────────────────────────────────────────────────
        btn_row = QHBoxLayout()
        self._install_btn = QPushButton('⬇  지금 업그레이드')
        self._install_btn.setStyleSheet(
            'QPushButton { background: #4361ee; color: #fff; border: none;'
            ' border-radius: 6px; padding: 7px 20px; font-weight: 700; font-size: 13px; }'
            'QPushButton:hover { background: #5573f0; }'
            'QPushButton:disabled { background: #c5d0f8; color: #8090cc; }'
        )
        self._install_btn.clicked.connect(self._start_install)

        self._later_btn = QPushButton('나중에')
        self._later_btn.setStyleSheet(
            'QPushButton { background: #fff; color: #4a5278;'
            ' border: 1.5px solid #c5d0f8; border-radius: 6px;'
            ' padding: 7px 16px; font-size: 13px; }'
            'QPushButton:hover { background: #eef2ff; }'
        )
        self._later_btn.clicked.connect(self.reject)

        self._never_btn = QPushButton('다시 보지 않기')
        self._never_btn.setStyleSheet(
            'QPushButton { background: transparent; color: #b0b8cc;'
            ' border: none; font-size: 11px; }'
            'QPushButton:hover { color: #d63060; }'
        )
        self._never_btn.clicked.connect(self._never)

        btn_row.addWidget(self._install_btn)
        btn_row.addWidget(self._later_btn)
        btn_row.addStretch()
        btn_row.addWidget(self._never_btn)
        lay.addLayout(btn_row)

        self._thread = None
        self._declined_forever = False

    def _start_install(self):
        self._install_btn.setEnabled(False)
        self._later_btn.setEnabled(False)
        self._never_btn.setEnabled(False)
        self._status_lbl.setText('설치 준비 중…')
        self._status_lbl.setVisible(True)
        self._progress.setVisible(True)

        self._thread = _InstallThread(self)
        self._thread.progress.connect(self._on_progress)
        self._thread.finished.connect(self._on_done)
        self._thread.start()

    def _on_progress(self, msg: str):
        self._status_lbl.setText(msg)

    def _on_done(self, ok: bool, err: str):
        self._progress.setVisible(False)
        if ok:
            self._status_lbl.setStyleSheet('font-size: 12px; color: #1a7a48; font-weight: 700;')
            self._status_lbl.setText(
                '✅ 설치 완료!  다음 번역부터 GPU 가속이 자동 적용됩니다.')
            self._later_btn.setText('닫기')
            self._later_btn.setEnabled(True)
        else:
            self._status_lbl.setStyleSheet('font-size: 12px; color: #d63060;')
            self._status_lbl.setText(f'❌ 설치 실패: {err[:120]}')
            self._install_btn.setText('다시 시도')
            self._install_btn.setEnabled(True)
            self._later_btn.setEnabled(True)
            self._never_btn.setEnabled(True)

    def _never(self):
        self._declined_forever = True
        self.reject()

    def declined_forever(self) -> bool:
        return self._declined_forever
