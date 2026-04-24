# utils/file_type.py — Magika 기반 파일 타입 감지 헬퍼
"""
Magika(Google)를 이용해 파일 내용을 분석하고 확장자와의 불일치를 감지한다.
Magika가 설치되지 않은 환경에서는 조용히 None을 반환해 기존 흐름을 유지한다.
"""
from __future__ import annotations
from pathlib import Path

# PDF / 이미지 그룹 매핑
_PDF_LABELS   = {'pdf'}
_IMAGE_LABELS = {'png', 'jpeg', 'jpg', 'gif', 'bmp', 'tiff', 'webp', 'ico'}
_TEXT_LABELS  = {'txt', 'md', 'rst', 'csv', 'tsv', 'html', 'xml', 'json'}

# 위험 파일 타입 — 어떤 확장자로 위장하든 즉시 차단
_DANGEROUS_LABELS = {
    'pebin',       # Windows PE 실행파일 (.exe, .dll, .scr …)
    'elf',         # Linux/Android 실행파일
    'macho',       # macOS 실행파일
    'msi',         # Windows 설치 패키지
    'bat', 'cmd',  # 배치/커맨드 스크립트
    'ps1',         # PowerShell 스크립트
    'vba', 'vbs',  # VBScript
    'js',          # JavaScript (독립 실행형)
    'shell',       # 셸 스크립트
}

# 확장자 → 기대 그룹
_EXT_GROUP: dict[str, str] = {}
for _e in ('.pdf',):
    _EXT_GROUP[_e] = 'pdf'
for _e in ('.png', '.jpg', '.jpeg', '.bmp', '.tiff', '.tif', '.webp', '.gif'):
    _EXT_GROUP[_e] = 'image'

_magika_instance = None   # 싱글톤 — 모델은 한 번만 로딩


def _get_magika():
    """Magika 싱글톤을 반환한다. 미설치면 None."""
    global _magika_instance
    if _magika_instance is None:
        try:
            from magika import Magika
            _magika_instance = Magika()
        except Exception:
            _magika_instance = False   # 미설치 표시
    return _magika_instance if _magika_instance else None


def prewarm() -> None:
    """앱 시작 시 백그라운드에서 호출해 모델을 메모리에 올려둔다."""
    _get_magika()


def detect(path: str | Path) -> str | None:
    """
    파일 내용을 분석해 Magika label을 반환한다.
    예: 'pdf', 'jpeg', 'png', 'zip', 'python' …
    Magika 미설치 또는 오류 시 None.
    """
    m = _get_magika()
    if m is None:
        return None
    try:
        result = m.identify_path(Path(path))
        return result.output.label
    except Exception:
        return None


class FileCheckResult:
    """check_mismatch 반환값 — 심각도와 메시지를 함께 전달."""
    __slots__ = ('severity', 'message', 'label')

    SAFE    = 'safe'      # 문제 없음
    WARN    = 'warn'      # 경고 (계속 열기 가능)
    ASK     = 'ask'       # 질문 (PDF로 열겠습니까?)
    BLOCK   = 'block'     # 차단 (열기 금지)

    def __init__(self, severity: str, message: str, label: str = ''):
        self.severity = severity
        self.message  = message
        self.label    = label


def check_mismatch(path: str | Path) -> FileCheckResult:
    """
    파일 내용을 분석해 FileCheckResult를 반환한다.

    severity:
      SAFE  — 정상, 아무 조치 불필요
      WARN  — 불일치 경고 표시 후 열기 계속
      ASK   — 사용자에게 PDF로 열지 물어봄
      BLOCK — 위험 파일, 열기 차단
    """
    p     = Path(path)
    ext   = p.suffix.lower()
    label = detect(p)

    if label is None:
        return FileCheckResult(FileCheckResult.SAFE, '', '')

    # ── 위험 파일 즉시 차단 ─────────────────────────────────────
    if label in _DANGEROUS_LABELS:
        label_kor = {
            'pebin': 'Windows 실행파일(EXE/DLL)',
            'elf':   'Linux 실행파일',
            'macho': 'macOS 실행파일',
            'msi':   'Windows 설치 패키지(MSI)',
            'bat':   '배치 스크립트(BAT)',
            'cmd':   '커맨드 스크립트(CMD)',
            'ps1':   'PowerShell 스크립트',
            'vba':   'VBA 매크로',
            'vbs':   'VBScript',
            'js':    'JavaScript',
            'shell': '셸 스크립트',
        }.get(label, f'실행 가능 파일({label.upper()})')
        return FileCheckResult(
            FileCheckResult.BLOCK,
            f'⛔ 위험한 파일입니다!\n\n'
            f'확장자는 {ext} 이지만 실제 내용은\n'
            f'[{label_kor}] 입니다.\n\n'
            f'악성코드나 위장 파일일 수 있습니다.\n'
            f'이 파일은 열 수 없습니다.',
            label,
        )

    # ── 형식 불일치 경고 ─────────────────────────────────────────
    ext_group   = _EXT_GROUP.get(ext)
    label_group = (
        'pdf'   if label in _PDF_LABELS   else
        'image' if label in _IMAGE_LABELS else
        'other'
    )

    if ext_group is None or ext_group == label_group:
        return FileCheckResult(FileCheckResult.SAFE, '', label)

    label_kor = {
        'pdf':  'PDF 문서',
        'jpeg': 'JPEG 이미지', 'jpg':  'JPEG 이미지',
        'png':  'PNG 이미지',  'gif':  'GIF 이미지',
        'bmp':  'BMP 이미지',  'tiff': 'TIFF 이미지',
        'webp': 'WebP 이미지', 'zip':  'ZIP 압축 파일',
        'docx': 'Word 문서',   'xlsx': 'Excel 문서',
    }.get(label, label.upper())

    if label_group == 'pdf' and ext_group == 'image':
        return FileCheckResult(
            FileCheckResult.ASK,
            f'확장자는 {ext}이지만 실제 내용은 {label_kor}입니다.\nPDF로 열겠습니까?',
            label,
        )
    return FileCheckResult(
        FileCheckResult.WARN,
        f'확장자는 {ext}이지만 실제 파일 내용이 {label_kor}입니다.\n'
        f'파일이 손상됐거나 잘못된 확장자일 수 있습니다.',
        label,
    )
