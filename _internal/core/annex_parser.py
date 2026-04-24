"""
통합 문서 파서 — 포맷 자동 감지 후 적절한 파서 호출.
지원 포맷: HWPX, HWP5, PDF, DOCX

반환 형식: (markdown_text, file_type, ast_blocks_or_None)
  - markdown_text : Markdown 문자열 (뷰어 표시용)
  - file_type     : 'hwpx' | 'hwp5' | 'pdf' | 'docx' | 'unknown'
  - ast_blocks    : List[Block] (구조 보존 DOCX용) 또는 None

포맷 구분 전략:
  - HWP5  : OLE2 magic bytes (D0 CF 11 E0)
  - PDF   : PDF magic bytes (25 50 44 46)
  - DOCX  : ZIP magic bytes + word/document.xml 존재
  - HWPX  : ZIP magic bytes + word/document.xml 없음
"""
from __future__ import annotations
from pathlib import Path
from typing import Optional

# 포맷 식별 magic bytes
_MAGIC_ZIP  = b'\x50\x4B\x03\x04'  # DOCX / HWPX (둘 다 ZIP)
_MAGIC_OLE2 = b'\xD0\xCF\x11\xE0'  # HWP5 (OLE2/CFB)
_MAGIC_PDF  = b'\x25\x50\x44\x46'  # PDF (%PDF)


def parse_document(data: bytes, hint_ext: str = '') -> tuple[str, str, Optional[list]]:
    """
    바이트 데이터의 포맷을 자동 감지하고 변환.
    hint_ext: 확장자 힌트 (e.g. '.docx') — ZIP 포맷 구분에 사용.
    반환: (markdown_text, file_type, ast_blocks_or_None)
    """
    if not data:
        return '> ⚠ 빈 파일입니다.', 'unknown', None

    header = data[:4]

    if header == _MAGIC_OLE2:
        from .hwp5_parser import parse_hwp5, parse_hwp5_ast
        markdown   = parse_hwp5(data)
        ast_blocks = parse_hwp5_ast(data) if not markdown.startswith('> ⚠') else None
        return markdown, 'hwp5', ast_blocks or None

    if header == _MAGIC_PDF:
        from .hwp_pdf_extractor import extract_pdf_with_tables
        markdown   = extract_pdf_with_tables(data)
        ast_blocks = _pdf_bytes_to_ast(data)
        return markdown, 'pdf', ast_blocks or None

    if header == _MAGIC_ZIP:
        # 확장자 힌트 우선, 없으면 ZIP 내용으로 판별
        ext = hint_ext.lower()
        if ext == '.docx' or _is_docx_zip(data):
            from .docx_reader import parse_docx
            ast_blocks, markdown = parse_docx(data)
            return markdown, 'docx', ast_blocks or None
        else:
            from .hwpx_parser import parse_hwpx, parse_hwpx_ast
            markdown   = parse_hwpx(data)
            ast_blocks = parse_hwpx_ast(data)
            return markdown, 'hwpx', ast_blocks or None

    ext_hint = _guess_from_content(data)
    return f'> ⚠ 지원하지 않는 파일 형식입니다.{ext_hint}', 'unknown', None


def parse_document_from_path(path: str) -> tuple[str, str, Optional[list]]:
    """
    파일 경로에서 읽어 parse_document 호출.
    반환: (markdown_text, file_type, ast_blocks_or_None)
    """
    try:
        with open(path, 'rb') as f:
            data = f.read()
        ext = Path(path).suffix.lower()
        return parse_document(data, hint_ext=ext)
    except OSError as e:
        return f'> ⚠ 파일 읽기 오류: {e}', 'unknown', None


def _is_docx_zip(data: bytes) -> bool:
    """ZIP 데이터 안에 word/document.xml 이 있으면 DOCX로 판정."""
    import zipfile
    from io import BytesIO
    try:
        with zipfile.ZipFile(BytesIO(data)) as zf:
            names = zf.namelist()
            return any('word/document' in n for n in names)
    except Exception:
        return False


def _pdf_bytes_to_ast(data: bytes) -> Optional[list]:
    """PDF 바이트 → AST."""
    try:
        import fitz
        from .exporter import _compute_heading_thresholds, _pdf_page_to_ast
        from .doc_ast import filter_empty_blocks

        doc = fitz.open(stream=data, filetype='pdf')
        pages = list(doc)
        thresholds = _compute_heading_thresholds(pages)
        all_blocks = []
        for page in pages:
            all_blocks.extend(_pdf_page_to_ast(page, thresholds))
        doc.close()
        return filter_empty_blocks(all_blocks)
    except Exception:
        return None


def _guess_from_content(data: bytes) -> str:
    """파일 내용에서 힌트를 찾아 안내 메시지 반환."""
    try:
        sample = data[:512].decode('utf-8', errors='replace')
        if 'hwpml' in sample.lower() or '<hwp' in sample.lower():
            return '\n(HWP XML 형식으로 보이나 압축이 없는 구조입니다.)'
    except Exception:
        pass
    return ''
