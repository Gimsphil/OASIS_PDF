from __future__ import annotations

from application.action_ids import ActionId


SUPPORTED_APP_LANGUAGES = ("ko", "zh", "en", "id")
LANGUAGE_NAMES_EN = {
    "ko": "Korean",
    "zh": "Chinese",
    "en": "English",
    "id": "Indonesian",
}

_CURRENT_LANGUAGE = "ko"

_STRINGS: dict[str, dict[str, str]] = {
    "ko": {
        "toolbar.view": "보기 도구",
        "toolbar.work": "작업 도구",
        "button.ocr": "OCR",
        "button.snapshot_panel": "스냅샷 패널",
        "button.capture": "화면 캡처",
        "button.region_capture": "영역 캡처",
        "button.note_list": "메모목록",
        "button.dictionary": "사전",
        "button.translate": "번역",
        "button.analyze": "AI 분석",
        "button.book_view": "책 보기",
        "button.apply": "변경사항 PDF에 적용",
        "button.discard": "적용 취소",
        "group.document": "문서",
        "group.review": "검토",
        "group.ai": "AI",
        "group.view": "보기",
        "group.nav": "이동",
        "tip.ocr": "OCR 패널 열기/닫기 (Ctrl+Shift+O)",
        "tip.note_list": "오른쪽 메모 목록 패널 열기",
        "tip.book_view": "책 보기 모드 켜기/끄기 (Ctrl+Shift+B)",
        "tip.apply": "보류 중인 변경사항을 실제 PDF에 적용 (Ctrl+Shift+A)",
        "tip.discard": "보류 중인 변경사항을 버립니다",
        "tip.prev_page": "이전 페이지",
        "tip.next_page": "다음 페이지",
        "tip.go_page": "입력한 페이지로 이동",
        "label.view": "보기: ",
        "menu.file": "파일(&F)",
        "menu.edit": "편집(&E)",
        "menu.page": "페이지(&P)",
        "menu.compose": "구성(&C)",
        "menu.view": "보기(&V)",
        "menu.language": "Language",
        "menu.calc": "계산기(&K)",
        "menu.print": "인쇄(&R)",
        "menu.export": "내보내기/변환",
        "menu.pdf_util": "PDF 유틸리티",
        "menu.law_calc": "법률 계산기",
        "menu.tab_bar": "탭 바 표시",
        "dock.clipboard": "스냅샷 / 클립보드",
        "dock.notes": "메모 목록",
        "status.ready": "파일을 열거나 새로 만드세요.",
        "tab.untitled": "새 문서",
        "view.single": "한 페이지",
        "view.double": "양면 보기",
        "view.book": "책 보기",
        "view.scroll": "세로 스크롤",
        "view.segment": "확대 읽기(2분할)",
        "lang.direction": "번역 방향:",
        "lang.default_pair": "영어 → 한국어",
        "action.find": "찾기",
        "action.new_tab": "새 탭 열기",
        "action.close_tab": "현재 탭 닫기",
        "menu.export.ocr_docx": "OCR 결과를 Word(.docx)로 저장",
        "menu.export.md": "Markdown(.md)로 내보내기",
        "menu.export.md_tables": "Markdown(.md)로 내보내기 (테이블 포함)",
        "menu.export.image_pdf": "이미지에서 PDF 만들기",
        "menu.export.image": "PNG/JPEG로 내보내기",
        "menu.export.flattened": "플래튼하고 이미지 PDF로 내보내기",
        "menu.util.compress": "큰 PDF 용량 줄이기",
        "menu.util.image_merge": "여러 이미지/PDF 한 번에 합치기",
        "menu.util.split_by_size": "큰 문서를 PDF로 분할",
        "menu.view.text_translate": "텍스트 번역",
        "menu.view.ollama": "Ollama 분석",
        "menu.view.pdf_translate": "PDF 번역 (pdf2zh)",
    },
    "en": {
        "toolbar.view": "View Tools",
        "toolbar.work": "Workspace Tools",
        "button.ocr": "OCR",
        "button.snapshot_panel": "Snapshots",
        "button.capture": "Capture",
        "button.region_capture": "Region",
        "button.note_list": "Notes",
        "button.dictionary": "Dictionary",
        "button.translate": "Translate",
        "button.analyze": "AI Analyze",
        "button.book_view": "Book View",
        "button.apply": "Apply to PDF",
        "button.discard": "Discard",
        "group.document": "Document",
        "group.review": "Review",
        "group.ai": "AI",
        "group.view": "View",
        "group.nav": "Navigate",
        "tip.ocr": "Open or close the OCR panel (Ctrl+Shift+O)",
        "tip.note_list": "Open the notes panel on the right",
        "tip.book_view": "Toggle book view mode (Ctrl+Shift+B)",
        "tip.apply": "Apply pending changes to the PDF (Ctrl+Shift+A)",
        "tip.discard": "Discard pending changes",
        "tip.prev_page": "Previous page",
        "tip.next_page": "Next page",
        "tip.go_page": "Go to the entered page",
        "label.view": "View: ",
        "menu.file": "File",
        "menu.edit": "Edit",
        "menu.page": "Pages",
        "menu.compose": "Document",
        "menu.view": "View",
        "menu.language": "Language",
        "menu.calc": "Calculator",
        "menu.print": "Print",
        "menu.export": "Export / Convert",
        "menu.pdf_util": "PDF Utilities",
        "menu.law_calc": "Legal Calculator",
        "menu.tab_bar": "Show Tab Bar",
        "dock.clipboard": "Snapshots / Clipboard",
        "dock.notes": "Notes",
        "status.ready": "Open a file or create a new document.",
        "tab.untitled": "Untitled",
        "view.single": "Single Page",
        "view.double": "Two-Page View",
        "view.book": "Book View",
        "view.scroll": "Vertical Scroll",
        "view.segment": "Split Reading",
        "lang.direction": "Translation Direction:",
        "lang.default_pair": "English -> Korean",
        "action.find": "Find",
        "action.new_tab": "New Tab",
        "action.close_tab": "Close Current Tab",
        "menu.export.ocr_docx": "Export OCR Result to Word (.docx)",
        "menu.export.md": "Export as Markdown (.md)",
        "menu.export.md_tables": "Export as Markdown (.md) with Tables",
        "menu.export.image_pdf": "Create PDF from Images",
        "menu.export.image": "Export as PNG/JPEG",
        "menu.export.flattened": "Flatten and Export as Image PDF",
        "menu.util.compress": "Compress Large PDF",
        "menu.util.image_merge": "Merge Images/PDF Files",
        "menu.util.split_by_size": "Split PDF by File Size",
        "menu.view.text_translate": "Text Translate",
        "menu.view.ollama": "Ollama Analysis",
        "menu.view.pdf_translate": "PDF Translate (pdf2zh)",
    },
    "zh": {
        "toolbar.view": "查看工具",
        "toolbar.work": "工作工具",
        "button.ocr": "OCR",
        "button.snapshot_panel": "快照面板",
        "button.capture": "屏幕截图",
        "button.region_capture": "区域截图",
        "button.note_list": "批注列表",
        "button.dictionary": "词典",
        "button.translate": "翻译",
        "button.analyze": "AI 分析",
        "button.book_view": "书籍视图",
        "button.apply": "应用到 PDF",
        "button.discard": "取消更改",
        "group.document": "文档",
        "group.review": "审阅",
        "group.ai": "AI",
        "group.view": "视图",
        "group.nav": "导航",
        "tip.ocr": "打开或关闭 OCR 面板 (Ctrl+Shift+O)",
        "tip.note_list": "打开右侧批注列表面板",
        "tip.book_view": "切换书籍视图模式 (Ctrl+Shift+B)",
        "tip.apply": "将待处理更改应用到 PDF (Ctrl+Shift+A)",
        "tip.discard": "放弃待处理更改",
        "tip.prev_page": "上一页",
        "tip.next_page": "下一页",
        "tip.go_page": "跳转到输入的页面",
        "label.view": "视图: ",
        "menu.file": "文件",
        "menu.edit": "编辑",
        "menu.page": "页面",
        "menu.compose": "文档",
        "menu.view": "视图",
        "menu.language": "Language",
        "menu.calc": "计算器",
        "menu.print": "打印",
        "menu.export": "导出 / 转换",
        "menu.pdf_util": "PDF 工具",
        "menu.law_calc": "法律计算器",
        "menu.tab_bar": "显示标签栏",
        "dock.clipboard": "快照 / 剪贴板",
        "dock.notes": "批注列表",
        "status.ready": "请打开文件或新建文档。",
        "tab.untitled": "未命名",
        "view.single": "单页",
        "view.double": "双页视图",
        "view.book": "书籍视图",
        "view.scroll": "垂直滚动",
        "view.segment": "分栏阅读",
        "lang.direction": "翻译方向:",
        "lang.default_pair": "英语 -> 韩语",
        "action.find": "查找",
        "action.new_tab": "新建标签页",
        "action.close_tab": "关闭当前标签页",
        "menu.export.ocr_docx": "将 OCR 结果导出为 Word (.docx)",
        "menu.export.md": "导出为 Markdown (.md)",
        "menu.export.md_tables": "导出为 Markdown (.md，含表格)",
        "menu.export.image_pdf": "从图像创建 PDF",
        "menu.export.image": "导出为 PNG/JPEG",
        "menu.export.flattened": "压平后导出为图像 PDF",
        "menu.util.compress": "压缩大型 PDF",
        "menu.util.image_merge": "合并图像/PDF 文件",
        "menu.util.split_by_size": "按文件大小拆分 PDF",
        "menu.view.text_translate": "文本翻译",
        "menu.view.ollama": "Ollama 分析",
        "menu.view.pdf_translate": "PDF 翻译 (pdf2zh)",
    },
    "id": {
        "toolbar.view": "Alat Tampilan",
        "toolbar.work": "Alat Kerja",
        "button.ocr": "OCR",
        "button.snapshot_panel": "Panel Snapshot",
        "button.capture": "Ambil Layar",
        "button.region_capture": "Area",
        "button.note_list": "Catatan",
        "button.dictionary": "Kamus",
        "button.translate": "Terjemahkan",
        "button.analyze": "Analisis AI",
        "button.book_view": "Mode Buku",
        "button.apply": "Terapkan ke PDF",
        "button.discard": "Batalkan",
        "group.document": "Dokumen",
        "group.review": "Tinjau",
        "group.ai": "AI",
        "group.view": "Tampilan",
        "group.nav": "Navigasi",
        "tip.ocr": "Buka atau tutup panel OCR (Ctrl+Shift+O)",
        "tip.note_list": "Buka panel daftar catatan di kanan",
        "tip.book_view": "Aktifkan atau nonaktifkan mode buku (Ctrl+Shift+B)",
        "tip.apply": "Terapkan perubahan tertunda ke PDF (Ctrl+Shift+A)",
        "tip.discard": "Buang perubahan tertunda",
        "tip.prev_page": "Halaman sebelumnya",
        "tip.next_page": "Halaman berikutnya",
        "tip.go_page": "Pindah ke halaman yang dimasukkan",
        "label.view": "Tampilan: ",
        "menu.file": "File",
        "menu.edit": "Edit",
        "menu.page": "Halaman",
        "menu.compose": "Dokumen",
        "menu.view": "Tampilan",
        "menu.language": "Language",
        "menu.calc": "Kalkulator",
        "menu.print": "Cetak",
        "menu.export": "Ekspor / Konversi",
        "menu.pdf_util": "Utilitas PDF",
        "menu.law_calc": "Kalkulator Hukum",
        "menu.tab_bar": "Tampilkan Tab",
        "dock.clipboard": "Snapshot / Clipboard",
        "dock.notes": "Daftar Catatan",
        "status.ready": "Buka file atau buat dokumen baru.",
        "tab.untitled": "Tanpa Judul",
        "view.single": "Satu Halaman",
        "view.double": "Dua Halaman",
        "view.book": "Mode Buku",
        "view.scroll": "Gulir Vertikal",
        "view.segment": "Mode Baca Terbagi",
        "lang.direction": "Arah Terjemahan:",
        "lang.default_pair": "Inggris -> Korea",
        "action.find": "Cari",
        "action.new_tab": "Tab Baru",
        "action.close_tab": "Tutup Tab Saat Ini",
        "menu.export.ocr_docx": "Ekspor Hasil OCR ke Word (.docx)",
        "menu.export.md": "Ekspor sebagai Markdown (.md)",
        "menu.export.md_tables": "Ekspor sebagai Markdown (.md) dengan Tabel",
        "menu.export.image_pdf": "Buat PDF dari Gambar",
        "menu.export.image": "Ekspor sebagai PNG/JPEG",
        "menu.export.flattened": "Flatten lalu Ekspor sebagai PDF Gambar",
        "menu.util.compress": "Kompres PDF Besar",
        "menu.util.image_merge": "Gabungkan Gambar/PDF",
        "menu.util.split_by_size": "Bagi PDF berdasarkan Ukuran",
        "menu.view.text_translate": "Terjemahan Teks",
        "menu.view.ollama": "Analisis Ollama",
        "menu.view.pdf_translate": "Terjemahkan PDF (pdf2zh)",
    },
}

_ACTION_TEXTS: dict[str, dict[str, str]] = {
    ActionId.APPLY_PENDING: {
        "ko": "변경사항 적용",
        "en": "Apply Changes",
        "zh": "应用更改",
        "id": "Terapkan Perubahan",
    },
    ActionId.DISCARD_PENDING: {
        "ko": "적용 취소",
        "en": "Discard",
        "zh": "取消更改",
        "id": "Batalkan",
    },
    ActionId.NEW: {
        "ko": "새 문서(&N)",
        "en": "New Document",
        "zh": "新建文档",
        "id": "Dokumen Baru",
    },
    ActionId.OPEN: {
        "ko": "열기(&O)...",
        "en": "Open...",
        "zh": "打开...",
        "id": "Buka...",
    },
    ActionId.OPEN_IN_NEW_TAB: {
        "ko": "새 탭에서 열기",
        "en": "Open in New Tab",
        "zh": "在新标签页中打开",
        "id": "Buka di Tab Baru",
    },
    ActionId.SAVE: {"ko": "저장(&S)", "en": "Save", "zh": "保存", "id": "Simpan"},
    ActionId.SAVE_AS: {
        "ko": "다른 이름으로 저장",
        "en": "Save As",
        "zh": "另存为",
        "id": "Simpan Sebagai",
    },
    ActionId.EXIT: {"ko": "종료", "en": "Exit", "zh": "退出", "id": "Keluar"},
    ActionId.UNDO: {"ko": "실행 취소", "en": "Undo", "zh": "撤销", "id": "Urungkan"},
    ActionId.FIND: {"ko": "찾기", "en": "Find", "zh": "查找", "id": "Cari"},
    ActionId.TEXT_EDITOR: {
        "ko": "텍스트 편집 열기",
        "en": "Open Text Editor",
        "zh": "打开文本编辑器",
        "id": "Buka Editor Teks",
    },
    ActionId.TEXT_REPLACE: {
        "ko": "텍스트 찾기/바꾸기",
        "en": "Find / Replace Text",
        "zh": "查找/替换文本",
        "id": "Cari / Ganti Teks",
    },
    ActionId.DICTIONARY: {
        "ko": "사전 창 열기",
        "en": "Open Dictionary",
        "zh": "打开词典",
        "id": "Buka Kamus",
    },
    ActionId.PREFERENCES: {
        "ko": "환경설정",
        "en": "Preferences",
        "zh": "首选项",
        "id": "Preferensi",
    },
    ActionId.INSERT_BLANK_PAGE: {
        "ko": "빈 페이지 추가",
        "en": "Insert Blank Page",
        "zh": "插入空白页",
        "id": "Sisipkan Halaman Kosong",
    },
    ActionId.INSERT_IMAGE_PAGE: {
        "ko": "이미지로 페이지 추가",
        "en": "Insert Image Page",
        "zh": "插入图像页面",
        "id": "Sisipkan Halaman Gambar",
    },
    ActionId.DELETE_PAGE: {
        "ko": "현재 페이지 삭제",
        "en": "Delete Current Page",
        "zh": "删除当前页面",
        "id": "Hapus Halaman Saat Ini",
    },
    ActionId.CROP_PAGE: {
        "ko": "현재 페이지 자르기",
        "en": "Crop Current Page",
        "zh": "裁剪当前页面",
        "id": "Potong Halaman Saat Ini",
    },
    ActionId.ROTATE_CW: {
        "ko": "시계 방향 회전",
        "en": "Rotate Clockwise",
        "zh": "顺时针旋转",
        "id": "Putar Searah Jarum Jam",
    },
    ActionId.ROTATE_CCW: {
        "ko": "반시계 방향 회전",
        "en": "Rotate Counterclockwise",
        "zh": "逆时针旋转",
        "id": "Putar Berlawanan Jarum Jam",
    },
    ActionId.SPLIT_PDF: {
        "ko": "PDF 분할",
        "en": "Split PDF",
        "zh": "拆分 PDF",
        "id": "Pisah PDF",
    },
    ActionId.MERGE_PDF: {
        "ko": "PDF 병합",
        "en": "Merge PDF",
        "zh": "合并 PDF",
        "id": "Gabung PDF",
    },
    ActionId.WATERMARK: {
        "ko": "워터마크 추가",
        "en": "Add Watermark",
        "zh": "添加水印",
        "id": "Tambahkan Watermark",
    },
    ActionId.HEADER_FOOTER: {
        "ko": "머리말/꼬리말",
        "en": "Header / Footer",
        "zh": "页眉/页脚",
        "id": "Header / Footer",
    },
    ActionId.VIEW_OCR: {
        "ko": "OCR 패널 열기",
        "en": "Open OCR Panel",
        "zh": "打开 OCR 面板",
        "id": "Buka Panel OCR",
    },
    ActionId.VIEW_TEXT_TRANSLATE: {
        "ko": "텍스트 번역",
        "en": "Text Translate",
        "zh": "文本翻译",
        "id": "Terjemahan Teks",
    },
    ActionId.VIEW_OLLAMA: {
        "ko": "Ollama 분석",
        "en": "Ollama Analyze",
        "zh": "Ollama 分析",
        "id": "Analisis Ollama",
    },
    ActionId.VIEW_PDF_TRANSLATE: {
        "ko": "PDF 번역",
        "en": "PDF Translate",
        "zh": "PDF 翻译",
        "id": "Terjemahkan PDF",
    },
    ActionId.VIEW_SNAPSHOT: {
        "ko": "스냅샷 창 보기",
        "en": "Open Snapshots",
        "zh": "打开快照面板",
        "id": "Buka Snapshot",
    },
    ActionId.SNAPSHOT_CAPTURE: {
        "ko": "화면 스냅샷 저장",
        "en": "Capture Screen",
        "zh": "保存屏幕快照",
        "id": "Ambil Snapshot Layar",
    },
    ActionId.SNAPSHOT_REGION: {
        "ko": "영역 스냅샷 저장",
        "en": "Capture Region",
        "zh": "保存区域快照",
        "id": "Ambil Snapshot Area",
    },
    ActionId.VIEW_NOTES: {
        "ko": "메모 목록 열기",
        "en": "Open Notes",
        "zh": "打开批注列表",
        "id": "Buka Catatan",
    },
    ActionId.VIEW_BOOK: {
        "ko": "책 보기",
        "en": "Book View",
        "zh": "书籍视图",
        "id": "Mode Buku",
    },
    ActionId.VIEW_PREV_PAGE: {
        "ko": "이전 페이지",
        "en": "Previous Page",
        "zh": "上一页",
        "id": "Halaman Sebelumnya",
    },
    ActionId.VIEW_NEXT_PAGE: {
        "ko": "다음 페이지",
        "en": "Next Page",
        "zh": "下一页",
        "id": "Halaman Berikutnya",
    },
    ActionId.VIEW_GO_TO_PAGE: {
        "ko": "입력한 페이지로 이동",
        "en": "Go to Page",
        "zh": "跳转到页面",
        "id": "Pindah ke Halaman",
    },
    ActionId.VIEW_NEW_TAB: {
        "ko": "새 탭 열기",
        "en": "New Tab",
        "zh": "新建标签页",
        "id": "Tab Baru",
    },
    ActionId.VIEW_CLOSE_TAB: {
        "ko": "현재 탭 닫기",
        "en": "Close Current Tab",
        "zh": "关闭当前标签页",
        "id": "Tutup Tab Saat Ini",
    },
    ActionId.VIEW_FIT_PAGE: {
        "ko": "페이지에 맞춤",
        "en": "Fit Page",
        "zh": "适合页面",
        "id": "Sesuaikan Halaman",
    },
    ActionId.VIEW_FIT_WIDTH: {
        "ko": "너비에 맞춤",
        "en": "Fit Width",
        "zh": "适合宽度",
        "id": "Sesuaikan Lebar",
    },
    ActionId.VIEW_ACTUAL_SIZE: {
        "ko": "실제 크기 (100%)",
        "en": "Actual Size (100%)",
        "zh": "实际大小 (100%)",
        "id": "Ukuran Asli (100%)",
    },
    ActionId.CALC_OPEN: {
        "ko": "일반 계산기 열기",
        "en": "Open Calculator",
        "zh": "打开计算器",
        "id": "Buka Kalkulator",
    },
    ActionId.CALC_NORMAL: {
        "ko": "일반 계산기",
        "en": "Standard Calculator",
        "zh": "标准计算器",
        "id": "Kalkulator Standar",
    },
    ActionId.CALC_ENGINEERING: {
        "ko": "공학 계산기",
        "en": "Engineering Calculator",
        "zh": "工程计算器",
        "id": "Kalkulator Teknik",
    },
    ActionId.CALC_UNIT: {
        "ko": "단위 계산기",
        "en": "Unit Calculator",
        "zh": "单位换算",
        "id": "Kalkulator Satuan",
    },
    ActionId.CALC_DATE: {
        "ko": "날짜 계산기",
        "en": "Date Calculator",
        "zh": "日期计算器",
        "id": "Kalkulator Tanggal",
    },
    ActionId.CALC_DELAY: {
        "ko": "지연이자",
        "en": "Delay Interest",
        "zh": "迟延利息",
        "id": "Bunga Keterlambatan",
    },
    ActionId.CALC_STAMP: {
        "ko": "인지세 계산",
        "en": "Stamp Tax",
        "zh": "印花税计算",
        "id": "Pajak Materai",
    },
    ActionId.CALC_RATIO: {
        "ko": "비율 계산/환산",
        "en": "Ratio / Conversion",
        "zh": "比例/换算",
        "id": "Rasio / Konversi",
    },
    ActionId.CALC_AGE: {
        "ko": "연령 계산",
        "en": "Age Calculator",
        "zh": "年龄计算",
        "id": "Kalkulator Usia",
    },
    ActionId.CALC_RETIRE: {
        "ko": "퇴직금 계산",
        "en": "Retirement Pay",
        "zh": "退休金计算",
        "id": "Pesangon",
    },
    ActionId.CALC_LAWSUIT: {
        "ko": "소송비용 계산",
        "en": "Litigation Cost",
        "zh": "诉讼费用计算",
        "id": "Biaya Gugatan",
    },
    ActionId.CALC_INTEREST: {
        "ko": "이자 계산",
        "en": "Interest Calculator",
        "zh": "利息计算",
        "id": "Kalkulator Bunga",
    },
    ActionId.CALC_SALARY: {
        "ko": "월급 계산",
        "en": "Salary Calculator",
        "zh": "工资计算",
        "id": "Kalkulator Gaji",
    },
    ActionId.CALC_INHERIT: {
        "ko": "상속세 계산",
        "en": "Inheritance Tax",
        "zh": "遗产税计算",
        "id": "Pajak Waris",
    },
    ActionId.PRINT: {
        "ko": "인쇄...",
        "en": "Print...",
        "zh": "打印...",
        "id": "Cetak...",
    },
}

_LANG_NAME_LOCALIZED = {
    "ko": {"ko": "한국어", "en": "영어", "zh": "중국어", "id": "인도네시아어"},
    "en": {"ko": "Korean", "en": "English", "zh": "Chinese", "id": "Indonesian"},
    "zh": {"ko": "韩语", "en": "英语", "zh": "中文", "id": "印度尼西亚语"},
    "id": {"ko": "Korea", "en": "Inggris", "zh": "Tionghoa", "id": "Indonesia"},
}

TRANSLATION_PAIRS: dict[str, tuple[str, str]] = {
    "en_to_ko": ("en", "ko"),
    "ko_to_en": ("ko", "en"),
    "ko_to_zh": ("ko", "zh"),
    "zh_to_ko": ("zh", "ko"),
    "ko_to_id": ("ko", "id"),
    "id_to_ko": ("id", "ko"),
    "en_to_zh": ("en", "zh"),
    "zh_to_en": ("zh", "en"),
    "en_to_id": ("en", "id"),
    "id_to_en": ("id", "en"),
    "zh_to_id": ("zh", "id"),
    "id_to_zh": ("id", "zh"),
}


def set_current_language(lang: str) -> str:
    global _CURRENT_LANGUAGE
    _CURRENT_LANGUAGE = lang if lang in SUPPORTED_APP_LANGUAGES else "ko"
    return _CURRENT_LANGUAGE


def current_language() -> str:
    return _CURRENT_LANGUAGE


def tr(key: str, lang: str | None = None, fallback: str = "") -> str:
    language = lang or _CURRENT_LANGUAGE
    if language not in _STRINGS:
        language = "ko"
    return (
        _STRINGS.get(language, {}).get(key)
        or _STRINGS["en"].get(key)
        or fallback
        or key
    )


def action_text(action_id: str, fallback: str = "", lang: str | None = None) -> str:
    language = lang or _CURRENT_LANGUAGE
    texts = _ACTION_TEXTS.get(action_id, {})
    return texts.get(language) or texts.get("en") or fallback


def view_mode_items(lang: str | None = None) -> list[tuple[str, str]]:
    language = lang or _CURRENT_LANGUAGE
    return [
        ("single", tr("view.single", language)),
        ("double", tr("view.double", language)),
        ("book", tr("view.book", language)),
        ("scroll", tr("view.scroll", language)),
        ("segment", tr("view.segment", language)),
    ]


def view_mode_label(mode_id: str, lang: str | None = None) -> str:
    return dict(view_mode_items(lang)).get(mode_id, mode_id)


def view_mode_id(value: str) -> str:
    for language in SUPPORTED_APP_LANGUAGES:
        for mode_id, label in view_mode_items(language):
            if value == mode_id or value == label:
                return mode_id
    return "scroll"


def translation_pair_items(lang: str | None = None) -> list[tuple[str, str]]:
    language = lang or _CURRENT_LANGUAGE
    names = _LANG_NAME_LOCALIZED.get(language, _LANG_NAME_LOCALIZED["en"])
    items = []
    for pair_id, (src, tgt) in TRANSLATION_PAIRS.items():
        items.append((pair_id, f"{names.get(src, src)} -> {names.get(tgt, tgt)}"))
    return items


def translation_pair_codes(value: str | None) -> tuple[str, str]:
    if not value:
        return TRANSLATION_PAIRS["en_to_ko"]
    if value in TRANSLATION_PAIRS:
        return TRANSLATION_PAIRS[value]
    for pair_id, label in (
        translation_pair_items("ko")
        + translation_pair_items("en")
        + translation_pair_items("zh")
        + translation_pair_items("id")
    ):
        if value == label:
            return TRANSLATION_PAIRS[pair_id]
    legacy = {
        "영어 → 한국어": "en_to_ko",
        "한국어 → 영어": "ko_to_en",
        "한국어 → 중국어": "ko_to_zh",
        "중국어 → 한국어": "zh_to_ko",
        "영어 → 중국어(간체)": "en_to_zh",
        "영어 -> 한국어": "en_to_ko",
        "English -> Korean": "en_to_ko",
    }
    pair_id = legacy.get(value, "en_to_ko")
    return TRANSLATION_PAIRS[pair_id]


def normalize_translation_pair_id(value: str | None) -> str:
    if value in TRANSLATION_PAIRS:
        return value
    codes = translation_pair_codes(value)
    for pair_id, pair_codes in TRANSLATION_PAIRS.items():
        if pair_codes == codes:
            return pair_id
    return "en_to_ko"


def translation_pair_label(pair_id: str, lang: str | None = None) -> str:
    normalized = normalize_translation_pair_id(pair_id)
    return dict(translation_pair_items(lang)).get(normalized, normalized)


def is_untitled_label(text: str) -> bool:
    return text in {tr("tab.untitled", lang) for lang in SUPPORTED_APP_LANGUAGES}
