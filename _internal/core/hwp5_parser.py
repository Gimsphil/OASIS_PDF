"""
HWP5 파서 — OLE2 바이너리 구형 한글 파일 → Markdown
HWP 5.x는 OLE2(CFB) 컨테이너 안에 바이너리 스트림으로 저장된 구조.
olefile 라이브러리 필요: pip install olefile
"""
from __future__ import annotations

import struct
import zlib
from io import BytesIO
from typing import Optional

# HWP5 파일 시그니처
HWP5_SIG = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'

# HWP 레코드 태그 상수 (pyhwp tagids 기준 — 10진수)
HWPTAG_PARA_HEADER   = 66   # 0x42
HWPTAG_PARA_TEXT     = 67   # 0x43
HWPTAG_PARA_CHAR_SHAPE = 68 # 0x44
HWPTAG_PARA_LINE_SEG = 69   # 0x45
HWPTAG_CTRL_HEADER   = 71   # 0x47  (테이블 포함 개체 진입점)
HWPTAG_LIST_HEADER   = 72   # 0x48
HWPTAG_TABLE         = 77   # 0x4d  (HWPTAG_SHAPE_COMPONENT 이후 등장)

# 특수 문자 코드 (HWP 내부 제어 문자, 실제 텍스트가 아님)
_CTRL_CHARS = set(range(0x00, 0x20)) - {0x09, 0x0A, 0x0D}  # 탭/LF/CR 제외


def parse_hwp5_ast(data: bytes) -> list:
    """
    HWP5 바이트 데이터 → AST List[Block].
    parse_hwp5()와 동일한 텍스트를 Paragraph/Table 구조체로 반환.
    bold/italic은 미지원(phase 2); 텍스트+테이블 구조는 보존.
    """
    from .doc_ast import Paragraph, Table, TableRow, TableCell, TextRun

    markdown = parse_hwp5(data)
    if not markdown or markdown.startswith('> ⚠'):
        return []

    blocks: list = []
    lines = markdown.split('\n')
    i = 0
    while i < len(lines):
        line = lines[i]

        # Markdown 테이블 감지 (| 로 시작하는 줄 그룹)
        if line.startswith('|'):
            table_lines: list[str] = []
            while i < len(lines) and lines[i].startswith('|'):
                table_lines.append(lines[i])
                i += 1
            tbl = _md_table_to_ast(table_lines)
            if tbl:
                blocks.append(tbl)
            continue

        # 일반 단락
        text = line.strip()
        runs = [TextRun(text=text)] if text else [TextRun(text='')]
        blocks.append(Paragraph(runs=runs))
        i += 1

    return blocks


def _md_table_to_ast(table_lines: list[str]):
    """Markdown 테이블 줄 → Table AST."""
    from .doc_ast import Table, TableRow, TableCell, Paragraph, TextRun

    # 구분선 제거
    rows_raw = [l for l in table_lines if not all(c in '| -:' for c in l)]
    if not rows_raw:
        return None

    def parse_row(line: str) -> list[str]:
        return [c.strip() for c in line.strip().strip('|').split('|')]

    rows = [parse_row(r) for r in rows_raw]
    max_cols = max(len(r) for r in rows) if rows else 0
    if max_cols == 0:
        return None

    ast_rows = []
    for row in rows:
        cells = []
        for ci in range(max_cols):
            text = row[ci] if ci < len(row) else ''
            para = Paragraph(runs=[TextRun(text=text)])
            cells.append(TableCell(paragraphs=[para]))
        ast_rows.append(TableRow(cells=cells))
    return Table(rows=ast_rows)


def parse_hwp5(data: bytes) -> str:
    """
    HWP5 바이트 데이터를 Markdown 문자열로 변환.
    실패 시 오류 메시지 문자열 반환 (예외 없음).
    """
    try:
        import olefile
    except ImportError:
        return '> ⚠ HWP5 파싱에 필요한 olefile 패키지가 없습니다. pip install olefile'

    if not data[:8] == HWP5_SIG:
        return '> ⚠ HWP5 파일 시그니처가 올바르지 않습니다.'

    try:
        ole = olefile.OleFileIO(BytesIO(data))
    except Exception as e:
        return f'> ⚠ OLE2 파일 열기 실패: {e}'

    try:
        # FileHeader 파싱: 압축/DRM 플래그 확인
        compressed, drm = _parse_file_header(ole)
        if drm:
            return '> ⚠ DRM/암호화된 HWP 파일은 추출할 수 없습니다.'

        # BodyText/Section* 스트림 수집
        section_streams = _get_section_streams(ole)
        if not section_streams:
            return '> ⚠ HWP5 본문 섹션을 찾을 수 없습니다.'

        lines: list[str] = []
        for stream_data in section_streams:
            if compressed:
                try:
                    stream_data = zlib.decompress(stream_data, -15)
                except zlib.error as e:
                    lines.append(f'> ⚠ 섹션 압축 해제 오류: {e}')
                    continue
            lines.extend(_parse_section_stream(stream_data))

        text = '\n'.join(lines).strip()

        # PARA_TEXT 추출이 빈 경우 PrvText(미리보기) 폴백
        if not text and ole.exists('PrvText'):
            text = _read_prv_text(ole)

        return text

    except Exception as e:
        return f'> ⚠ HWP5 파싱 오류: {e}'
    finally:
        ole.close()


# ─────────────────────────────────────────────
# FileHeader 파싱
# ─────────────────────────────────────────────

def _parse_file_header(ole) -> tuple[bool, bool]:
    """
    FileHeader 스트림에서 압축/DRM 플래그를 읽어 반환.
    반환: (is_compressed, is_drm)
    """
    if not ole.exists('FileHeader'):
        return True, False  # 기본값: 압축 있음, DRM 없음

    header = ole.openstream('FileHeader').read()
    if len(header) < 40:
        return True, False

    # 오프셋 32: 버전 (4바이트), 오프셋 36: 속성 플래그 DWORD
    # bit 0 = 압축, bit 1 = DRM/암호화
    flags = struct.unpack_from('<I', header, 36)[0]
    is_compressed = bool(flags & 0x01)
    is_drm        = bool(flags & 0x02)
    return is_compressed, is_drm


# ─────────────────────────────────────────────
# 섹션 스트림 수집
# ─────────────────────────────────────────────

def _get_section_streams(ole) -> list[bytes]:
    """BodyText/Section* 스트림을 순서대로 반환."""
    streams: list[tuple[int, bytes]] = []

    # 방법 1: BodyText/ 디렉토리 아래
    if ole.exists('BodyText'):
        entries = ole.listdir(streams=True)
        for entry in entries:
            # entry는 경로 리스트: ['BodyText', 'Section0'] 등
            if len(entry) >= 2 and entry[0] == 'BodyText':
                name = entry[1]
                m = __import__('re').search(r'(\d+)', name)
                idx = int(m.group(1)) if m else 0
                path = '/'.join(entry)
                try:
                    streams.append((idx, ole.openstream(path).read()))
                except Exception:
                    pass

    # 방법 2: 루트 레벨 Section*
    if not streams:
        entries = ole.listdir(streams=True)
        for entry in entries:
            if len(entry) == 1:
                name = entry[0]
                m = __import__('re').search(r'[Ss]ection(\d+)', name)
                if m:
                    idx = int(m.group(1))
                    try:
                        streams.append((idx, ole.openstream(name).read()))
                    except Exception:
                        pass

    return [data for _, data in sorted(streams)]


# ─────────────────────────────────────────────
# 섹션 스트림 파싱 (HWP 바이너리 레코드)
# ─────────────────────────────────────────────

def _parse_section_stream(data: bytes) -> list[str]:
    """
    HWP 바이너리 레코드 스트림을 순회하며 Markdown 줄 목록 반환.
    레코드 구조: UINT32 헤더 (bits 0-9: tag, bits 10-11: level, bits 12-19: size)

    테이블 구조:
      CTRL_HEADER(71) ctrl_id=b'tbl ' → 테이블 시작
        LIST_HEADER(72) level>0 → 새 셀
          PARA_TEXT(67) → 셀 내용
      level 0으로 복귀 시 테이블 종료
    """
    lines: list[str] = []
    reader = _RecordReader(data)

    # 테이블 상태
    in_table      = False
    table_depth   = 0          # CTRL_HEADER가 등장한 level
    table_rows:   list[list[str]] = []
    current_row:  list[str] = []
    current_cell: list[str] = []
    prev_list_level = -1

    # 테이블 ctrl_id (리틀엔디안 4바이트 ASCII 'tbl ')
    _TBL_ID = b'tbl '

    while reader.has_more():
        tag, level, payload = reader.next_record()
        if tag is None:
            break

        # ── 테이블 종료 감지: level이 테이블 depth 이하로 내려옴 ──
        if in_table and level <= table_depth and tag != HWPTAG_CTRL_HEADER:
            _flush_table(table_rows, current_row, current_cell, lines)
            in_table = False
            table_rows, current_row, current_cell = [], [], []
            prev_list_level = -1

        # ── 태그별 처리 ──
        if tag == HWPTAG_CTRL_HEADER and len(payload) >= 4:
            ctrl_id = payload[:4]
            if ctrl_id == _TBL_ID:
                in_table    = True
                table_depth = level
                table_rows, current_row, current_cell = [], [], []
                prev_list_level = -1

        elif tag == HWPTAG_LIST_HEADER and in_table:
            # 새 셀 시작 — 이전 셀 저장
            if current_cell:
                current_row.append(' '.join(current_cell))
                current_cell = []
            # 새 행 감지: level이 이전 LIST_HEADER와 같은 depth이고 행 정보가 있을 때
            # 간단히: 행은 col이 0으로 돌아올 때 (payload에 row/col 정보 있음)
            if len(payload) >= 4:
                row_idx, col_idx = struct.unpack_from('<HH', payload, 0)
                if col_idx == 0 and prev_list_level >= 0:
                    if current_row:
                        table_rows.append(current_row)
                    current_row = []
                prev_list_level = row_idx

        elif tag == HWPTAG_PARA_TEXT:
            text = _decode_para_text(payload)
            if in_table:
                if text.strip():
                    current_cell.append(text)
            else:
                if text.strip():
                    lines.append(text)
                else:
                    lines.append('')

    # 스트림 끝에 테이블이 열려있을 경우
    if in_table:
        _flush_table(table_rows, current_row, current_cell, lines)

    return lines


def _flush_table(table_rows, current_row, current_cell, lines):
    if current_cell:
        current_row.append(' '.join(current_cell))
    if current_row:
        table_rows.append(current_row)
    if table_rows:
        lines.extend(_rows_to_markdown(table_rows))
        lines.append('')


def _decode_para_text(payload: bytes) -> str:
    """HWPTAG_PARA_TEXT 페이로드 → 유니코드 문자열."""
    # UTF-16LE 디코딩, 2바이트씩
    chars: list[str] = []
    for i in range(0, len(payload) - 1, 2):
        code = struct.unpack_from('<H', payload, i)[0]
        if code == 0x0000:
            break  # 널 종결
        if code in _CTRL_CHARS:
            continue  # 제어 문자 건너뜀
        if code == 0x0009:
            chars.append('\t')
        elif code == 0x000A or code == 0x000D:
            chars.append('\n')
        elif 0x0020 <= code <= 0xFFFF:
            try:
                chars.append(chr(code))
            except (ValueError, OverflowError):
                pass
    return ''.join(chars).strip()


# ─────────────────────────────────────────────
# 테이블 → Markdown
# ─────────────────────────────────────────────

def _rows_to_markdown(rows: list[list[str]]) -> list[str]:
    """행/열 데이터 → Markdown 테이블 줄 목록."""
    if not rows:
        return []

    max_cols = max(len(r) for r in rows)
    if max_cols == 0:
        return []

    normalized = [r + [''] * (max_cols - len(r)) for r in rows]

    result: list[str] = []
    for i, row in enumerate(normalized):
        result.append('| ' + ' | '.join(c.replace('|', '\\|').replace('\n', ' ') for c in row) + ' |')
        if i == 0:
            result.append('| ' + ' | '.join('---' for _ in row) + ' |')
    return result


# ─────────────────────────────────────────────
# 레코드 리더
# ─────────────────────────────────────────────

class _RecordReader:
    """HWP5 바이너리 레코드 순차 읽기."""

    def __init__(self, data: bytes):
        self._data = data
        self._pos = 0

    def has_more(self) -> bool:
        return self._pos + 4 <= len(self._data)

    def next_record(self) -> tuple[Optional[int], int, bytes]:
        """다음 레코드 반환: (tag_id, level, payload). 실패 시 (None, 0, b'')."""
        if not self.has_more():
            return None, 0, b''

        try:
            header = struct.unpack_from('<I', self._data, self._pos)[0]
            self._pos += 4

            tag   = header & 0x3FF          # bits 0-9
            level = (header >> 10) & 0x3    # bits 10-11
            size  = (header >> 12) & 0xFF   # bits 12-19

            # 크기가 0xFF면 다음 4바이트가 실제 크기
            if size == 0xFF:
                if self._pos + 4 > len(self._data):
                    return None, 0, b''
                size = struct.unpack_from('<I', self._data, self._pos)[0]
                self._pos += 4

            # 페이로드 읽기
            end = self._pos + size
            if end > len(self._data):
                end = len(self._data)
            payload = self._data[self._pos:end]
            self._pos = end

            return tag, level, payload

        except struct.error:
            return None, 0, b''


# ─────────────────────────────────────────────
# PrvText 폴백 (필드/컨트롤 위주 문서용)
# ─────────────────────────────────────────────

def _read_prv_text(ole) -> str:
    """
    PrvText 스트림 → 일반 텍스트 문자열.
    HWP 파일에는 항상 미리보기 텍스트가 있으며,
    PARA_TEXT 추출이 실패한 경우(필드/컨트롤 위주 문서) 폴백으로 사용.
    """
    try:
        raw = ole.openstream('PrvText').read()
        text = raw.decode('utf-16-le', errors='replace')
        # 컨트롤 필드 표기 <...> 제거
        import re
        text = re.sub(r'<[^>]*>', '', text)
        # 과도한 빈 줄 정리
        text = re.sub(r'\n{3,}', '\n\n', text).strip()
        return text
    except Exception:
        return ''
