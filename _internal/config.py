"""
앱 버전 및 브랜딩 설정.

BUILD_VARIANT 값은 build.py / build_law.py 가 빌드 전에 자동으로 설정합니다.
직접 수정하지 마세요.
"""

APP_VERSION = "2.0"
BUILD_VARIANT = "free"  # 'free' | 'law'  ← build 스크립트가 관리

# ─── 무료 배포 버전 ───────────────────────────────
if BUILD_VARIANT == "free":
    APP_ORG = "OASIS PDF"
    APP_SUBTITLE = "Document Workspace"
    APP_EXE_NAME = "OASIS PDF"
    APP_DIST_DIR = r"D:\OASIS PDF"

# ─── 법률사무소 납품 버전 ────────────────────────
else:
    APP_ORG = "OASIS PDF"
    APP_SUBTITLE = "Legal Edition"
    APP_EXE_NAME = "OASIS PDF Legal"
    APP_DIST_DIR = r"D:\OASIS PDF"


def window_title(filename: str = "", extra: str = "") -> str:
    """타이틀바 문자열 생성."""
    base = f"OASIS PDF V.{APP_VERSION}"
    if APP_SUBTITLE:
        base += f"  {APP_SUBTITLE}"
    parts = []
    if filename:
        parts.append(filename)
    if extra:
        parts.append(extra)
    parts.append(base)
    return "  ".join(parts)
