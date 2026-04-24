from __future__ import annotations

from application.action_ids import ActionId
from ui.i18n import action_text


ACTION_CATALOG: dict[str, dict[str, str]] = {
    ActionId.APPLY_PENDING: {
        "text": "변경사항 적용",
        "shortcut": "Ctrl+Shift+A",
        "group": "document",
    },
    ActionId.DISCARD_PENDING: {"text": "적용 취소", "group": "document"},
    ActionId.NEW: {"text": "새 문서", "shortcut": "Ctrl+N", "group": "file"},
    ActionId.OPEN: {"text": "열기...", "shortcut": "Ctrl+O", "group": "file"},
    ActionId.OPEN_IN_NEW_TAB: {"text": "새 탭에서 열기", "group": "file"},
    ActionId.SAVE: {"text": "저장", "shortcut": "Ctrl+S", "group": "file"},
    ActionId.SAVE_AS: {
        "text": "다른 이름으로 저장",
        "shortcut": "Ctrl+Shift+S",
        "group": "file",
    },
    ActionId.EXIT: {"text": "종료", "shortcut": "Ctrl+Q", "group": "file"},
    ActionId.UNDO: {"text": "실행 취소", "shortcut": "Ctrl+Z", "group": "edit"},
    ActionId.FIND: {"text": "찾기", "shortcut": "Ctrl+F", "group": "edit"},
    ActionId.TEXT_EDITOR: {
        "text": "텍스트 편집 열기",
        "shortcut": "Ctrl+T",
        "group": "edit",
    },
    ActionId.TEXT_REPLACE: {
        "text": "텍스트 찾기/바꾸기",
        "shortcut": "Ctrl+H",
        "group": "edit",
    },
    ActionId.DICTIONARY: {
        "text": "사전 창 열기",
        "shortcut": "Ctrl+D",
        "group": "tools",
    },
    ActionId.PREFERENCES: {"text": "환경설정", "group": "app"},
    ActionId.VIEW_OCR: {
        "text": "OCR 패널 열기",
        "shortcut": "Ctrl+Shift+O",
        "group": "ai",
    },
    ActionId.VIEW_TEXT_TRANSLATE: {
        "text": "텍스트 번역",
        "shortcut": "Ctrl+Shift+T",
        "group": "ai",
    },
    ActionId.VIEW_OLLAMA: {
        "text": "Ollama 분석",
        "shortcut": "Ctrl+Shift+A",
        "group": "ai",
    },
    ActionId.VIEW_PDF_TRANSLATE: {
        "text": "PDF 번역",
        "shortcut": "Ctrl+Shift+L",
        "group": "ai",
    },
    ActionId.VIEW_SNAPSHOT: {
        "text": "스냅샷 창 보기",
        "shortcut": "Ctrl+Shift+C",
        "group": "view",
    },
    ActionId.SNAPSHOT_CAPTURE: {"text": "화면 스냅샷 저장", "group": "view"},
    ActionId.SNAPSHOT_REGION: {"text": "영역 스냅샷 저장", "group": "view"},
    ActionId.VIEW_NOTES: {
        "text": "메모 목록 열기",
        "shortcut": "Ctrl+Shift+M",
        "group": "view",
    },
    ActionId.VIEW_BOOK: {
        "text": "책 보기",
        "shortcut": "Ctrl+Shift+B",
        "group": "view",
    },
    ActionId.VIEW_PREV_PAGE: {"text": "이전 페이지", "group": "view"},
    ActionId.VIEW_NEXT_PAGE: {"text": "다음 페이지", "group": "view"},
    ActionId.VIEW_GO_TO_PAGE: {"text": "입력한 페이지로 이동", "group": "view"},
    ActionId.VIEW_NEW_TAB: {
        "text": "새 탭 열기",
        "shortcut": "Ctrl+Alt+T",
        "group": "view",
    },
    ActionId.VIEW_CLOSE_TAB: {
        "text": "현재 탭 닫기",
        "shortcut": "Ctrl+W",
        "group": "view",
    },
    ActionId.VIEW_FIT_PAGE: {
        "text": "페이지에 맞춤",
        "shortcut": "Ctrl+0",
        "group": "view",
    },
    ActionId.VIEW_FIT_WIDTH: {
        "text": "너비에 맞춤",
        "shortcut": "Ctrl+Shift+W",
        "group": "view",
    },
    ActionId.VIEW_ACTUAL_SIZE: {
        "text": "실제 크기 (100%)",
        "shortcut": "Ctrl+1",
        "group": "view",
    },
    ActionId.CALC_OPEN: {
        "text": "일반 계산기 열기",
        "shortcut": "Ctrl+Shift+K",
        "group": "tools",
    },
    ActionId.PRINT: {"text": "인쇄...", "shortcut": "Ctrl+P", "group": "file"},
}


def action_meta(action_id: str) -> dict[str, str]:
    meta = dict(ACTION_CATALOG.get(action_id, {}))
    if meta:
        meta["text"] = action_text(action_id, meta.get("text", ""))
    return meta
