"""
HWPX 파서 — ZIP+XML 기반 최신 한글 파일 → Markdown
HWPX는 ZIP 컨테이너 안에 XML 파일로 내용이 저장된 구조.
"""
from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from io import BytesIO

# HWPX 주요 XML 네임스페이스
_NS = {
    'hp':   'http://www.hancom.co.kr/hwpml/2012/Body',
    'hpf':  'urn:oasis:names:tc:opendocument:xmlns:container',
    'pkg':  'http://schemas.openxmlformats.org/package/2006/relationships',
}

# 모든 네임스페이스 URI → 접두사 역매핑 (findall 없이 태그 끝 이름 비교용)
def _local(tag: str) -> str:
    """'{namespace}localname' → 'localname'"""
    return tag.split('}', 1)[-1] if '}' in tag else tag


def parse_hwpx(data: bytes) -> str:
    """
    HWPX 바이트 데이터를 Markdown 문자열로 변환.
    실패 시 오류 메시지 문자열 반환 (예외 없음).
    """
    try:
        with zipfile.ZipFile(BytesIO(data)) as zf:
            section_paths = _find_sections(zf)
            if not section_paths:
                return '> ⚠ HWPX 섹션 파일을 찾을 수 없습니다.'
            lines: list[str] = []
            for path in section_paths:
                xml_data = zf.read(path)
                lines.extend(_parse_section(xml_data))
            return '\n'.join(lines)
    except zipfile.BadZipFile:
        return '> ⚠ HWPX 파일이 손상되었거나 올바른 형식이 아닙니다.'
    except Exception as e:
        return f'> ⚠ HWPX 파싱 오류: {e}'


# ─────────────────────────────────────────────
# 섹션 파일 탐색
# ─────────────────────────────────────────────

def _find_sections(zf: zipfile.ZipFile) -> list[str]:
    """ZIP 안에서 섹션 XML 파일 경로 목록을 반환 (정렬)."""
    names = zf.namelist()

    # 방법 1: content.hpf 매니페스트에서 읽기
    manifest_candidates = [n for n in names if n.lower().endswith('content.hpf')]
    if manifest_candidates:
        try:
            sections = _sections_from_manifest(zf, manifest_candidates[0], names)
            if sections:
                return sections
        except Exception:
            pass

    # 방법 2: Contents/section*.xml 패턴 폴백
    sections = sorted([
        n for n in names
        if re.search(r'[Ss]ection\d*\.xml$', n)
    ])
    return sections


def _sections_from_manifest(zf: zipfile.ZipFile, hpf_path: str, all_names: list[str]) -> list[str]:
    """content.hpf 파싱으로 섹션 경로 추출."""
    xml_data = zf.read(hpf_path)
    root = ET.fromstring(xml_data)
    base_dir = hpf_path.rsplit('/', 1)[0] + '/' if '/' in hpf_path else ''

    sections: list[tuple[int, str]] = []
    for elem in root.iter():
        local = _local(elem.tag)
        if local in ('rootfile', 'item', 'manifest-item'):
            href = elem.get('href') or elem.get('full-path') or ''
            if 'section' in href.lower() and href.endswith('.xml'):
                # 섹션 번호 추출 (없으면 0)
                m = re.search(r'section(\d+)', href, re.IGNORECASE)
                idx = int(m.group(1)) if m else 0
                full = href if href in all_names else base_dir + href
                if full in all_names:
                    sections.append((idx, full))

    return [p for _, p in sorted(sections)]


# ─────────────────────────────────────────────
# 섹션 XML 파싱
# ─────────────────────────────────────────────

def _parse_section(xml_data: bytes) -> list[str]:
    """섹션 XML → Markdown 줄 목록."""
    try:
        root = ET.fromstring(xml_data)
    except ET.ParseError:
        return ['> ⚠ 섹션 XML 파싱 오류']

    lines: list[str] = []
    _walk_body(root, lines)
    return lines


def _walk_body(node: ET.Element, lines: list[str]) -> None:
    """최상위 노드에서 단락/테이블 순서대로 순회."""
    for child in node:
        local = _local(child.tag)
        if local == 'p':
            text = _extract_para_text(child)
            if text.strip():
                lines.append(_apply_heading(child, text))
            else:
                lines.append('')
        elif local == 'tbl':
            lines.extend(_extract_table(child))
            lines.append('')
        else:
            # 중첩 컨테이너 (secBody, body, section 등) 재귀
            _walk_body(child, lines)


# ─────────────────────────────────────────────
# 단락 처리
# ─────────────────────────────────────────────

def _extract_para_text(para: ET.Element) -> str:
    """<hp:p> 요소에서 텍스트 추출."""
    parts: list[str] = []
    for elem in para.iter():
        local = _local(elem.tag)
        if local == 't' and elem.text:
            parts.append(elem.text)
        elif local == 'tab':
            parts.append('\t')
        elif local == 'lineBreak':
            parts.append('\n')
    return ''.join(parts)


def _apply_heading(para: ET.Element, text: str) -> str:
    """단락 스타일에서 제목 레벨 감지 후 Markdown # 적용."""
    # styleId 또는 outlineLevel 속성 확인
    outline = None
    for elem in para.iter():
        local = _local(elem.tag)
        if local == 'paraPr':
            outline = elem.get('outlineLevel') or elem.get('level')
            break
        if local == 'style':
            sid = elem.get('id') or ''
            if 'heading' in sid.lower() or 'head' in sid.lower():
                m = re.search(r'(\d)', sid)
                if m:
                    level = min(int(m.group(1)), 6)
                    return '#' * level + ' ' + text

    if outline is not None:
        try:
            level = min(int(outline) + 1, 6)
            if level <= 4:
                return '#' * level + ' ' + text
        except ValueError:
            pass
    return text


# ─────────────────────────────────────────────
# 테이블 처리
# ─────────────────────────────────────────────

def _extract_table(tbl: ET.Element) -> list[str]:
    """<hp:tbl> → Markdown 테이블 줄 목록."""
    rows: list[list[str]] = []

    for child in tbl:
        local = _local(child.tag)
        if local == 'tr':
            row = _extract_row(child)
            if row:
                rows.append(row)
        elif local == 'tbl':
            # 중첩 테이블: 재귀 처리 후 첫 행에 셀로 편입
            nested = _extract_table(child)
            rows.append([' '.join(nested)])

    if not rows:
        return []

    # 열 수 통일
    max_cols = max(len(r) for r in rows)
    normalized = [r + [''] * (max_cols - len(r)) for r in rows]

    lines: list[str] = []
    for i, row in enumerate(normalized):
        lines.append('| ' + ' | '.join(_md_cell(c) for c in row) + ' |')
        if i == 0:
            lines.append('| ' + ' | '.join('---' for _ in row) + ' |')
    return lines


def _extract_row(tr: ET.Element) -> list[str]:
    """<hp:tr> → 셀 텍스트 목록."""
    cells: list[str] = []
    for child in tr:
        local = _local(child.tag)
        if local == 'tc':
            # colSpan/rowSpan 처리: 빈 셀로 패딩
            span_elem = child.find('.//{*}cellSpan') or child.find('.//{*}colSpan')
            col_span = 1
            if span_elem is not None:
                try:
                    col_span = max(1, int(span_elem.get('colSpan') or span_elem.get('colspan') or 1))
                except (ValueError, TypeError):
                    col_span = 1

            # 셀 안의 텍스트 수집 (중첩 테이블 제외)
            text_parts: list[str] = []
            for elem in child.iter():
                local2 = _local(elem.tag)
                if local2 == 'tbl':
                    break  # 중첩 테이블은 건너뜀
                if local2 == 't' and elem.text:
                    text_parts.append(elem.text)
                elif local2 == 'tab':
                    text_parts.append(' ')

            cell_text = ' '.join(''.join(text_parts).split())  # 공백 정규화
            cells.append(cell_text)
            # colSpan이면 빈 셀 추가
            for _ in range(col_span - 1):
                cells.append('')
    return cells


def _md_cell(text: str) -> str:
    """Markdown 테이블 셀 안에서 특수문자 이스케이프."""
    return text.replace('|', '\\|').replace('\n', ' ')


# ═════════════════════════════════════════════
# AST 기반 파싱 (구조 보존 DOCX용)
# ═════════════════════════════════════════════

def parse_hwpx_ast(data: bytes) -> list:
    """
    HWPX 바이트 데이터를 AST List[Block]으로 변환.
    bold/italic/font_size 정보를 포함.
    실패 시 빈 리스트 반환.
    """
    try:
        with zipfile.ZipFile(BytesIO(data)) as zf:
            section_paths = _find_sections(zf)
            if not section_paths:
                return []
            blocks = []
            for path in section_paths:
                xml_data = zf.read(path)
                blocks.extend(_parse_section_ast(xml_data))
            return blocks
    except Exception:
        return []


def _parse_section_ast(xml_data: bytes) -> list:
    """섹션 XML → AST List[Block]."""
    from .doc_ast import Paragraph, TextRun
    try:
        root = ET.fromstring(xml_data)
    except ET.ParseError:
        return []
    blocks: list = []
    _walk_body_ast(root, blocks)
    return blocks


def _walk_body_ast(node: ET.Element, blocks: list) -> None:
    """최상위 노드에서 단락/테이블 순서대로 AST 생성."""
    from .doc_ast import Paragraph, TextRun
    for child in node:
        local = _local(child.tag)
        if local == 'p':
            runs = _extract_para_runs(child)
            heading = _detect_heading_level(child)
            list_level, list_style = _detect_list(child)
            if runs or heading > 0:
                blocks.append(
                    Paragraph(runs=runs, heading_level=heading,
                               list_level=list_level, list_style=list_style)
                )
            else:
                # 빈 단락 (구분용)
                from .doc_ast import Paragraph as P
                blocks.append(P(runs=[TextRun(text='')]))
        elif local == 'tbl':
            table = _extract_table_ast(child)
            if table:
                blocks.append(table)
        else:
            _walk_body_ast(child, blocks)


def _extract_para_runs(para: ET.Element) -> list:
    """
    <hp:p> → List[TextRun].
    <hp:run> 단위로 순회해 <hp:charPr>에서 bold/italic/fontSize 추출.
    """
    from .doc_ast import TextRun
    runs: list[TextRun] = []

    for child in para:
        local = _local(child.tag)

        if local == 'run':
            # charPr 속성 수집
            bold = False
            italic = False
            underline = False
            font_size = 0.0
            text_parts: list[str] = []

            for sub in child:
                sub_local = _local(sub.tag)
                if sub_local == 'charPr':
                    bold      = _bool_attr(sub, 'bold')
                    italic    = _bool_attr(sub, 'italic')
                    underline = _bool_attr(sub, 'underline')
                    # fontSize: 단위 1/100pt
                    fs_raw = sub.get('fontSize') or sub.get('hp:fontSize') or ''
                    if fs_raw:
                        try:
                            font_size = int(fs_raw) / 100.0
                        except (ValueError, TypeError):
                            pass
                elif sub_local == 't' and sub.text:
                    text_parts.append(sub.text)
                elif sub_local == 'tab':
                    text_parts.append('\t')
                elif sub_local == 'lineBreak':
                    text_parts.append('\n')

            text = ''.join(text_parts)
            if text:
                runs.append(TextRun(
                    text=text, bold=bold, italic=italic,
                    underline=underline, font_size=font_size
                ))

        # <hp:t>가 <hp:run> 없이 직접 나오는 HWPX 버전 대응
        elif local == 't' and child.text:
            runs.append(TextRun(text=child.text))
        elif local == 'tab':
            runs.append(TextRun(text='\t'))

    return runs


def _bool_attr(elem: ET.Element, name: str) -> bool:
    """요소 속성을 bool로 파싱. 'true'/'1'/'True' → True."""
    val = elem.get(name) or elem.get(f'hp:{name}') or '0'
    return val.lower() in ('1', 'true')


def _detect_heading_level(para: ET.Element) -> int:
    """단락 요소에서 제목 레벨(0=본문, 1~6) 감지."""
    for elem in para:
        local = _local(elem.tag)
        if local in ('pPr', 'paraPr'):
            outline = elem.get('outlineLevel') or elem.get('level') or ''
            if outline:
                try:
                    level = int(outline)
                    if 1 <= level <= 6:
                        return level
                    if level == 0:
                        return 0
                except (ValueError, TypeError):
                    pass
            style_id = elem.get('styleId') or elem.get('style') or ''
            if style_id:
                m = re.search(r'[Hh]eading\s*(\d)', style_id)
                if m:
                    return min(int(m.group(1)), 6)
    return 0


def _detect_list(para: ET.Element) -> tuple[int, str]:
    """단락에서 목록 레벨/스타일 감지. 반환: (level, style)."""
    for elem in para:
        local = _local(elem.tag)
        if local in ('pPr', 'paraPr'):
            # numPr: 번호 목록
            for sub in elem:
                sub_local = _local(sub.tag)
                if sub_local == 'numPr':
                    level_elem = sub.find('.//{*}ilvl') or sub.find('.//{*}level')
                    level = 0
                    if level_elem is not None:
                        try:
                            level = int(level_elem.get('val') or 0)
                        except (ValueError, TypeError):
                            pass
                    # numId로 bullet vs decimal 구분 (단순화)
                    return level, 'bullet'
    return -1, 'none'


def _extract_table_ast(tbl: ET.Element):
    """<hp:tbl> → Table AST."""
    from .doc_ast import Table, TableRow, TableCell, Paragraph, TextRun
    rows = []
    for child in tbl:
        local = _local(child.tag)
        if local == 'tr':
            row = _extract_row_ast(child)
            if row:
                rows.append(TableRow(cells=row))
    return Table(rows=rows) if rows else None


def _extract_row_ast(tr: ET.Element) -> list:
    """<hp:tr> → List[TableCell]."""
    from .doc_ast import TableCell, Paragraph, TextRun
    cells = []
    for child in tr:
        local = _local(child.tag)
        if local == 'tc':
            # span 정보
            col_span = 1
            for sub in child:
                if _local(sub.tag) in ('cellSpan', 'colSpan'):
                    try:
                        col_span = max(1, int(sub.get('colSpan') or sub.get('colspan') or 1))
                    except (ValueError, TypeError):
                        pass

            # 셀 내 단락 수집
            paras = []
            for sub in child:
                if _local(sub.tag) == 'p':
                    runs = _extract_para_runs(sub)
                    paras.append(Paragraph(runs=runs))

            cells.append(TableCell(paragraphs=paras, col_span=col_span))
            for _ in range(col_span - 1):
                cells.append(TableCell(paragraphs=[Paragraph(runs=[TextRun('')])]))
    return cells
