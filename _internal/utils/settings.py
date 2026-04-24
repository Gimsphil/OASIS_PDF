# utils/settings.py — 앱 설정 (JSON 저장)
from __future__ import annotations
import json
from pathlib import Path
from dataclasses import dataclass, asdict

_SETTINGS_PATH = Path.home() / ".oasis_pdf_settings.json"


@dataclass
class AppSettings:
    ui_language: str = "ko"
    zoom: float = 1.0
    view_mode: str = "single"  # single | double | scroll
    recent_files: list[str] = None
    window_w: int = 1280
    window_h: int = 900
    thumb_width: int = 180
    ocr_engine: str = "fast"
    ocr_gpu: bool = True
    ocr_lang: str = "ko+en"
    save_dual_copy: bool = False  # 저장 시 원본 백업본 자동 생성
    tool_defaults: dict = None  # {tool_name: {color, opacity, width}}
    dict_path: str = ""  # 롤오버 사전 파일 경로
    dict_paths: list[str] = None  # multiple offline dictionary paths
    dict_active_path: str = ""  # active offline dictionary path
    dict_enabled: bool = False  # 롤오버 사전 활성화
    dict_online_mode: bool = False  # 온라인 사전으로 대체 (네이버/파파고/구글)
    dict_english_only: bool = False  # limit rollover lookup candidates to English
    dict_popup_font_size: int = 12  # 팝업 글자 크기
    dict_favorites: list[dict] = None  # 즐겨찾기
    dict_win_font: str = "Malgun Gothic"  # 사전 창 폰트
    dict_win_font_size: int = 13  # 사전 창 폰트 크기
    book_bg_color: str = "#e7dcc5"  # ? ?? ???
    book_texture_strength: int = 18  # ? ?? ?? ??(0-40)
    book_preset: str = "classic"  # ? ?? ???
    blur_mode: str = "gaussian"
    blur_strength: int = 12
    blur_first_warning_seen: bool = False
    blur_export_warning_enabled: bool = True
    tabs_enabled: bool = True  # 탭 바 표시 여부
    translate_model: str = "NLLB-200 — 고품질 번역"  # 번역 모델 선택
    translate_lang: str = "en_to_ko"  # 번역 방향 콤보 기본값
    # ── pdf2zh 번역 패널 ─────────────────────────────────────────────
    pdf2zh_service: str = "Google (무료)"  # 번역 서비스
    pdf2zh_lang: str = "en_to_ko"  # 번역 방향
    pdf2zh_ollama_host: str = "http://127.0.0.1:11434"  # Ollama 서버 주소
    pdf2zh_ollama_model: str = "gemma4:e4b"  # Ollama 모델명
    pdf2zh_output_mono: bool = True  # 번역본 생성
    pdf2zh_output_dual: bool = True  # 이중본 생성
    cuda_upgrade_declined: bool = False  # CUDA 업그레이드 안내 거절 여부

    def __post_init__(self):
        if self.recent_files is None:
            self.recent_files = []
        if self.tool_defaults is None:
            self.tool_defaults = {}
        if self.dict_favorites is None:
            self.dict_favorites = []
        if self.dict_paths is None:
            self.dict_paths = [self.dict_path] if self.dict_path else []
        else:
            seen = set()
            cleaned = []
            for item in self.dict_paths:
                p = str(item or "").strip()
                if p and p not in seen:
                    cleaned.append(p)
                    seen.add(p)
            self.dict_paths = cleaned
        if not self.dict_path and self.dict_paths:
            self.dict_path = self.dict_paths[0]
        if self.dict_active_path and self.dict_active_path not in self.dict_paths:
            self.dict_active_path = ""
        if not self.dict_active_path and self.dict_paths:
            self.dict_active_path = self.dict_paths[0]

    def add_recent(self, path: str):
        if path in self.recent_files:
            self.recent_files.remove(path)
        self.recent_files.insert(0, path)
        self.recent_files = self.recent_files[:10]

    def save(self):
        _SETTINGS_PATH.write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8"
        )

    @classmethod
    def load(cls) -> "AppSettings":
        if _SETTINGS_PATH.exists():
            try:
                data = json.loads(_SETTINGS_PATH.read_text(encoding="utf-8"))
                return cls(
                    **{k: v for k, v in data.items() if k in cls.__dataclass_fields__}
                )
            except Exception:
                pass
        return cls()
