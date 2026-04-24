from __future__ import annotations

# ASCII-only source with Unicode escapes to avoid Windows shell encoding corruption.

from ui.i18n import tr, view_mode_label


class UI:
    VIEW_TOOLBAR = tr("toolbar.view")
    DOC_TOOLBAR = tr("toolbar.work")

    BTN_OCR = tr("button.ocr")
    BTN_SNAPSHOT = tr("button.snapshot_panel")
    BTN_CAPTURE = tr("button.capture")
    BTN_REGION_CAPTURE = tr("button.region_capture")
    BTN_NOTE_LIST = tr("button.note_list")
    BTN_DICT = tr("button.dictionary")
    BTN_TRANSLATE = tr("button.translate")
    BTN_ANALYZE = tr("button.analyze")
    BTN_BOOK_VIEW = tr("button.book_view")
    BTN_APPLY = tr("button.apply")
    BTN_DISCARD = tr("button.discard")

    GROUP_DOCUMENT = tr("group.document")
    GROUP_REVIEW = tr("group.review")
    GROUP_AI = tr("group.ai")
    GROUP_VIEW = tr("group.view")
    GROUP_NAV = tr("group.nav")

    TIP_OCR = tr("tip.ocr")
    TIP_SNAPSHOT = "현재 화면을 스냅샷으로 저장 (Ctrl+Shift+C)"
    TIP_NOTE_LIST = tr("tip.note_list")
    TIP_BOOK_VIEW = tr("tip.book_view")
    TIP_APPLY = tr("tip.apply")
    TIP_DISCARD = tr("tip.discard")

    LABEL_VIEW = tr("label.view")
    VIEW_SINGLE = view_mode_label("single")
    VIEW_DOUBLE = view_mode_label("double")
    VIEW_BOOK = view_mode_label("book")
    VIEW_SCROLL = view_mode_label("scroll")
    VIEW_SEGMENT = view_mode_label("segment")
    SNAPSHOT_ACTION = "스냅샷"
    TIP_PREV_PAGE = tr("tip.prev_page")
    TIP_NEXT_PAGE = tr("tip.next_page")
    TIP_GO_PAGE = tr("tip.go_page")

    MENU_FILE = tr("menu.file")
    MENU_EDIT = tr("menu.edit")
    MENU_PAGE = tr("menu.page")
    MENU_COMPOSE = tr("menu.compose")
    MENU_VIEW = tr("menu.view")
    MENU_LANGUAGE = tr("menu.language")
    MENU_CALC = tr("menu.calc")
    MENU_PRINT = tr("menu.print")
    MENU_EXPORT = tr("menu.export")
    MENU_PDF_UTIL = tr("menu.pdf_util")
    MENU_LAW_CALC = tr("menu.law_calc")
    MENU_TAB_BAR = tr("menu.tab_bar")

    EXPORT_OCR_DOCX = tr("menu.export.ocr_docx")
    EXPORT_MD = tr("menu.export.md")
    EXPORT_MD_TABLES = tr("menu.export.md_tables")
    EXPORT_IMAGE_PDF = tr("menu.export.image_pdf")
    EXPORT_IMAGE = tr("menu.export.image")
    EXPORT_FLATTENED = tr("menu.export.flattened")
    UTIL_COMPRESS = tr("menu.util.compress")
    UTIL_IMAGE_MERGE = tr("menu.util.image_merge")
    UTIL_SPLIT_BY_SIZE = tr("menu.util.split_by_size")
    MENU_TEXT_TRANSLATE = tr("menu.view.text_translate")
    MENU_OLLAMA = tr("menu.view.ollama")
    MENU_PDF_TRANSLATE = tr("menu.view.pdf_translate")

    ACT_NEW = "새 문서(&N)"
    ACT_OPEN = "열기(&O)..."
    ACT_SAVE = "저장(&S)"
    ACT_SAVE_AS = "다른 이름으로 저장"
    ACT_PRINT = "인쇄..."
    ACT_EXIT = "종료"
    ACT_UNDO = "실행 취소"
    ACT_FIND = tr("action.find", fallback="찾기")
    ACT_TEXT_EDITOR = "텍스트 편집 열기"
    ACT_TEXT_REPLACE = "텍스트 찾기/바꾸기"
    ACT_DICT = "사전 창 열기"
    ACT_PREFS = "환경설정"
    ACT_INSERT_BLANK = "빈 페이지 추가"
    ACT_INSERT_IMAGE_PAGE = "이미지로 페이지 추가"
    ACT_DELETE_PAGE = "현재 페이지 삭제"
    ACT_CROP_PAGE = "현재 페이지 자르기"
    ACT_ROTATE_CW = "시계 방향 회전"
    ACT_ROTATE_CCW = "반시계 방향 회전"
    ACT_SPLIT_PDF = "PDF 분할"
    ACT_MERGE_PDF = "PDF 병합"
    ACT_WATERMARK = "워터마크 추가"
    ACT_HEADER_FOOTER = "머리말/꼬리말"
    ACT_OCR_PANEL = "OCR 패널 열기"
    ACT_SNAPSHOT_PANEL = "스냅샷 창 보기"
    ACT_NOTE_PANEL = "메모 목록 열기"
    ACT_BOOK_VIEW = "책 보기"
    ACT_FIT_PAGE = "페이지에 맞춤"
    ACT_FIT_WIDTH = "너비에 맞춤"
    ACT_ACTUAL_SIZE = "실제 크기 (100%)"
    ACT_NEW_TAB = tr("action.new_tab", fallback="새 탭 열기")
    ACT_CLOSE_TAB = tr("action.close_tab", fallback="현재 탭 닫기")
    ACT_CALC_NORMAL = "일반 계산기"
    ACT_CALC_ENGINEERING = "공학 계산기"
    ACT_CALC_UNIT = "단위 계산기"
    ACT_CALC_DATE = "날짜 계산기"
    ACT_CALC_DELAY = "지연이자"
    ACT_CALC_STAMP = "인지세 계산"
    ACT_CALC_RATIO = "비율 계산/환산"
    ACT_CALC_AGE = "연령 계산"
    ACT_CALC_RETIRE = "퇴직금 계산"
    ACT_CALC_LAWSUIT = "소송비용 계산"
    ACT_CALC_INTEREST = "이자 계산"
    ACT_CALC_SALARY = "월급 계산"
    ACT_CALC_INHERIT = "상속세 계산"
    ACT_CALC_OPEN = "일반 계산기 열기 (Ctrl+Shift+K)"

    CTX_DICT = '사전 검색: "{word}"'
    CTX_NOTE = "메모 추가"
    CTX_TEXT = "텍스트 추가"
    CTX_DELETE = "주석 삭제"
