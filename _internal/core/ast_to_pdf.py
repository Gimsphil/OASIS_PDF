"""
AST → PDF 변환 — fitz.Story(PyMuPDF 내장) 기반.
추가 패키지 없이 AST를 HTML로 변환한 뒤 fitz.Story로 PDF를 생성한다.

fitz.Story는 PyMuPDF 1.21+ 에 포함되어 있으며, CSS 스타일 + HTML 입력으로
A4 페이지 PDF를 자동 생성한다.
"""
from __future__ import annotations

import html as html_mod
from io import BytesIO


# A4 용지 기준
_PAGE_SIZE = (595, 842)   # points (72dpi 기준 A4)
_MARGIN    = 50           # 상하좌우 여백


def ast_to_pdf_bytes(blocks: list) -> bytes:
    """
    AST List[Block] → PDF 바이트.
    실패 시 예외 전파 (호출 측에서 처리).
    """
    import fitz

    html_body = _blocks_to_html(blocks)
    full_html  = _wrap_html(html_body)

    # fitz.Story로 PDF 생성
    story  = fitz.Story(html=full_html)
    buf    = BytesIO()
    writer = fitz.DocumentWriter(buf)

    page_rect  = fitz.Rect(0, 0, *_PAGE_SIZE)
    content_rect = fitz.Rect(
        _MARGIN, _MARGIN,
        _PAGE_SIZE[0] - _MARGIN,
        _PAGE_SIZE[1] - _MARGIN,
    )

    more = True
    while more:
        dev = writer.begin_page(page_rect)
        more, _ = story.place(content_rect)
        story.draw(dev)
        writer.end_page()

    writer.close()
    return buf.getvalue()


# ─────────────────────────────────────────────
# AST → HTML 변환
# ─────────────────────────────────────────────

def _blocks_to_html(blocks: list) -> str:
    """AST List[Block] → HTML body 문자열."""
    from .doc_ast import Paragraph, Table
    parts: list[str] = []
    for block in blocks:
        if isinstance(block, Table):
            parts.append(_table_to_html(block))
        elif isinstance(block, Paragraph):
            parts.append(_para_to_html(block))
    return '\n'.join(parts)


def _para_to_html(para) -> str:
    """Paragraph AST → HTML 단락."""
    from .doc_ast import Paragraph

    # 내용이 없는 단락
    inner = _runs_to_html(para.runs)
    if not inner.strip():
        return '<p>&nbsp;</p>'

    # 제목
    if para.heading_level > 0:
        level = min(para.heading_level, 6)
        return f'<h{level}>{inner}</h{level}>'

    # 목록
    if para.list_level >= 0:
        tag = 'li'
        # 목록 들여쓰기: margin-left
        margin = 20 + para.list_level * 20
        prefix = ''
        if para.list_style == 'bullet':
            prefix = '• '
        elif para.list_style == 'decimal':
            prefix = '1. '
        return f'<p style="margin-left:{margin}px">{prefix}{inner}</p>'

    return f'<p>{inner}</p>'


def _runs_to_html(runs: list) -> str:
    """TextRun 목록 → HTML 인라인."""
    parts: list[str] = []
    for run in runs:
        text = html_mod.escape(run.text).replace('\n', '<br/>')
        if not text:
            continue
        # bold + italic
        if run.bold and run.italic:
            text = f'<b><i>{text}</i></b>'
        elif run.bold:
            text = f'<b>{text}</b>'
        elif run.italic:
            text = f'<i>{text}</i>'
        if run.underline:
            text = f'<u>{text}</u>'
        # 폰트 크기
        if run.font_size > 0:
            size = max(7, min(int(run.font_size), 72))
            text = f'<span style="font-size:{size}pt">{text}</span>'
        parts.append(text)
    return ''.join(parts)


def _table_to_html(table) -> str:
    """Table AST → HTML table."""
    rows_html: list[str] = []
    for r_idx, row in enumerate(table.rows):
        cells_html: list[str] = []
        for cell in row.cells:
            paras_html = ''.join(_para_to_html(p) for p in cell.paragraphs)
            tag = 'th' if r_idx == 0 else 'td'
            cs = f' colspan="{cell.col_span}"' if cell.col_span > 1 else ''
            rs = f' rowspan="{cell.row_span}"' if cell.row_span > 1 else ''
            cells_html.append(f'<{tag}{cs}{rs}>{paras_html}</{tag}>')
        rows_html.append('<tr>' + ''.join(cells_html) + '</tr>')
    return '<table>' + ''.join(rows_html) + '</table>'


# ─────────────────────────────────────────────
# HTML 래퍼 (CSS 포함)
# ─────────────────────────────────────────────

def _wrap_html(body: str) -> str:
    return f"""<!DOCTYPE html>
<html>
<head>
<style>
  body {{
    font-family: "Malgun Gothic", "NanumGothic", sans-serif;
    font-size: 11pt;
    line-height: 1.6;
    color: #111;
  }}
  h1 {{ font-size: 20pt; margin: 16pt 0 8pt; }}
  h2 {{ font-size: 16pt; margin: 14pt 0 6pt; }}
  h3 {{ font-size: 13pt; margin: 12pt 0 5pt; }}
  h4, h5, h6 {{ font-size: 11pt; margin: 10pt 0 4pt; }}
  p  {{ margin: 4pt 0; }}
  table {{
    border-collapse: collapse;
    width: 100%;
    margin: 8pt 0;
    font-size: 10pt;
  }}
  th, td {{
    border: 1px solid #888;
    padding: 4pt 6pt;
    text-align: left;
    vertical-align: top;
  }}
  th {{
    background-color: #e8e8e8;
    font-weight: bold;
  }}
</style>
</head>
<body>
{body}
</body>
</html>"""
