# core/exporter.py — PDF 저장 / DOCX / Markdown 변환
from __future__ import annotations
import os
import fitz
import re
from pathlib import Path


# ─────────────────────────────────────────────
# 한글(HWP) 변환 헬퍼 — 버전 무관 폴백 체인
# ─────────────────────────────────────────────

def _hnc_detect_from_registry() -> tuple[str | None, str | None]:
    """
    Windows 레지스트리에서 한컴오피스 설치 정보를 탐지한다.
    Returns: (com_id, exe_path) — 탐지 실패 시 None
    """
    try:
        import winreg
    except ImportError:
        return None, None  # 비-Windows 환경

    com_id: str | None = None
    exe_path: str | None = None

    # 1) COM ID 탐지: HKCR에 등록된 HWP 관련 ProgID 검색
    _known_com_ids = [
        'HWPFrame.HwpObject',
        'HWPFrame.HwpObject.1',
        'Hwp.Application',
        'HncApp.Application',
    ]
    for prog_id in _known_com_ids:
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id):
                com_id = prog_id
                break
        except OSError:
            continue

    # 2) 실행파일 경로 탐지: HNC 설치 레지스트리 검색
    _reg_roots = [
        (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\HNC\HOffice'),
        (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\HNC\HOffice'),
        (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\HNC'),
        (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\HNC'),
        (winreg.HKEY_CURRENT_USER,  r'SOFTWARE\HNC\HOffice'),
    ]
    for hive, key_path in _reg_roots:
        try:
            with winreg.OpenKey(hive, key_path) as k:
                install_dir, _ = winreg.QueryValueEx(k, 'InstallPath')
                for sub in ('Bin\\Hwp.exe', 'Bin\\HwpEdt.exe', 'Hwp.exe'):
                    candidate = Path(str(install_dir)) / sub
                    if candidate.exists():
                        exe_path = str(candidate)
                        break
        except (OSError, FileNotFoundError):
            continue
        if exe_path:
            break

    # 3) 일반 설치 경로 fallback (레지스트리 없을 때)
    if not exe_path:
        _common_paths = [
            # 한글 2024
            r'C:\Program Files\HNC\HOffice2024\Bin\Hwp.exe',
            r'C:\Program Files\HNC\HOffice2024\Bin\HwpEdt.exe',
            # 한글 2022
            r'C:\Program Files\HNC\HOffice2022\Bin\Hwp.exe',
            r'C:\Program Files\Hnc\HOffice120\Bin\Hwp.exe',
            # 한글 2020
            r'C:\Program Files\HNC\HOffice2020\Bin\Hwp.exe',
            r'C:\Program Files\Hnc\HOffice110\Bin\Hwp.exe',
            # 한글 2018
            r'C:\Program Files\HNC\HOffice10\Bin\Hwp.exe',
            # 한글 2014~2016
            r'C:\Program Files\HNC\HOffice9\Bin\Hwp.exe',
            # 구버전
            r'C:\Program Files (x86)\HNC\HOffice10\Bin\Hwp.exe',
            r'C:\Program Files\HNC\Hwp\Bin\Hwp.exe',
        ]
        for p in _common_paths:
            if Path(p).exists():
                exe_path = p
                break

    return com_id, exe_path


def _hnc_try_com(docx_path: str, hwp_path: str,
                 preferred_com_id: str | None,
                 diag: list | None = None) -> bool:
    """
    한글 COM 자동화로 DOCX → HWP 변환 시도.
    성공 시 True, 실패 시 False 반환 (예외 발생하지 않음).
    """
    try:
        import win32com.client
    except ImportError:
        return False

    # 시도할 COM ID 목록 (탐지된 ID를 맨 앞에)
    com_ids = []
    if preferred_com_id:
        com_ids.append(preferred_com_id)
    for cid in ('HWPFrame.HwpObject', 'HWPFrame.HwpObject.1',
                'Hwp.Application', 'HncApp.Application'):
        if cid not in com_ids:
            com_ids.append(cid)

    if diag is None:
        diag = []

    for com_id in com_ids:
        hwp = None
        try:
            hwp = win32com.client.Dispatch(com_id)
            diag.append(f'[COM] Dispatch({com_id}) 성공')

            # ── 한글 2018+ 보안 모듈 등록 ──────────────────────────
            reg_ok = False
            for module_args in [
                ('FilePathCheckDLL', 'FilePathCheckerModuleExist'),  # 2020+
                ('FilePathCheckDLL', 'FilePathCheckerModule'),        # 2018
                ('SecurityModule',   'FilePathCheckerModuleExist'),
                ('SecurityModule',   'FilePathCheckerModule'),
            ]:
                try:
                    hwp.RegisterModule(*module_args)
                    diag.append(f'[COM] RegisterModule{module_args} 성공')
                    reg_ok = True
                    break
                except Exception as e:
                    diag.append(f'[COM] RegisterModule{module_args} 실패: {e}')

            # ── 보안/확인 다이얼로그 자동 허용 (한글 2022+) ─────────
            # 65535 = 모든 메시지박스 자동으로 기본값(Yes/OK) 선택
            try:
                hwp.SetMessageBoxMode(65535)
                diag.append('[COM] SetMessageBoxMode(65535) 성공')
            except Exception as e:
                diag.append(f'[COM] SetMessageBoxMode 실패(무시): {e}')

            # ── Open 시도 ───────────────────────────────────────────
            opened = False
            for args in [
                (docx_path,),
                (docx_path, '', ''),
                (docx_path, 'DOCX', ''),
                (docx_path, 'MSWord', ''),
                (docx_path, '', 'forceopen:true'),
            ]:
                try:
                    ret = hwp.Open(*args)
                    diag.append(f'[COM] Open{args} → {ret!r}')
                    if ret or ret is None:
                        opened = True
                        break
                except Exception as e:
                    diag.append(f'[COM] Open{args} 예외: {e}')

            if not opened:
                diag.append(f'[COM] Open 전부 실패, 다음 COM ID 시도')
                continue

            # ── SaveAs 시도 ─────────────────────────────────────────
            # 한글 버전마다 SaveAs 인자 개수가 다름
            # 2024+: SaveAs(path, format, arg) — 3개 필수
            # 구버전: SaveAs(path, format) 또는 SaveAs(path)
            saved = False
            for args in [
                (hwp_path, 'HWP', ''),                      # 3인자 (2020+)
                (hwp_path, 'HWP', 'forceoverwrite:true'),   # 3인자 강제 덮어쓰기
                (hwp_path, 'hwp', ''),
                (hwp_path, 'HWP'),                          # 2인자 (구버전)
                (hwp_path, 'hwp'),
                (hwp_path,),                                # 1인자
            ]:
                try:
                    ret = hwp.SaveAs(*args)
                    diag.append(f'[COM] SaveAs{args} → {ret!r}')
                    if Path(hwp_path).exists() and Path(hwp_path).stat().st_size > 0:
                        saved = True
                        break
                except Exception as e:
                    diag.append(f'[COM] SaveAs{args} 예외: {e}')

            if saved:
                diag.append('[COM] 변환 성공')
                return True
            diag.append('[COM] SaveAs 전부 실패')

        except Exception as e:
            diag.append(f'[COM] Dispatch({com_id}) 실패: {e}')
            continue
        finally:
            if hwp is not None:
                try:
                    hwp.Quit()
                except Exception:
                    pass

    return False


def _hnc_try_subprocess(docx_path: str, hwp_path: str,
                        exe_path: str | None) -> bool:
    """
    한글 실행파일을 직접 호출해 DOCX → HWP 변환 시도.
    성공 시 True, 실패 시 False 반환.
    """
    import subprocess, time

    candidates: list[str] = []
    if exe_path:
        candidates.append(exe_path)

    # 실행파일을 못 찾았을 경우 PATH에서 탐색
    import shutil
    for name in ('Hwp.exe', 'HwpEdt.exe'):
        found = shutil.which(name)
        if found and found not in candidates:
            candidates.append(found)

    for exe in candidates:
        # 한글은 공식 CLI 변환 스위치가 없어 /convert 인자 시도
        for args in [
            [exe, '/convert', docx_path, hwp_path],
            [exe, docx_path, '/saveas', hwp_path],
        ]:
            try:
                proc = subprocess.run(
                    args,
                    timeout=30,
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
                )
                # 출력 파일이 생성됐으면 성공
                if Path(hwp_path).exists() and Path(hwp_path).stat().st_size > 0:
                    return True
            except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
                continue

    return False


# ─────────────────────────────────────────────
# PDF → AST 헬퍼 (구조 보존 DOCX용)
# ─────────────────────────────────────────────

def _compute_heading_thresholds(pages: list) -> dict:
    """
    페이지 목록의 폰트 크기 분포를 분석해 동적 제목 임계값 반환.
    반환: {'h1': float, 'h2': float, 'body': float}
    """
    sizes: list[float] = []
    for page in pages:
        try:
            raw = page.get_text('dict')
            for block in raw.get('blocks', []):
                if block.get('type') != 0:
                    continue
                for line in block.get('lines', []):
                    for span in line.get('spans', []):
                        if span.get('text', '').strip():
                            sizes.append(float(span.get('size') or 11))
        except Exception:
            pass

    if not sizes:
        return {'h1': 18.0, 'h2': 14.0, 'body': 11.0}

    sizes.sort()
    n = len(sizes)
    body = sizes[n // 2]  # 중앙값 = 본문 기준

    h1 = max(body * 1.4, sizes[min(int(n * 0.95), n - 1)])
    h2 = max(body * 1.15, sizes[min(int(n * 0.85), n - 1)])

    # h1 == h2 == body 면 (단일 크기 문서) 제목 감지 비활성화
    if h1 <= body * 1.05:
        h1 = h2 = body * 999  # 사실상 제목 없음

    return {'h1': h1, 'h2': h2, 'body': body}


def _block_inside_any_table(block_rect: fitz.Rect, table_list: list) -> bool:
    """블록 bbox가 테이블 내부에 50% 이상 겹치는지 확인."""
    block_area = block_rect.get_area()
    if block_area <= 0:
        return False
    for t in table_list:
        t_rect = fitz.Rect(t.bbox)
        inter = t_rect & block_rect
        if inter.get_area() >= block_area * 0.5:
            return True
    return False


def _pdf_page_to_ast(page: fitz.Page, thresholds: dict) -> list:
    """
    PDF 페이지 한 장을 AST List[Block]으로 변환.
    fitz span flags에서 bold/italic 추출, find_tables()로 테이블 감지.
    """
    from .doc_ast import TextRun, Paragraph, Table, TableRow, TableCell, Block

    h1_thresh = thresholds['h1']
    h2_thresh = thresholds['h2']

    # 테이블 수집
    try:
        tables_obj = page.find_tables()
        table_list = tables_obj.tables if hasattr(tables_obj, 'tables') else list(tables_obj)
    except Exception:
        table_list = []

    inserted_tables: set[int] = set()

    # 이벤트 목록: (y0, 'text'|'table', data)
    events: list[tuple[float, str, object]] = []

    raw = page.get_text('dict', flags=fitz.TEXT_PRESERVE_WHITESPACE)
    for block in raw.get('blocks', []):
        if block.get('type') != 0:
            continue
        block_rect = fitz.Rect(block['bbox'])
        if _block_inside_any_table(block_rect, table_list):
            continue
        events.append((block['bbox'][1], 'text', block))

    for i, t in enumerate(table_list):
        events.append((t.bbox[1], 'table', (i, t)))

    events.sort(key=lambda e: e[0])

    blocks: list[Block] = []

    for _, etype, data in events:
        if etype == 'table':
            t_idx, t_obj = data
            if t_idx not in inserted_tables:
                ast_table = _fitz_table_to_ast(t_obj)
                if ast_table:
                    blocks.append(ast_table)
                inserted_tables.add(t_idx)
        else:
            # text block → line 단위 단락
            for line in data.get('lines', []):
                spans = line.get('spans', [])
                if not any(s.get('text', '').strip() for s in spans):
                    continue

                max_size = max((float(s.get('size') or 0) for s in spans), default=0)
                runs = _spans_to_runs(spans)

                if max_size >= h1_thresh:
                    text = ''.join(s.get('text', '') for s in spans).strip()
                    blocks.append(Paragraph(
                        runs=[TextRun(text=text)], heading_level=1
                    ))
                elif max_size >= h2_thresh:
                    text = ''.join(s.get('text', '') for s in spans).strip()
                    blocks.append(Paragraph(
                        runs=[TextRun(text=text)], heading_level=2
                    ))
                else:
                    if runs:
                        blocks.append(Paragraph(runs=runs))

    return blocks


def _spans_to_runs(spans: list) -> list:
    """fitz span 목록 → TextRun 목록 (bold/italic 추출)."""
    from .doc_ast import TextRun
    runs = []
    for span in spans:
        text = span.get('text', '')
        if not text:
            continue
        flags = int(span.get('flags') or 0)
        size  = float(span.get('size') or 0)
        bold   = bool(flags & 16)   # bit4
        italic = bool(flags & 2)    # bit1
        runs.append(TextRun(text=text, bold=bold, italic=italic, font_size=size))
    return runs


def _fitz_table_to_ast(fitz_table) -> 'Table | None':
    """fitz Table 객체 → Table AST."""
    from .doc_ast import Table, TableRow, TableCell, Paragraph, TextRun
    try:
        raw_rows = fitz_table.extract()
    except Exception:
        return None
    if not raw_rows:
        return None

    rows = []
    for row_data in raw_rows:
        cells = []
        for cell_val in row_data:
            text = str(cell_val).strip() if cell_val is not None else ''
            text = ' '.join(text.split())
            para = Paragraph(runs=[TextRun(text=text)] if text else [])
            cells.append(TableCell(paragraphs=[para]))
        rows.append(TableRow(cells=cells))

    return Table(rows=rows) if rows else None


def _page_lines(page: fitz.Page) -> list[tuple[str, float]]:
    """페이지에서 (line_text, font_size) 목록을 반환한다.

    한글 PDF 는 글자 하나씩 별도 위치 오브젝트로 저장되는 경우가 많다.
    rawdict 로 모든 문자의 bbox 를 수집한 뒤:
      1) y_mid ± 3pt 기준으로 같은 시각적 줄을 묶는다.
      2) 같은 줄 내에서 x 순 정렬 후, 인접 char 사이 gap > prev_char_width * 0.4
         이면 공백을 삽입한다.
    """
    try:
        raw = page.get_text('rawdict', flags=fitz.TEXT_PRESERVE_WHITESPACE)
    except Exception:
        return []

    # ── 모든 문자 수집: (x0, x1, y_mid, char, fs) ────────────────
    all_chars: list[tuple[float, float, float, str, float]] = []
    for blk in raw.get('blocks', []):
        if blk.get('type') != 0:
            continue
        for line in blk.get('lines', []):
            for span in line.get('spans', []):
                fs = float(span.get('size') or 11)
                for ch in span.get('chars', []):
                    c = ch.get('c', '')
                    if not c or c in ('\n', '\r', '\x00'):
                        continue
                    bbox = ch.get('bbox')
                    if not bbox or len(bbox) < 4:
                        continue
                    x0, y0, x1, y1 = map(float, bbox[:4])
                    y_mid = (y0 + y1) / 2
                    all_chars.append((x0, x1, y_mid, c, fs))

    if not all_chars:
        return []

    # ── y_mid 기준으로 시각적 줄 묶기 (tolerance = 3pt) ─────────
    all_chars.sort(key=lambda t: t[2])   # y 순 정렬

    Y_TOL = 3.0
    buckets: list[list] = []   # 각 원소: [y_mid, [(x0, x1, c, fs), ...]]

    for x0, x1, y_mid, c, fs in all_chars:
        placed = False
        for bkt in reversed(buckets):
            if abs(bkt[0] - y_mid) <= Y_TOL:
                bkt[1].append((x0, x1, c, fs))
                placed = True
                break
        if not placed:
            buckets.append([y_mid, [(x0, x1, c, fs)]])

    # ── 각 줄: x 순 정렬 후 gap 으로 공백 삽입 ───────────────────
    result: list[tuple[str, float]] = []

    for y_mid, chars in sorted(buckets, key=lambda b: b[0]):
        chars_s = sorted(chars, key=lambda t: t[0])   # x 순
        text = chars_s[0][2]
        line_fs = chars_s[0][3]

        for i in range(1, len(chars_s)):
            prev_x0, prev_x1, _, prev_fs = chars_s[i - 1]
            curr_x0, curr_x1, curr_c, curr_fs = chars_s[i]
            char_w = max(prev_x1 - prev_x0, 1.0)   # 이전 글자 폭
            gap    = curr_x0 - prev_x1
            # 이전 글자 폭의 40 % 초과이면 공백
            if gap > char_w * 0.40:
                text += ' '
            text += curr_c
            line_fs = curr_fs   # 마지막 span fs 기준

        text = text.strip()
        if text:
            result.append((text, line_fs))

    return result


def _pdf_name(value: str) -> str:
    safe = value.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
    return f'({safe})'


def _annot_payload(page: fitz.Page, annot) -> dict:
    info = annot.info or {}
    rect = annot.rect
    subtype = annot.type[1] if isinstance(annot.type, tuple) and len(annot.type) > 1 else 'Annot'
    content = info.get('content') or info.get('title') or info.get('subject') or ''
    return {
        'page': page.number,
        'xref': getattr(annot, 'xref', 0),
        'subtype': str(subtype),
        'rect': [float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1)],
        'content': str(content),
        'name': str(info.get('name') or ''),
        'title': str(info.get('title') or ''),
        'subject': str(info.get('subject') or ''),
        'flags': int(getattr(annot, 'flags', 0) or 0),
    }


_MD_LIST_RE = re.compile(r'^\s*(?:[-*+]\s+|\d+[.)]\s+|[가-힣A-Za-z]\)\s+)')
_MD_SENTENCE_END_RE = re.compile(r'[.!?…]\s*$|[다요죠니다]\.\s*$')


def _normalize_text_line(text: str) -> str:
    return ' '.join((text or '').replace('\u00a0', ' ').split())


def _merge_body_lines(lines: list[str]) -> list[str]:
    """PDF 줄단위 본문을 문단 중심으로 병합해 Markdown 가독성을 높인다."""
    merged: list[str] = []
    buf: list[str] = []

    def flush():
        nonlocal buf
        if buf:
            merged.append(' '.join(buf))
            buf = []

    for raw in lines:
        line = _normalize_text_line(raw)
        if not line:
            flush()
            continue

        if _MD_LIST_RE.match(line):
            flush()
            merged.append(line)
            continue

        if not buf:
            buf = [line]
            continue

        prev = buf[-1]
        if _MD_SENTENCE_END_RE.search(prev):
            flush()
            buf = [line]
        else:
            buf.append(line)

    flush()
    return merged

class Exporter:

    # ── PDF ────────────────────────────────────────────────────────
    def save_pdf(self, doc: fitz.Document, path: str):
        doc.save(path, garbage=4, deflate=True, deflate_images=True)

    # ── DOCX ───────────────────────────────────────────────────────
    def _collect_annots(self, fitz_doc: fitz.Document) -> list[dict]:
        items: list[dict] = []
        for page in fitz_doc:
            try:
                annots = list(page.annots() or [])
            except Exception:
                annots = []
            for annot in annots:
                try:
                    items.append(_annot_payload(page, annot))
                except Exception:
                    continue
        return items

    def export_fdf(self, fitz_doc: fitz.Document, path: str):
        annots = self._collect_annots(fitz_doc)
        lines = ['%FDF-1.2', '1 0 obj', '<<', '/FDF << /Annots [']
        for item in annots:
            rect = ' '.join(f'{v:.2f}' for v in item['rect'])
            lines.extend([
                '<<',
                f"/Page {item['page']}",
                f"/Subtype /{item['subtype']}",
                f"/Rect [{rect}]",
                f"/Contents {_pdf_name(item['content'])}",
            ])
            if item['title']:
                lines.append(f"/T {_pdf_name(item['title'])}")
            if item['subject']:
                lines.append(f"/Subj {_pdf_name(item['subject'])}")
            if item['name']:
                lines.append(f"/NM {_pdf_name(item['name'])}")
            lines.append('>>')
        lines.extend([']', '>>', '>>', 'endobj', 'trailer', '<< /Root 1 0 R >>', '%%EOF'])
        Path(path).write_text('\n'.join(lines), encoding='utf-8')

    def export_xfdf(self, fitz_doc: fitz.Document, path: str):
        import html
        annots = self._collect_annots(fitz_doc)
        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<xfdf xmlns="http://ns.adobe.com/xfdf/" xml:space="preserve">',
            '  <annots>',
        ]
        for item in annots:
            rect = ','.join(f'{v:.2f}' for v in item['rect'])
            attrs = [
                f'page="{item["page"]}"',
                f'rect="{rect}"',
                f'flags="{item["flags"]}"',
            ]
            if item['title']:
                attrs.append(f'title="{html.escape(item["title"])}"')
            if item['subject']:
                attrs.append(f'subject="{html.escape(item["subject"])}"')
            if item['name']:
                attrs.append(f'name="{html.escape(item["name"])}"')
            attrs_text = ' '.join(attrs)
            tag = item['subtype'].lower()
            lines.append(f'    <{tag} {attrs_text}>')
            if item['content']:
                lines.append(f'      <contents-richtext><body>{html.escape(item["content"])}</body></contents-richtext>')
            lines.append(f'    </{tag}>')
        lines.extend(['  </annots>', '</xfdf>'])
        Path(path).write_text('\n'.join(lines), encoding='utf-8')

    # ── HWP (한글 COM 자동화) ──────────────────────────────────────
    def to_hwp(self, fitz_doc: fitz.Document, path: str,
               page_range: list[int] | None = None):
        """
        PDF → HWP 변환.
        버전 무관 폴백 체인:
          1) 레지스트리로 한글 설치 정보 탐지
          2) COM 자동화 (버전별 ID + Open/SaveAs 파라미터 조합 전수 시도)
          3) 한글 실행파일 직접 호출 (subprocess)
        """
        import tempfile, os

        # ── 임시 파일 경로 준비 ─────────────────────────────────────
        with tempfile.NamedTemporaryFile(suffix='.pdf',  delete=False) as f:
            tmp_pdf  = f.name
        with tempfile.NamedTemporaryFile(suffix='.docx', delete=False) as f:
            tmp_docx = f.name
        try:
            # fitz_doc → 임시 PDF 저장 (pdf2docx는 파일 경로 필요)
            fitz_doc.save(tmp_pdf)

            # pdf2docx로 PDF → DOCX 변환 (우리 자체 구현보다 품질 우수)
            try:
                from pdf2docx import Converter as _Pdf2Docx
                start_page = page_range[0]  if page_range else 0
                end_page   = page_range[-1] + 1 if page_range else None
                cv = _Pdf2Docx(tmp_pdf)
                cv.convert(tmp_docx, start=start_page, end=end_page)
                cv.close()
            except ImportError:
                # pdf2docx 미설치 시 기존 방식으로 fallback
                self.to_docx_with_structure(fitz_doc, tmp_docx, page_range)

            abs_docx = str(Path(tmp_docx).resolve())
            abs_hwp  = str(Path(path).resolve())

            # ── Step 1: 레지스트리로 한글 탐지 ─────────────────────
            reg_com_id, reg_exe = _hnc_detect_from_registry()

            # ── Step 2: COM 자동화 시도 ─────────────────────────────
            diag: list[str] = []
            com_tried = _hnc_try_com(abs_docx, abs_hwp, reg_com_id, diag)
            if com_tried:
                return  # 성공

            # ── Step 3: 실행파일 직접 호출 시도 ────────────────────
            exe_tried = _hnc_try_subprocess(abs_docx, abs_hwp, reg_exe)
            if exe_tried:
                return  # 성공

            # ── 모두 실패 → 진단 정보 포함 에러 ────────────────────
            diag_text = '\n'.join(diag) if diag else '없음'
            raise RuntimeError(
                '한글(HWP)로 변환하지 못했습니다.\n\n'
                f'탐지된 COM ID : {reg_com_id or "없음"}\n'
                f'탐지된 실행파일: {reg_exe or "없음"}\n\n'
                f'[진단 로그]\n{diag_text}'
            )
        finally:
            for tmp in (tmp_pdf, tmp_docx):
                try:
                    os.unlink(tmp)
                except Exception:
                    pass

    def to_docx(self, fitz_doc: fitz.Document, path: str,
                page_range: list[int] | None = None):
        from docx import Document
        from docx.shared import Inches, Pt
        import io

        d = Document()
        pages = page_range or list(range(fitz_doc.page_count))

        for pg_idx in pages:
            page = fitz_doc[pg_idx]

            if pg_idx != pages[0]:
                d.add_page_break()
            d.add_heading(f'페이지 {pg_idx + 1}', level=2)

            # 이미지 블록
            try:
                for blk in page.get_text('dict', flags=3)['blocks']:
                    if blk.get('type') == 1:
                        try:
                            img = fitz_doc.extract_image(blk['image'])
                            d.add_picture(io.BytesIO(img['image']), width=Inches(4))
                        except Exception:
                            pass
            except Exception:
                pass

            # 텍스트 줄
            for line_text, fs in _page_lines(page):
                if line_text:
                    para = d.add_paragraph(line_text)
                    for run in para.runs:
                        run.font.size = Pt(max(8, min(fs, 36)))

        d.save(path)

    # ── Markdown ───────────────────────────────────────────────────
    def _to_markdown_via_markitdown(self, fitz_doc: fitz.Document, out_path: str) -> bool:
        """MarkItDown으로 PDF -> Markdown 변환 시도. 성공 시 True."""
        try:
            from markitdown import MarkItDown
        except Exception:
            return False

        source_pdf: str | None = None
        temp_pdf: str | None = None
        try:
            doc_name = str(getattr(fitz_doc, 'name', '') or '')
            if doc_name and Path(doc_name).exists():
                source_pdf = doc_name
            else:
                with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as f:
                    temp_pdf = f.name
                fitz_doc.save(temp_pdf)
                source_pdf = temp_pdf

            md = MarkItDown()
            result = None
            for method_name in ('convert', 'convert_local'):
                fn = getattr(md, method_name, None)
                if callable(fn):
                    result = fn(source_pdf)
                    break
            if result is None:
                return False

            text = (
                getattr(result, 'text_content', None)
                or getattr(result, 'markdown', None)
                or getattr(result, 'content', None)
            )
            if text is None:
                text = str(result)
            if not isinstance(text, str):
                text = str(text)

            Path(out_path).write_text(text, encoding='utf-8')
            return True
        except Exception:
            return False
        finally:
            if temp_pdf:
                try:
                    os.unlink(temp_pdf)
                except Exception:
                    pass
    def to_markdown(self, fitz_doc: fitz.Document, path: str,
                    page_range: list[int] | None = None):
        # 기본은 즉시 응답 가능한 기존 변환을 사용한다.
        # MarkItDown은 무거워 UI 프리징이 발생할 수 있어 명시적으로 켠 경우에만 사용.
        use_markitdown = os.environ.get('PDF_EDITOR_USE_MARKITDOWN', '').strip() == '1'
        if page_range is None and use_markitdown and self._to_markdown_via_markitdown(fitz_doc, path):
            return

        pages = page_range or list(range(fitz_doc.page_count))
        lines = []

        for pg_idx in pages:
            page = fitz_doc[pg_idx]
            lines.append(f'\n---\n## 페이지 {pg_idx + 1}\n')

            body_bucket: list[str] = []
            for line_text, fs in _page_lines(page):
                line_text = _normalize_text_line(line_text)
                if not line_text:
                    continue
                if fs >= 18:
                    if body_bucket:
                        lines.extend(_merge_body_lines(body_bucket))
                        body_bucket = []
                    lines.append(f'# {line_text}')
                elif fs >= 14:
                    if body_bucket:
                        lines.extend(_merge_body_lines(body_bucket))
                        body_bucket = []
                    lines.append(f'## {line_text}')
                else:
                    body_bucket.append(line_text)

            if body_bucket:
                lines.extend(_merge_body_lines(body_bucket))

        Path(path).write_text('\n'.join(lines), encoding='utf-8')

    # ── DOCX (구조 보존) ───────────────────────────────────────────
    def to_docx_hq(self, fitz_doc: fitz.Document, path: str,
                   page_range: list[int] | None = None):
        """
        PDF → DOCX 고품질 변환.
        pdf2docx 설치 시 사용, 미설치 시 to_docx_with_structure로 fallback.
        표·선·띄어쓰기·폰트·이미지 위치 등을 최대한 보존한다.
        """
        import tempfile, os
        try:
            from pdf2docx import Converter as _Pdf2Docx
        except ImportError:
            # pdf2docx 미설치 → 기존 방식
            self.to_docx_with_structure(fitz_doc, path, page_range)
            return

        with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as f:
            tmp_pdf = f.name
        try:
            fitz_doc.save(tmp_pdf)
            start_page = page_range[0]      if page_range else 0
            end_page   = page_range[-1] + 1 if page_range else None
            cv = _Pdf2Docx(tmp_pdf)
            cv.convert(path, start=start_page, end=end_page)
            cv.close()
        finally:
            try:
                os.unlink(tmp_pdf)
            except Exception:
                pass

    def ocr_to_docx(self, pages_text: dict, path: str) -> None:
        """
        OCR 추출 텍스트(페이지별 dict) → DOCX 저장.
        pages_text: {0: '페이지1 텍스트', 1: '페이지2 텍스트', ...} (0-based 인덱스)
        """
        from docx import Document
        from docx.shared import Pt, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        doc = Document()
        # 기본 폰트 설정
        style = doc.styles['Normal']
        style.font.name = 'Malgun Gothic'
        style.font.size = Pt(11)

        sorted_pages = sorted(pages_text.keys())
        for i, page_idx in enumerate(sorted_pages):
            text = pages_text[page_idx].strip()
            if not text:
                continue

            # 페이지 구분 헤더
            heading = doc.add_heading(f'페이지 {page_idx + 1}', level=2)
            heading.alignment = WD_ALIGN_PARAGRAPH.LEFT

            # 페이지 텍스트 — 빈 줄 기준으로 단락 분리
            paragraphs = text.split('\n\n')
            for para_text in paragraphs:
                para_text = para_text.strip()
                if not para_text:
                    continue
                # 단일 개행은 공백으로 이어붙임
                para_text = ' '.join(
                    line.strip() for line in para_text.splitlines() if line.strip()
                )
                p = doc.add_paragraph()
                run = p.add_run(para_text)
                run.font.name = 'Malgun Gothic'
                run.font.size = Pt(11)

            # 페이지 사이 여백 (마지막 페이지 제외)
            if i < len(sorted_pages) - 1:
                doc.add_paragraph()

        doc.save(path)

    def to_docx_with_structure(self, fitz_doc: fitz.Document, path: str,
                               page_range: list[int] | None = None):
        """
        PDF → DOCX 완전 구조 보존.
        - bold/italic: fitz span flags(bit4=bold, bit1=italic) 직접 추출
        - 테이블: find_tables() → 구조 보존
        - 제목: 전체 폰트 크기 분포 기반 동적 임계값
        """
        from .doc_ast import docx_from_ast, filter_empty_blocks
        from docx import Document
        from docx.shared import Pt

        pages_idx = page_range or list(range(fitz_doc.page_count))
        pages = [fitz_doc[i] for i in pages_idx]

        # 전체 폰트 크기 분포로 제목 임계값 계산
        thresholds = _compute_heading_thresholds(pages)

        all_blocks = []
        for pg_idx, page in zip(pages_idx, pages):
            # 페이지 구분 제목
            from .doc_ast import Paragraph, TextRun
            if pg_idx != pages_idx[0]:
                all_blocks.append(Paragraph(
                    runs=[TextRun(text=f'── 페이지 {pg_idx + 1} ──')],
                    heading_level=3
                ))
            all_blocks.extend(_pdf_page_to_ast(page, thresholds))

        all_blocks = filter_empty_blocks(all_blocks)
        docx_from_ast(all_blocks, path)

    # ── Markdown (테이블 포함) ─────────────────────────────────────
    def to_markdown_with_tables(self, fitz_doc: fitz.Document, path: str,
                                page_range: list[int] | None = None):
        """
        PDF를 Markdown으로 변환하되 표(테이블)를 Markdown 테이블 형식으로 보존.
        fitz.find_tables() (PyMuPDF 1.23+) 사용.
        """
        from .hwp_pdf_extractor import _extract_page
        pages = page_range or list(range(fitz_doc.page_count))
        lines: list[str] = []

        for pg_idx in pages:
            page = fitz_doc[pg_idx]
            lines.append(f'\n---\n## 페이지 {pg_idx + 1}\n')
            lines.extend(_extract_page(page))

        Path(path).write_text('\n'.join(lines), encoding='utf-8')

    # ── 이미지 → PDF ───────────────────────────────────────────────
    def images_to_pdf(self, image_paths: list[str],
                       out_path: str,
                       page_size: tuple[float, float] | None = None,
                       fit: bool = True):
        doc = fitz.open()
        for img_path in image_paths:
            src      = fitz.open(img_path)
            src_rect = src[0].rect
            w = page_size[0] if page_size else src_rect.width
            h = page_size[1] if page_size else src_rect.height
            page = doc.new_page(width=w, height=h)
            if fit and page_size:
                scale = min(w / src_rect.width, h / src_rect.height)
                nw, nh = src_rect.width * scale, src_rect.height * scale
                dest = fitz.Rect((w - nw) / 2, (h - nh) / 2,
                                  (w + nw) / 2, (h + nh) / 2)
            else:
                dest = fitz.Rect(0, 0, w, h)
            page.insert_image(dest, filename=img_path)
            src.close()
        doc.save(out_path, garbage=4, deflate=True)
        doc.close()
