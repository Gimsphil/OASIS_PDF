# ui/canvas_view.py — PdfCanvasView: 메인 PDF 렌더링 뷰
from __future__ import annotations
import fitz
import threading
from PySide6.QtCore import Qt, QPointF, QRectF, Signal, QTimer, QPoint, QRect, QEasingCurve, QPropertyAnimation, QParallelAnimationGroup, QThread
from PySide6.QtGui import (QWheelEvent, QMouseEvent, QKeyEvent,
                            QTransform, QPixmap, QColor, QPainter, QLinearGradient, QBrush, QPen, QImage, QPolygonF, QPainterPath)
from PySide6.QtWidgets import (QGraphicsView, QGraphicsPixmapItem,
                                QGraphicsDropShadowEffect, QToolTip,
                                QLineEdit, QWidget, QHBoxLayout,
                                QLabel, QComboBox, QGraphicsRectItem,
                                QGraphicsOpacityEffect, QGraphicsPolygonItem, QGraphicsLineItem,
                                QToolButton)
from ui.canvas_scene import PdfCanvasScene
from tools.base_tool import BaseTool
from tools.select_tool import SelectTool
from utils.pending_layer import PendingLayer, PendingAnnotation
from utils.fitz_qt_bridge import render_page


# ─────────────────────────────────────────────────────────────────
# 인라인 텍스트 에디터 위젯 (뷰포트 위에 떠 있음)
# ─────────────────────────────────────────────────────────────────
# 한글/CJK 포함 여부 판단
def _has_cjk(text: str) -> bool:
    for c in text:
        cp = ord(c)
        if (0xAC00 <= cp <= 0xD7A3 or   # 한글 음절
                0x1100 <= cp <= 0x11FF or  # 한글 자모
                0x3000 <= cp <= 0x9FFF or  # CJK
                0xF900 <= cp <= 0xFAFF):
            return True
    return False


# 텍스트가 "깨진 문자"처럼 보이는지 휴리스틱으로 판단
def _looks_garbled(text: str) -> bool:
    if not text:
        return False
    bad = sum(1 for c in text
              if c in '\ufffd\x00' or
              (ord(c) < 0x20 and c not in '\t\n') or
              0xE000 <= ord(c) <= 0xF8FF)   # PUA(사용자영역)
    return (bad / len(text)) > 0.2



def _tokenize_lookup_word(text: str) -> list[str]:
    tokens: list[str] = []
    current = ''
    mode = ''
    for ch in text:
        if ch.isspace():
            if current:
                tokens.append(current)
                current = ''
                mode = ''
            continue
        code = ord(ch)
        is_hangul = 0xAC00 <= code <= 0xD7A3 or 0x1100 <= code <= 0x11FF
        is_alpha = ch.isalpha() or ch.isdigit() or ch in ("'", '-', '_')
        if is_hangul:
            ch_mode = 'hangul'
        elif is_alpha:
            ch_mode = 'latin'
        else:
            ch_mode = 'other'
        if ch_mode == 'other':
            if current:
                tokens.append(current)
                current = ''
                mode = ''
            continue
        if mode and ch_mode != mode:
            tokens.append(current)
            current = ch
        else:
            current += ch
        mode = ch_mode
    if current:
        tokens.append(current)
    return tokens


def _best_lookup_word(text: str) -> str:
    tokens = _tokenize_lookup_word(text.strip())
    if not tokens:
        return ''
    tokens.sort(key=lambda t: (-len(t), t))
    return tokens[0]


def _best_lookup_word_at(text: str, fitz_x: float, x0: float, x1: float) -> str:
    stripped = text.strip()
    if not stripped:
        return ''
    tokens = _tokenize_lookup_word(stripped)
    if len(tokens) > 1:
        rel = 0.5 if x1 <= x0 else max(0.0, min(1.0, (fitz_x - x0) / max(1e-6, x1 - x0)))
        char_pos = min(len(stripped) - 1, max(0, int(rel * len(stripped))))
        acc = 0
        for token in tokens:
            start = acc
            end = acc + len(token)
            if start <= char_pos < end:
                return token
            acc = end
        return tokens[0]
    if len(stripped) <= 10:
        return stripped
    rel = 0.5 if x1 <= x0 else max(0.0, min(1.0, (fitz_x - x0) / max(1e-6, x1 - x0)))
    char_pos = min(len(stripped) - 1, max(0, int(rel * len(stripped))))
    left = max(0, char_pos - 3)
    right = min(len(stripped), char_pos + 4)
    chunk = stripped[left:right].strip(".,!?;:\"'()[]{}")
    return chunk or stripped

def _normalize_lookup_word(word: str) -> str:
    word = (word or '').strip(".,!?;:\"'()[]{}")
    if len(word) < 2:
        return word
    if not all(('가' <= ch <= '힣') for ch in word):
        return word

    suffixes = (
        '으로는', '으로도', '으로만', '으로서', '으로써',
        '에게서', '한테서',
        '에서는', '에서만', '에서도',
        '한테는', '한테도',
        '에게는', '에게도',
        '까지는', '까지도', '부터는', '부터도',
        '이라도', '라도',
        '으로', '에서', '에게', '한테',
        '까지', '부터',
        '처럼', '보다', '마저', '조차',
        '이며', '이고', '이나', '나',
        '은', '는', '이', '가', '을', '를',
        '와', '과', '도', '만', '의', '에',
    )
    for suffix in suffixes:
        if len(word) > len(suffix) and word.endswith(suffix):
            return word[:-len(suffix)]
    return word


def _join_word_tokens(tokens: list[str]) -> str:
    text = ''
    no_space_before = {',', '.', '!', '?', ';', ':', '%', ')', ']', '}', '"', "'"}
    no_space_after = {'(', '[', '{', '"', "'"}
    for token in tokens:
        if not token:
            continue
        if not text:
            text = token
            continue
        if token[0] in no_space_before or text[-1] in no_space_after:
            text += token
        else:
            text += ' ' + token
    return text.strip()



# 인라인 편집 시 선택 가능한 글꼴 목록
# (표시명, TTF 경로, PDF 폰트명, Qt 패밀리 이름)
_INLINE_FONT_OPTIONS = [
    ('KoPub 바탕 Light',  'C:/Windows/Fonts/KoPub Batang Light.ttf',  'KoPubBatangLight',  'KoPubBatang'),
    ('KoPub 바탕 Medium', 'C:/Windows/Fonts/KoPub Batang Medium.ttf', 'KoPubBatangMedium', 'KoPubBatang'),
    ('KoPub 바탕 Bold',   'C:/Windows/Fonts/KoPub Batang Bold.ttf',   'KoPubBatangBold',   'KoPubBatang'),
    ('KoPub 돋움 Light',  'C:/Windows/Fonts/KoPub Dotum Light.ttf',   'KoPubDotumLight',   'KoPubDotum'),
    ('KoPub 돋움 Medium', 'C:/Windows/Fonts/KoPub Dotum Medium.ttf',  'KoPubDotumMedium',  'KoPubDotum'),
    ('KoPub 돋움 Bold',   'C:/Windows/Fonts/KoPub Dotum Bold.ttf',    'KoPubDotumBold',    'KoPubDotum'),
    ('맑은 고딕',         'C:/Windows/Fonts/malgun.ttf',               'MalgunGothic',      'Malgun Gothic'),
    ('맑은 고딕 Bold',    'C:/Windows/Fonts/malgunbd.ttf',             'MalgunGothicBold',  'Malgun Gothic'),
    ('함초롬바탕',        'C:/Windows/Fonts/HANBatang.ttf',            'HanBatang',         '함초롬바탕'),
    ('함초롬바탕 Bold',   'C:/Windows/Fonts/HANBatangB.ttf',           'HanBatangB',        '함초롬바탕'),
]


# ─────────────────────────────────────────────────────────────────
class _InlineEdit(QLineEdit):
    """PDF 본문 텍스트를 제자리에서 편집하는 오버레이 위젯.
    Enter → 확정 / Esc → 취소 / 포커스 이탈 → 취소 (실수 방지)"""

    _STYLE_NORMAL = """
        QLineEdit {
            background: rgba(255, 255, 200, 245);
            border: 2px solid #1a7fc1;
            border-radius: 2px;
            padding: 0px 3px;
            selection-background-color: #90caf9;
        }
    """
    _STYLE_WARN = """
        QLineEdit {
            background: rgba(255, 235, 200, 245);
            border: 2px solid #e65100;
            border-radius: 2px;
            padding: 0px 3px;
            selection-background-color: #ffcc80;
        }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fitz_rect:     fitz.Rect | None = None
        self.fs:            float            = 11.0
        self.original_text: str              = ''
        self._committed:    bool             = False
        self.origin:        tuple | None     = None   # (x, y) 실제 베이스라인 점
        self.font_key:      int              = 0      # _INLINE_FONT_OPTIONS 인덱스
        self._companion:    QWidget | None   = None   # 글꼴 선택 바 (companion)
        self.setStyleSheet(self._STYLE_NORMAL)

    def set_warning(self, on: bool):
        self.setStyleSheet(self._STYLE_WARN if on else self._STYLE_NORMAL)
        tip = ('⚠ 이 PDF의 글자가 깨져 추출됐습니다.\n'
               '텍스트를 직접 다시 입력 후 Enter로 확정하세요.\n'
               'Esc = 취소 (원본 유지)') if on else 'Enter=확정  Esc=취소'
        self.setToolTip(tip)

    def _hide_all(self):
        self.hide()
        if self._companion:
            self._companion.hide()

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Escape:
            self._committed = False
            self._hide_all()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._committed = True
            # 부모 view의 commit 핸들러 직접 호출
            pv = self.parentWidget()
            while pv and not hasattr(pv, '_on_inline_committed'):
                pv = pv.parentWidget()
            if pv:
                pv._on_inline_committed(self.text())
            self._hide_all()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        # 포커스 이탈 = 취소 (실수로 적용되는 것을 방지)
        self._committed = False
        self._hide_all()
        super().focusOutEvent(event)


# 렌더링 품질 줌 (fitz → QImage). 뷰 줌과 별개.
# 화면 표시는 QGraphicsView 트랜스폼으로 처리 → 어노테이션 좌표 변환은 이 값 사용.
_BASE_RENDER_ZOOM = 2.0
_HQ_IDLE_DELAY_MS = 180
_SCROLL_PREFETCH_BUFFER = 4   # 뷰포트 위아래 미리 렌더링할 페이지 수


class _ScrollRenderWorker(QThread):
    """세로 스크롤 모드 백그라운드 페이지 렌더링 워커.

    별도 fitz.Document 인스턴스를 열어 메인 스레드와 독립적으로 렌더링한다.
    우선순위 큐: prioritize() 호출로 보이는 페이지를 앞으로 당긴다.
    """
    page_ready = Signal(int, QImage)

    def __init__(self, doc_path: str, zoom: float, parent=None):
        super().__init__(parent)
        self._doc_path = doc_path
        self._zoom = zoom
        self._queue: list[int] = []
        self._rendered: set[int] = set()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop_flag = False

    def set_window(self, pages: list[int]):
        """큐를 지정된 페이지들로만 교체 (이미 렌더링 완료된 것 제외)."""
        with self._lock:
            self._queue = [p for p in pages if p not in self._rendered]
        self._wake.set()

    def stop(self):
        self._stop_flag = True
        self._wake.set()

    def run(self):
        try:
            doc = fitz.open(self._doc_path)
        except Exception:
            return
        try:
            while not self._stop_flag:
                self._wake.wait()
                self._wake.clear()
                while not self._stop_flag:
                    with self._lock:
                        if not self._queue:
                            break
                        idx = self._queue.pop(0)
                        if idx in self._rendered:
                            continue
                    try:
                        page = doc[idx]
                        mat = fitz.Matrix(self._zoom, self._zoom)
                        pix = page.get_pixmap(matrix=mat, alpha=False)
                        img = QImage(
                            bytes(pix.samples), pix.width, pix.height,
                            pix.stride, QImage.Format.Format_RGB888
                        ).copy()
                        del pix
                        with self._lock:
                            self._rendered.add(idx)
                        self.page_ready.emit(idx, img)
                    except Exception:
                        pass
        finally:
            doc.close()



_HQ_RENDER_MIN_ZOOM = 3.0
_HQ_RENDER_MAX_ZOOM = 10.0          # 확대해도 항상 벡터 품질에 가깝게
_HQ_RENDER_MAX_PIXELS = 25_000_000  # A4 기준 ≈7.1× 렌더 허용 (~75 MB/page)



def _make_line_path(x1: float, y1: float, x2: float, y2: float,
                    width: float,
                    line_end_start: int = 0,
                    line_end_end: int = 0) -> QPainterPath:
    import math as _math

    path = QPainterPath()
    path.moveTo(x1, y1)
    path.lineTo(x2, y2)

    def _add_head(ax: float, ay: float, bx: float, by: float, line_end: int):
        if line_end not in (
            fitz.PDF_ANNOT_LE_OPEN_ARROW,
            fitz.PDF_ANNOT_LE_CLOSED_ARROW,
        ):
            return
        dx, dy = bx - ax, by - ay
        length = _math.hypot(dx, dy)
        if length <= 1e-3:
            return
        arrow_len = max(14.0, width * 6.5)
        angle = 0.48
        ux, uy = dx / length, dy / length
        hx1 = bx - arrow_len * (ux * _math.cos(angle) - uy * _math.sin(angle))
        hy1 = by - arrow_len * (uy * _math.cos(angle) + ux * _math.sin(angle))
        hx2 = bx - arrow_len * (ux * _math.cos(angle) + uy * _math.sin(angle))
        hy2 = by - arrow_len * (uy * _math.cos(angle) - ux * _math.sin(angle))
        path.moveTo(hx1, hy1)
        path.lineTo(bx, by)
        path.lineTo(hx2, hy2)
        if line_end == fitz.PDF_ANNOT_LE_CLOSED_ARROW:
            path.closeSubpath()

    _add_head(x2, y2, x1, y1, line_end_start)
    _add_head(x1, y1, x2, y2, line_end_end)
    return path

def _make_pending_item(pa, offset: QPointF, zoom: float):
    """PendingAnnotation → QGraphicsItem (씬 좌표계).
    offset: 해당 페이지의 씬 내 좌상단 위치."""
    from PySide6.QtGui import QPainterPath, QPen, QBrush
    from PySide6.QtWidgets import (QGraphicsRectItem, QGraphicsEllipseItem,
                                   QGraphicsPathItem, QGraphicsLineItem,
                                   QGraphicsPixmapItem)

    ox, oy = offset.x(), offset.y()

    def qc(c, alpha=255):
        if c is None:
            return QColor(0, 0, 0, 0)
        return QColor(int(c[0]*255), int(c[1]*255), int(c[2]*255), alpha)

    at = pa.annot_type

    if at == 'rect':
        r    = pa.fitz_rect
        item = QGraphicsRectItem(r.x0*zoom+ox, r.y0*zoom+oy,
                                 r.width*zoom,  r.height*zoom)
        alpha = int(pa.opacity * 255)
        pen = QPen(qc(pa.stroke_color, alpha), max(0.5, pa.border_width))
        if pa.dashes:
            pen.setDashPattern([float(v) for v in pa.dashes])
        item.setPen(pen)
        item.setBrush(QBrush(qc(pa.fill_color, alpha) if pa.fill_color
                             else QColor(0, 0, 0, 0)))
        return item

    elif at == 'ink':
        path = QPainterPath()
        for stroke in (pa.points or []):
            if not stroke:
                continue
            path.moveTo(stroke[0][0]*zoom+ox, stroke[0][1]*zoom+oy)
            for x, y in stroke[1:]:
                path.lineTo(x*zoom+ox, y*zoom+oy)
        item = QGraphicsPathItem()
        item.setPath(path)
        pen = QPen(qc(pa.stroke_color), max(1, pa.border_width))
        if pa.dashes:
            pen.setDashPattern([float(v) for v in pa.dashes])
        item.setPen(pen)
        item.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        return item

    elif at == 'circle':
        r    = pa.fitz_rect
        item = QGraphicsEllipseItem(r.x0*zoom+ox, r.y0*zoom+oy,
                                    r.width*zoom,  r.height*zoom)
        pen = QPen(qc(pa.stroke_color), max(1, pa.border_width))
        if pa.dashes:
            pen.setDashPattern([float(v) for v in pa.dashes])
        item.setPen(pen)
        item.setBrush(QBrush(qc(pa.fill_color) if pa.fill_color
                             else QColor(0, 0, 0, 0)))
        return item

    elif at == 'line':
        from PySide6.QtWidgets import QGraphicsItemGroup
        import math as _math

        def _head_geometry(ax, ay, bx, by, width):
            dx, dy = bx - ax, by - ay
            length = _math.hypot(dx, dy)
            if length <= 1e-3:
                return None
            arrow_len = max(12.0, min(28.0, width * 3.8))
            angle = 0.46
            ux, uy = dx / length, dy / length
            hx1 = bx - arrow_len * (ux * _math.cos(angle) - uy * _math.sin(angle))
            hy1 = by - arrow_len * (uy * _math.cos(angle) + ux * _math.sin(angle))
            hx2 = bx - arrow_len * (ux * _math.cos(angle) + uy * _math.sin(angle))
            hy2 = by - arrow_len * (uy * _math.cos(angle) - ux * _math.sin(angle))
            return (hx1, hy1), (hx2, hy2), ((hx1 + hx2) / 2.0, (hy1 + hy2) / 2.0)

        def _head_path(ax, ay, bx, by, width, closed):
            geom = _head_geometry(ax, ay, bx, by, width)
            if geom is None:
                return QPainterPath()
            (hx1, hy1), (hx2, hy2), _ = geom
            path = QPainterPath()
            path.moveTo(hx1, hy1)
            path.lineTo(bx, by)
            path.lineTo(hx2, hy2)
            if closed:
                path.closeSubpath()
            return path

        x1, y1 = pa.p1.x*zoom+ox, pa.p1.y*zoom+oy
        x2, y2 = pa.p2.x*zoom+ox, pa.p2.y*zoom+oy
        w = max(1, pa.border_width)
        shaft_pen = QPen(qc(pa.stroke_color), w)
        if pa.dashes:
            shaft_pen.setDashPattern([float(v) for v in pa.dashes])
        if pa.line_end_end or pa.line_end_start:
            group = QGraphicsItemGroup()
            shaft_x2, shaft_y2 = x2, y2
            if pa.line_end_end:
                geom = _head_geometry(x1, y1, x2, y2, w)
                if geom is not None:
                    _, _, (shaft_x2, shaft_y2) = geom
            shaft = QGraphicsLineItem(x1, y1, shaft_x2, shaft_y2)
            shaft.setPen(shaft_pen)
            group.addToGroup(shaft)
            head_pen = QPen(qc(pa.stroke_color), w)
            head_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            if pa.line_end_end:
                closed = pa.line_end_end == fitz.PDF_ANNOT_LE_CLOSED_ARROW
                head = QGraphicsPathItem(_head_path(x1, y1, x2, y2, w, closed))
                head.setPen(head_pen)
                if closed and pa.fill_color:
                    head.setBrush(QBrush(qc(pa.fill_color)))
                else:
                    head.setBrush(QBrush(Qt.BrushStyle.NoBrush))
                group.addToGroup(head)
            if pa.line_end_start:
                closed = pa.line_end_start == fitz.PDF_ANNOT_LE_CLOSED_ARROW
                head = QGraphicsPathItem(_head_path(x2, y2, x1, y1, w, closed))
                head.setPen(head_pen)
                if closed and pa.fill_color:
                    head.setBrush(QBrush(qc(pa.fill_color)))
                else:
                    head.setBrush(QBrush(Qt.BrushStyle.NoBrush))
                group.addToGroup(head)
            item = group
        else:
            item = QGraphicsLineItem(x1, y1, x2, y2)
            item.setPen(shaft_pen)
        return item

    elif at == 'polygon':
        path = QPainterPath()
        for poly in (pa.points or []):
            if not poly:
                continue
            x0, y0 = poly[0]
            path.moveTo(x0*zoom+ox, y0*zoom+oy)
            for x, y in poly[1:]:
                path.lineTo(x*zoom+ox, y*zoom+oy)
            path.closeSubpath()
        item = QGraphicsPathItem()
        item.setPath(path)
        pen = QPen(qc(pa.stroke_color), max(1, pa.border_width))
        if pa.dashes:
            pen.setDashPattern([float(v) for v in pa.dashes])
        item.setPen(pen)
        item.setBrush(QBrush(qc(pa.fill_color) if pa.fill_color
                             else QColor(0, 0, 0, 0)))
        if pa.opacity < 0.99:
            item.setOpacity(pa.opacity)
        return item

    elif at == 'freetext':
        from PySide6.QtWidgets import QGraphicsItemGroup, QGraphicsTextItem
        from PySide6.QtGui import QFont as _QFont
        r  = pa.fitz_rect
        x, y, w, h = r.x0*zoom+ox, r.y0*zoom+oy, r.width*zoom, r.height*zoom
        group = QGraphicsItemGroup()
        bg = QGraphicsRectItem(x, y, w, h)
        bg.setPen(QPen(QColor('#1a7fc1'), 1.5, Qt.PenStyle.DashLine))
        bg.setBrush(QBrush(QColor(255, 255, 200, 180)))
        group.addToGroup(bg)
        if pa.text:
            txt = QGraphicsTextItem(pa.text)
            _ko = any(0xAC00 <= ord(c) <= 0xD7A3 for c in pa.text)
            f = _QFont('Malgun Gothic' if _ko else '')
            f.setPixelSize(max(8, int(pa.fontsize * zoom)))
            txt.setFont(f)
            tc = pa.text_color or (0.0, 0.0, 0.0)
            txt.setDefaultTextColor(QColor(int(tc[0]*255), int(tc[1]*255), int(tc[2]*255)))
            txt.setPos(x + 3, y + 1)
            txt.setTextWidth(max(1, w - 6))
            group.addToGroup(txt)
        rot_deg = getattr(pa, 'rotation_deg', 0.0)
        if rot_deg != 0.0:
            group.setTransformOriginPoint(x + w / 2, y + h / 2)
            group.setRotation(rot_deg)
        return group

    elif at == 'text':   # 스티키 메모
        from PySide6.QtWidgets import QGraphicsItemGroup, QGraphicsTextItem
        from PySide6.QtGui import QFont as _QFont
        r  = pa.fitz_rect
        # 메모 내용을 보여주는 읽기 쉬운 미리보기 (실제 PDF 어노테이션은 20×20 아이콘)
        legacy_note = getattr(pa, 'tool_name', '') == 'note' and r.width * zoom <= 90.0 and r.height * zoom <= 90.0
        preview_w = 200.0 if legacy_note else max(80.0, r.width * zoom)
        preview_h = 78.0 if legacy_note else max(48.0, r.height * zoom)
        x, y = r.x0*zoom+ox, r.y0*zoom+oy
        group = QGraphicsItemGroup()
        bg = QGraphicsRectItem(x, y, preview_w, preview_h)
        bg.setPen(QPen(QColor('#ffa000'), 1.5, Qt.PenStyle.DashLine))
        bg.setBrush(QBrush(QColor(255, 250, 200, 200)))
        group.addToGroup(bg)
        if pa.text:
            header = QGraphicsTextItem('📌 메모')
            hf = _QFont('Malgun Gothic')
            hf.setPixelSize(16)
            hf.setBold(True)
            header.setFont(hf)
            header.setDefaultTextColor(QColor('#e65100'))
            header.setPos(x + 4, y + 2)
            group.addToGroup(header)
            body = QGraphicsTextItem(pa.text)
            _ko = any(0xAC00 <= ord(c) <= 0xD7A3 for c in pa.text)
            bf = _QFont('Malgun Gothic' if _ko else '')
            bf.setPixelSize(15)
            body.setFont(bf)
            body.setPos(x + 6, y + 22)
            body.setTextWidth(max(1, preview_w - 8))
            group.addToGroup(body)
        rot_deg = getattr(pa, 'rotation_deg', 0.0)
        if rot_deg != 0.0:
            group.setTransformOriginPoint(x + preview_w / 2, y + preview_h / 2)
            group.setRotation(rot_deg)
        return group

    elif at == 'stamp':
        from PySide6.QtWidgets import QGraphicsItemGroup, QGraphicsTextItem
        from PySide6.QtGui import QFont as _QFont
        from tools.stamp_tool import STAMP_NAMES, format_stamp_label
        r = pa.fitz_rect
        x, y, w, h = r.x0*zoom+ox, r.y0*zoom+oy, r.width*zoom, r.height*zoom
        group = QGraphicsItemGroup()
        bg = QGraphicsRectItem(x, y, w, h)
        bg.setPen(QPen(QColor('#cc3300'), 2.0))
        bg.setBrush(QBrush(QColor(255, 220, 220, 140)))
        group.addToGroup(bg)
        label = STAMP_NAMES[pa.stamp_index] if 0 <= pa.stamp_index < len(STAMP_NAMES) else 'STAMP'
        txt = QGraphicsTextItem(format_stamp_label(label).upper())
        f = _QFont('Malgun Gothic')
        f.setBold(True)
        f.setPixelSize(max(9, int(min(h * 0.45, 18 * zoom))))
        txt.setFont(f)
        txt.setDefaultTextColor(QColor('#cc3300'))
        txt.setTextWidth(max(1, w - 8))
        text_option = txt.document().defaultTextOption()
        text_option.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        txt.document().setDefaultTextOption(text_option)
        txt.setPos(x + 4, y + max(0, (h - txt.boundingRect().height()) / 2 - 2))
        group.addToGroup(txt)
        return group

    elif at == 'direct_text':
        from PySide6.QtWidgets import QGraphicsItemGroup, QGraphicsTextItem
        from PySide6.QtGui import QFont as _QFont
        r  = pa.fitz_rect
        x, y, w, h = r.x0*zoom+ox, r.y0*zoom+oy, r.width*zoom, r.height*zoom
        group = QGraphicsItemGroup()
        bg = QGraphicsRectItem(x, y, w, h)
        bg.setPen(QPen(QColor('#1a7fc1'), 1.5, Qt.PenStyle.DashLine))
        bg.setBrush(QBrush(QColor(255, 255, 200, 180)))
        group.addToGroup(bg)
        if pa.text:
            txt = QGraphicsTextItem(pa.text)
            _ko = any(0xAC00 <= ord(c) <= 0xD7A3 for c in pa.text)
            f = _QFont('Malgun Gothic' if _ko else '')
            f.setPixelSize(max(8, int(pa.fontsize * zoom)))
            txt.setFont(f)
            tc = pa.text_color or (0.0, 0.0, 0.0)
            txt.setDefaultTextColor(QColor(int(tc[0]*255), int(tc[1]*255), int(tc[2]*255)))
            txt.setPos(x + 3, y + 1)
            txt.setTextWidth(max(1, w - 6))
            group.addToGroup(txt)
        rot_deg = getattr(pa, 'rotation_deg', 0.0)
        if rot_deg != 0.0:
            group.setTransformOriginPoint(x + w / 2, y + h / 2)
            group.setRotation(rot_deg)
        return group

    elif at == 'ink_outlined':
        from PySide6.QtWidgets import QGraphicsItemGroup
        # 각 polygon을 채워진 닫힌 경로로 렌더링 (유선형 몸체 + 삼각 화살촉)
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)  # 겹침 영역도 빈틈 없이 채우기
        for poly in (pa.points or []):
            if not poly:
                continue
            path.moveTo(poly[0][0]*zoom+ox, poly[0][1]*zoom+oy)
            for x, y in poly[1:]:
                path.lineTo(x*zoom+ox, y*zoom+oy)
            path.closeSubpath()
        item = QGraphicsPathItem()
        item.setPath(path)
        color = qc(pa.stroke_color)
        item.setPen(QPen(color, 0.3))
        item.setBrush(QBrush(color))
        return item

    elif at == 'image_bytes':
        r = pa.fitz_rect
        image_bytes = getattr(pa, '_image_bytes', None)
        if image_bytes:
            try:
                pxm = QPixmap()
                pxm.loadFromData(image_bytes, 'PNG')
                if not pxm.isNull():
                    pxm = pxm.scaled(
                        max(1, int(r.width*zoom)), max(1, int(r.height*zoom)),
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)
                    it2 = QGraphicsPixmapItem(pxm)
                    it2.setPos(r.x0*zoom+ox, r.y0*zoom+oy)
                    return it2
            except Exception:
                pass
        item = QGraphicsRectItem(r.x0*zoom+ox, r.y0*zoom+oy,
                                 r.width*zoom,  r.height*zoom)
        item.setPen(QPen(QColor(65, 105, 225), 1.5, Qt.PenStyle.DashLine))
        item.setBrush(QBrush(QColor(90, 140, 255, 45)))
        return item

    elif at == 'image':
        r   = pa.fitz_rect
        rot = getattr(pa, 'rotation_deg', 0.0)
        if pa.image_path:
            try:
                pxm = QPixmap(pa.image_path)
                if not pxm.isNull():
                    pw = max(1, int(r.width  * zoom))
                    ph = max(1, int(r.height * zoom))
                    pxm = pxm.scaled(pw, ph,
                                     Qt.AspectRatioMode.IgnoreAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
                    it2 = QGraphicsPixmapItem(pxm)
                    if rot != 0.0:
                        it2.setTransformOriginPoint(pw / 2.0, ph / 2.0)
                        it2.setRotation(rot)
                    it2.setPos(r.x0 * zoom + ox, r.y0 * zoom + oy)
                    return it2
            except Exception:
                pass
        # 폴백: 점선 사각형
        item = QGraphicsRectItem(r.x0*zoom+ox, r.y0*zoom+oy,
                                 r.width*zoom,  r.height*zoom)
        item.setPen(QPen(QColor(100, 100, 255), 2, Qt.PenStyle.DashLine))
        return item

    return None


class PdfCanvasView(QGraphicsView):
    page_changed            = Signal(int)
    pending_count_changed   = Signal(int)   # 미확정 어노테이션 개수 변경
    annot_committed         = Signal()      # 어노테이션 자동 커밋 완료
    # 우클릭 컨텍스트 메뉴 요청: (씬 좌표, 화면 좌표)
    context_menu_requested  = Signal(object, object)
    # 영역 캡처 완료
    region_captured         = Signal(QPixmap)

    def __init__(self, doc, renderer, parent=None):
        super().__init__(parent)
        self._doc      = doc
        self._renderer = renderer
        self._zoom     = 1.0        # 뷰 표시 배율 (1.0 = BASE_RENDER_ZOOM 원본 크기)
        self._cur_page = 0
        self._tool: BaseTool = SelectTool()
        self._page_item: QGraphicsPixmapItem | None = None
        self._page_item_r: QGraphicsPixmapItem | None = None  # 우측 (양면)
        self._double_mode = False
        self._right_page: int = 0   # 양면 모드의 오른쪽 페이지 (-1 = 빈 페이지)
        self._scroll_mode = False
        self._segment_mode = False
        self._segment_count = 1
        self._segment_index = 0
        self._inline_ed: _InlineEdit | None = None   # 인라인 텍스트 에디터
        # ── 영역 캡처 모드 ─────────────────────────────────────
        self._region_capture_mode = False
        self._region_rb_start: QPoint | None = None  # 뷰포트 좌표
        self._region_rubber_band = None              # QRubberBand (지연 생성)
        self._pending    = PendingLayer()            # 미확정 어노테이션 레이어
        self._page_offsets: dict[int, QPointF] = {} # 씬 내 각 페이지 좌상단 위치
        self._page_render_scale: dict[int, float] = {}  # 페이지별 렌더 스케일 보정
        self._search_hit_items: list = []           # 검색 결과 하이라이트 아이템

        scene = PdfCanvasScene(self)
        self.setScene(scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(
            QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(
            QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        # 배경색을 팔레트에서 읽어 명시적으로 설정 (마스크 색상과 일치시킴)
        from PySide6.QtGui import QPalette, QBrush as _QBrush
        _bg = self.palette().color(QPalette.ColorRole.Window)
        self._default_bg = _bg
        self._book_bg = QColor('#e7dcc5')
        self._book_texture_strength = 18
        self.setBackgroundBrush(_QBrush(_bg))

        # 키보드 이벤트를 받기 위해 강한 포커스 정책 설정
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # 마우스 추적 활성화 (버튼 미클릭 상태에서도 hover 이벤트 발생)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

        # 인라인 텍스트 에디터 (뷰포트 자식 위젯, 처음엔 숨김)
        self._inline_ed = _InlineEdit(self.viewport())
        self._inline_ed.hide()

        # 글꼴 선택 바 (인라인 에디터 위에 표시)
        self._inline_font_bar = self._make_inline_font_bar()
        self._inline_font_bar.hide()
        self._inline_ed._companion = self._inline_font_bar

        # 롤오버 사전
        self._dict_popup: object | None = None
        self._dict_hover_pos: QPointF | None = None
        self._dict_hover_gpos: QPoint | None = None
        self._dict_last_word: str = ''
        self._dict_drag_anchor: QPointF | None = None
        self._dict_selected_text: str = ''
        self._dict_timer = QTimer(self)
        self._dict_timer.setSingleShot(True)
        self._dict_timer.timeout.connect(self._on_dict_hover)
        self._hq_timer = QTimer(self)
        self._hq_timer.setSingleShot(True)
        self._hq_timer.timeout.connect(self._refresh_visible_page_quality)
        self._hq_text_page_cache: dict[int, bool] = {}
        self._scroll_page_items: dict[int, QGraphicsPixmapItem] = {}
        self._suppress_scroll_tracking = False
        # 스크롤 위치 변경 시 HQ 타이머 재시작 (정지 후 선명하게)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll_bar_moved)
        self.horizontalScrollBar().valueChanged.connect(self._on_scroll_bar_moved)
        self._settings = None
        self._book_mode_visual = False
        self._book_display_crop_norm: tuple[float, float, float, float] | None = None
        self._book_anim_group = None
        self._book_anim_overlay = None
        self._book_page_clips: dict[int, fitz.Rect | None] = {}  # 페이지별 자동 감지 마진 크롭

        # 세로 스크롤 백그라운드 렌더 워커 + 배치 업데이트
        self._scroll_worker: _ScrollRenderWorker | None = None
        self._scroll_pending_updates: dict[int, QImage] = {}
        self._scroll_batch_timer = QTimer(self)
        self._scroll_batch_timer.setInterval(40)   # ~25fps 배치 플러시
        self._scroll_batch_timer.timeout.connect(self._flush_scroll_page_updates)
        # 스크롤 멈춘 후 200ms 뒤에 윈도우 갱신 (디바운스)
        self._scroll_window_timer = QTimer(self)
        self._scroll_window_timer.setSingleShot(True)
        self._scroll_window_timer.setInterval(200)
        self._scroll_window_timer.timeout.connect(self._prioritize_visible_scroll_pages)

        # 줌 HUD (책보기/분할보기 몰입 모드에서 우하단에 표시)
        self._zoom_hud = self._make_zoom_hud()
        self._zoom_hud.hide()
        # HUD 자동 숨김 타이머 (4초 후 숨김)
        self._hud_hide_timer = QTimer(self)
        self._hud_hide_timer.setSingleShot(True)
        self._hud_hide_timer.setInterval(4000)
        self._hud_hide_timer.timeout.connect(lambda: self._zoom_hud.hide())

        # 초기 도구 활성화
        self._tool.activate(self)

    def set_settings(self, settings) -> None:
        self._settings = settings
        self._book_bg = QColor(getattr(settings, 'book_bg_color', '#e7dcc5'))
        self._book_texture_strength = int(getattr(settings, 'book_texture_strength', 18))
        if self._dict_popup is not None and hasattr(self._dict_popup, '_settings'):
            self._dict_popup._settings = settings
            if hasattr(self._dict_popup, '_apply_settings_font'):
                self._dict_popup._apply_settings_font()
        if self._book_mode_visual:
            from PySide6.QtGui import QBrush as _QBrush
            self.setBackgroundBrush(_QBrush(self._book_bg))
            if self._doc.is_open:
                self.refresh_page()


    # ── 글꼴 선택 바 생성 ────────────────────────────────────────────
    # ── 줌 HUD ──────────────────────────────────────────────────────
    def _make_zoom_hud(self) -> QWidget:
        """우하단 반투명 줌 컨트롤 위젯 생성."""
        hud = QWidget(self.viewport())
        hud.setObjectName('zoom_hud')
        hud.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        hud.setStyleSheet("""
            QWidget#zoom_hud {
                background: rgba(18, 18, 18, 215);
                border-radius: 26px;
                border: 1px solid rgba(255, 255, 255, 14);
            }
            QToolButton {
                background: transparent;
                color: rgba(255, 255, 255, 230);
                font-size: 22px;
                font-weight: 300;
                border: none;
                padding: 0 14px;
                min-width: 42px;
                min-height: 48px;
            }
            QToolButton:hover {
                background: rgba(255, 255, 255, 28);
                border-radius: 22px;
            }
            QToolButton:pressed {
                background: rgba(255, 255, 255, 50);
            }
            QLabel#zoom_label {
                color: rgba(255, 255, 255, 210);
                font-size: 15px;
                font-weight: 600;
                min-width: 60px;
                padding: 0 10px;
                border-left:  1px solid rgba(255, 255, 255, 20);
                border-right: 1px solid rgba(255, 255, 255, 20);
            }
        """)
        layout = QHBoxLayout(hud)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(0)

        btn_out = QToolButton()
        btn_out.setText('−')
        btn_out.setToolTip('축소 (−)')
        btn_out.clicked.connect(lambda: self._zoom_step(-1))

        self._zoom_hud_label = QLabel('100%')
        self._zoom_hud_label.setObjectName('zoom_label')
        self._zoom_hud_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._zoom_hud_label.setToolTip('클릭: 화면에 맞춤')
        self._zoom_hud_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self._zoom_hud_label.mousePressEvent = lambda e: self.fit_width()

        btn_in = QToolButton()
        btn_in.setText('+')
        btn_in.setToolTip('확대 (+)')
        btn_in.clicked.connect(lambda: self._zoom_step(1))

        layout.addWidget(btn_out)
        layout.addWidget(self._zoom_hud_label)
        layout.addWidget(btn_in)

        hud.adjustSize()
        return hud

    def _show_hud_timed(self):
        """HUD를 표시하고 자동 숨김 타이머를 재시작한다."""
        if not self._book_mode_visual:
            return
        if not self._zoom_hud.isVisible():
            self._zoom_hud.show()
            self._zoom_hud.raise_()
        self._hud_hide_timer.start()

    def _zoom_step(self, direction: int):
        """HUD/단축키용 줌 단계 변경."""
        self._show_hud_timed()
        factor = 1.20 if direction > 0 else 1 / 1.20

        if self._book_mode_visual and self._page_item is not None:
            # 책보기: 페이지 스프레드가 화면을 꽉 채우는 줌을 최대치로 제한 후 중앙 정렬
            page_bounds = self._page_item.mapRectToScene(self._page_item.boundingRect())
            if self._page_item_r is not None:
                page_bounds = page_bounds.united(
                    self._page_item_r.mapRectToScene(self._page_item_r.boundingRect()))
            pw, ph = max(1.0, page_bounds.width()), max(1.0, page_bounds.height())
            vw = max(1, self.viewport().width() - 4)
            vh = max(1, self.viewport().height() - 4)
            max_zoom = min(vw / pw, vh / ph)          # 이보다 크면 스프레드가 화면 밖으로 나감
            new_zoom = max(0.05, min(max_zoom, self._zoom * factor))
            self._zoom = new_zoom
            self._apply_transform()
            self.centerOn(page_bounds.center())
            self._schedule_hq_refresh()
            return

        # 일반 모드: 현재 뷰포트 중심을 기준으로 줌
        vp_center = self.viewport().rect().center()
        scene_center = self.mapToScene(vp_center)
        new_zoom = max(0.05, min(10.0, self._zoom * factor))
        self._zoom = new_zoom
        self._apply_transform()
        self.centerOn(scene_center)
        self._schedule_hq_refresh()

    def _reposition_zoom_hud(self):
        """뷰포트 크기에 맞춰 HUD 위치를 우하단으로 조정."""
        if not hasattr(self, '_zoom_hud'):
            return
        hud = self._zoom_hud
        hud.adjustSize()
        vp = self.viewport()
        margin = 16
        hud.move(vp.width() - hud.width() - margin,
                 vp.height() - hud.height() - margin)

    def _update_zoom_hud_label(self):
        """현재 줌 배율을 HUD 라벨에 반영."""
        if hasattr(self, '_zoom_hud_label'):
            self._zoom_hud_label.setText(f'{int(self._zoom * 100)}%')

    def set_book_view_enabled(self, enabled: bool):
        self._book_mode_visual = bool(enabled)
        from PySide6.QtGui import QBrush as _QBrush
        self.setBackgroundBrush(_QBrush(self._book_bg if enabled else self._default_bg))
        if self.scene() is not None:
            self.viewport().update()
        if enabled:
            self._book_page_clips.clear()   # 진입 시 캐시 초기화 (패딩 설정 반영)
            self._zoom_hud.show()
            self._zoom_hud.raise_()
            QTimer.singleShot(0, self._reposition_zoom_hud)
            self._hud_hide_timer.start()    # 4초 후 자동 숨김
        else:
            self._zoom_hud.hide()
            self._book_page_clips.clear()   # 책보기 종료 시 마진 캐시 초기화

    def set_book_display_crop(self, norm_rect: tuple[float, float, float, float] | None):
        self._book_display_crop_norm = norm_rect
        if self._doc.is_open and self._book_mode_visual:
            self.refresh_page()

    def _book_display_clip_for_page(self, index: int) -> fitz.Rect | None:
        if not self._book_display_crop_norm:
            return None
        try:
            page_rect = self._doc.fitz_page(index).rect
        except Exception:
            return None
        x0n, y0n, x1n, y1n = self._book_display_crop_norm
        x0 = page_rect.x0 + page_rect.width * x0n
        y0 = page_rect.y0 + page_rect.height * y0n
        x1 = page_rect.x0 + page_rect.width * x1n
        y1 = page_rect.y0 + page_rect.height * y1n
        x0 = min(max(x0, page_rect.x0), page_rect.x1)
        x1 = min(max(x1, page_rect.x0), page_rect.x1)
        y0 = min(max(y0, page_rect.y0), page_rect.y1)
        y1 = min(max(y1, page_rect.y0), page_rect.y1)
        if x1 - x0 < 10 or y1 - y0 < 10:
            return None
        return fitz.Rect(x0, y0, x1, y1)

    def _tighten_book_display_clip(self, index: int, clip: fitz.Rect) -> fitz.Rect:
        try:
            page = self._doc.fitz_page(index)
            words = page.get_text('words')
            page_rect = page.rect
        except Exception:
            return clip

        all_boxes: list[tuple[float, float, float, float]] = []
        core_boxes: list[tuple[float, float, float, float]] = []
        top_band = clip.y0 + clip.height * 0.18
        bottom_band = clip.y1 - clip.height * 0.10
        for word in words:
            try:
                wx0, wy0, wx1, wy1, token = word[:5]
            except Exception:
                continue
            token = str(token).strip()
            if not token:
                continue
            if wx1 <= clip.x0 or wx0 >= clip.x1 or wy1 <= clip.y0 or wy0 >= clip.y1:
                continue
            box = (float(wx0), float(wy0), float(wx1), float(wy1))
            all_boxes.append(box)
            width = float(wx1) - float(wx0)
            in_header_footer = float(wy0) <= top_band or float(wy1) >= bottom_band
            if in_header_footer and width < clip.width * 0.55:
                continue
            core_boxes.append(box)

        boxes = core_boxes if len(core_boxes) >= 12 else all_boxes
        if not boxes:
            return clip

        pad_x = page_rect.width * 0.012
        pad_top = page_rect.height * 0.008
        pad_bottom = page_rect.height * 0.014
        new_x0 = max(clip.x0, min(b[0] for b in boxes) - pad_x)
        new_y0 = max(clip.y0, min(b[1] for b in boxes) - pad_top)
        new_x1 = min(clip.x1, max(b[2] for b in boxes) + pad_x)
        new_y1 = min(clip.y1, max(b[3] for b in boxes) + pad_bottom)
        if new_x1 - new_x0 < 10 or new_y1 - new_y0 < 10:
            return clip
        return fitz.Rect(new_x0, new_y0, new_x1, new_y1)

    def _start_book_turn_animation(self, forward: bool = True):
        return
    # ── 책 마진 자동 감지 ─────────────────────────────────────────────
    def _detect_page_content_rect(self, index: int) -> 'fitz.Rect | None':
        """저해상도 픽셀 스캔으로 페이지 실제 콘텐츠 영역을 감지한다.

        ⚠ get_text() 를 절대 사용하지 않는다.
        일부 한글 CID 폰트 PDF 에서 page.get_text() 가 MuPDF 내부 상태를
        변경하여 이후 get_pixmap() 결과를 깨뜨리는 버그가 있기 때문이다.
        저해상도(zoom 0.12) 렌더링으로 비흰색 픽셀 범위를 구하면
        텍스트·이미지를 모두 포함하면서도 해당 버그를 완전히 회피한다.
        """
        try:
            page = self._doc.fitz_page(index)
            pr = page.rect

            # 아주 작은 해상도로만 렌더 — 속도/메모리 최소화
            ZOOM = 0.12
            mat = fitz.Matrix(ZOOM, ZOOM)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            w, h = pix.width, pix.height
            if w <= 0 or h <= 0:
                return None

            data   = bytes(pix.samples)   # RGB bytes (stride=w*3)
            stride = pix.stride           # 실제 stride (패딩 있을 수 있음)
            WHITE  = 245                  # 흰 배경 밝기 임계값

            top_px  = h;  bottom_px = -1
            left_px = w;  right_px  = -1

            for y in range(h):
                row = y * stride
                for x in range(w):
                    base = row + x * 3
                    if (data[base] < WHITE or
                            data[base + 1] < WHITE or
                            data[base + 2] < WHITE):
                        if y < top_px:    top_px    = y
                        if y > bottom_px: bottom_px = y
                        if x < left_px:   left_px   = x
                        if x > right_px:  right_px  = x

            del pix  # fitz Pixmap 즉시 해제

            if bottom_px < 0 or right_px < 0:   # 콘텐츠 없음
                return None

            # 픽셀 좌표 → PDF 좌표
            sx = pr.width  / w
            sy = pr.height / h
            PAD_X = 36.0   # 좌우 여유 패딩 (pt)
            PAD_Y = 28.0   # 상하 여유 패딩 (pt)
            x0 = max(pr.x0, pr.x0 + left_px   * sx - PAD_X)
            y0 = max(pr.y0, pr.y0 + top_px    * sy - PAD_Y)
            x1 = min(pr.x1, pr.x0 + right_px  * sx + PAD_X)
            y1 = min(pr.y1, pr.y0 + bottom_px * sy + PAD_Y)

            if x1 - x0 < 50 or y1 - y0 < 50:
                return None
            return fitz.Rect(x0, y0, x1, y1)
        except Exception:
            return None

    def _ensure_book_clips(self, *indices: int):
        """아직 감지 안 된 페이지의 마진 크롭을 캐시에 저장."""
        for idx in indices:
            if idx >= 0 and idx not in self._book_page_clips:
                self._book_page_clips[idx] = self._detect_page_content_rect(idx)

    def _effective_book_clip(self, index: int) -> 'fitz.Rect | None':
        """책보기 모드에서 index 페이지에 적용할 크롭 rect 반환."""
        if index in self._book_page_clips:
            return self._book_page_clips[index]
        return self._book_display_clip_for_page(index)

    def _crop_img_for_book(self, img: 'QImage', index: int,
                           render_zoom: float, clip: 'fitz.Rect') -> 'QImage':
        """QImage를 fitz 좌표 clip으로 잘라낸다. 실패 시 원본 반환."""
        try:
            page_rect = self._doc.fitz_page(index).rect
            px0 = max(0, int((clip.x0 - page_rect.x0) * render_zoom))
            py0 = max(0, int((clip.y0 - page_rect.y0) * render_zoom))
            pw  = max(1, min(int(clip.width  * render_zoom), img.width()  - px0))
            ph  = max(1, min(int(clip.height * render_zoom), img.height() - py0))
            return img.copy(px0, py0, pw, ph)
        except Exception:
            return img

    def _add_book_frame(self, rect: QRectF):
        frame = QGraphicsRectItem(rect)
        frame.setPen(QPen(QColor(118, 96, 72, 110), 1.4))
        frame.setBrush(Qt.BrushStyle.NoBrush)
        frame.setZValue(0.5)
        self.scene().addItem(frame)

        inner = QGraphicsRectItem(rect.adjusted(3.0, 3.0, -3.0, -3.0))
        inner.setPen(QPen(QColor(255, 250, 242, 95), 0.9))
        inner.setBrush(Qt.BrushStyle.NoBrush)
        inner.setZValue(0.51)
        self.scene().addItem(inner)

    def _add_book_spine(self, left_rect: QRectF, right_rect: QRectF):
        gutter_x = (left_rect.right() + right_rect.left()) / 2.0
        top = min(left_rect.top(), right_rect.top())
        height = max(left_rect.height(), right_rect.height())
        grad = QLinearGradient(gutter_x - 8, 0, gutter_x + 8, 0)
        grad.setColorAt(0.0, QColor(255, 255, 255, 0))
        grad.setColorAt(0.30, QColor(80, 60, 40, 28))
        grad.setColorAt(0.5, QColor(60, 45, 30, 95))
        grad.setColorAt(0.70, QColor(80, 60, 40, 28))
        grad.setColorAt(1.0, QColor(255, 255, 255, 0))
        spine = QGraphicsRectItem(gutter_x - 8, top - 8, 16, height + 16)
        spine.setPen(QPen(Qt.PenStyle.NoPen))
        spine.setBrush(QBrush(grad))
        spine.setZValue(0.4)
        self.scene().addItem(spine)

    def _add_book_texture(self, rect: QRectF):
        strength = max(0, min(40, int(self._book_texture_strength)))
        if strength <= 0:
            return
        base_alpha = 8 + int(strength * 0.8)
        gloss_hi = 10 + int(strength * 0.9)
        gloss_lo = max(4, int(strength * 0.35))
        edge_alpha = 8 + int(strength * 0.6)

        base = QGraphicsRectItem(rect)
        base.setPen(QPen(Qt.PenStyle.NoPen))
        base.setBrush(QColor(255, 250, 238, base_alpha))
        base.setZValue(0.15)
        self.scene().addItem(base)

        gloss = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        gloss.setColorAt(0.0, QColor(255, 255, 255, gloss_hi))
        gloss.setColorAt(0.45, QColor(255, 248, 232, gloss_lo))
        gloss.setColorAt(1.0, QColor(214, 196, 164, max(6, gloss_hi - 6)))
        gloss_item = QGraphicsRectItem(rect)
        gloss_item.setPen(QPen(Qt.PenStyle.NoPen))
        gloss_item.setBrush(QBrush(gloss))
        gloss_item.setZValue(0.16)
        self.scene().addItem(gloss_item)

        edge = QLinearGradient(rect.left(), 0, rect.right(), 0)
        edge.setColorAt(0.0, QColor(120, 92, 62, edge_alpha))
        edge.setColorAt(0.08, QColor(255, 255, 255, 0))
        edge.setColorAt(0.92, QColor(255, 255, 255, 0))
        edge.setColorAt(1.0, QColor(120, 92, 62, edge_alpha))
        edge_item = QGraphicsRectItem(rect)
        edge_item.setPen(QPen(Qt.PenStyle.NoPen))
        edge_item.setBrush(QBrush(edge))
        edge_item.setZValue(0.17)
        self.scene().addItem(edge_item)

    def _add_book_stack(self, rect: QRectF, side: str):
        layers = 10
        depth = 22
        for i in range(layers, 0, -1):
            offset = i * 3.5
            inset = i * 2.0
            taper = max(6.0, depth - i * 1.3)
            if side == 'right':
                poly = QPolygonF([
                    QPointF(rect.right() + offset, rect.top() + inset),
                    QPointF(rect.right() + offset + taper, rect.top() + inset + 3),
                    QPointF(rect.right() + offset + taper, rect.bottom() - inset - 3),
                    QPointF(rect.right() + offset, rect.bottom() - inset),
                ])
            else:
                poly = QPolygonF([
                    QPointF(rect.left() - offset, rect.top() + inset),
                    QPointF(rect.left() - offset - taper, rect.top() + inset + 3),
                    QPointF(rect.left() - offset - taper, rect.bottom() - inset - 3),
                    QPointF(rect.left() - offset, rect.bottom() - inset),
                ])
            sheet = QGraphicsPolygonItem(poly)
            alpha = max(18, 54 - i * 4)
            sheet.setPen(QPen(QColor(120, 96, 70, 26), 0.8))
            sheet.setBrush(QColor(246, 238, 220, alpha))
            sheet.setZValue(-0.10 - i * 0.01)
            self.scene().addItem(sheet)

    def _add_book_corner_details(self, rect: QRectF, side: str):
        outer_x = rect.left() if side == 'left' else rect.right()
        direction = -1 if side == 'left' else 1
        for vertical_name, y in (('top', rect.top()), ('bottom', rect.bottom())):
            for depth in range(3):
                edge = 12 + depth * 5
                drift = 8 + depth * 4
                if vertical_name == 'top':
                    poly = QPolygonF([
                        QPointF(outer_x, y + depth * 2.2),
                        QPointF(outer_x + direction * edge, y + depth * 1.5),
                        QPointF(outer_x + direction * drift, y + 18 + depth * 2.0),
                    ])
                else:
                    poly = QPolygonF([
                        QPointF(outer_x, y - depth * 2.2),
                        QPointF(outer_x + direction * edge, y - depth * 1.5),
                        QPointF(outer_x + direction * drift, y - 18 - depth * 2.0),
                    ])
                alpha = 80 - depth * 16
                flap = QGraphicsPolygonItem(poly)
                flap.setPen(QPen(QColor(126, 100, 72, 48), 0.8))
                flap.setBrush(QColor(250, 244, 230, alpha))
                flap.setZValue(0.33 - depth * 0.01)
                self.scene().addItem(flap)

            line_len = 26
            line_offset = 4
            if vertical_name == 'top':
                line = QGraphicsLineItem(
                    outer_x,
                    y + line_offset,
                    outer_x + direction * line_len,
                    y + 14,
                )
            else:
                line = QGraphicsLineItem(
                    outer_x,
                    y - line_offset,
                    outer_x + direction * line_len,
                    y - 14,
                )
            line.setPen(QPen(QColor(158, 126, 90, 72), 1.2))
            line.setZValue(0.36)
            self.scene().addItem(line)

    def _make_inline_font_bar(self) -> QWidget:
        bar = QWidget(self.viewport())
        bar.setStyleSheet(
            'QWidget { background: #eef2ff; border: 1px solid #9ab; '
            '          border-radius: 3px; }'
            'QLabel  { border: none; background: transparent; '
            '          font-size: 10px; color: #555; }'
            'QComboBox { border: 1px solid #9ab; border-radius: 2px; '
            '            background: white; font-size: 11px; padding: 0 4px; }')
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(5, 2, 5, 2)
        lay.setSpacing(5)
        lay.addWidget(QLabel('글꼴:'))
        cb = QComboBox()
        for name, *_ in _INLINE_FONT_OPTIONS:
            cb.addItem(name)
        cb.setFixedHeight(20)
        cb.currentIndexChanged.connect(self._on_inline_font_changed)
        lay.addWidget(cb)
        bar.setFixedHeight(28)
        bar._combo = cb   # type: ignore[attr-defined]
        return bar

    def _on_inline_font_changed(self, idx: int):
        """글꼴 선택 변경 → 에디터 미리보기 폰트 갱신."""
        ed = self._inline_ed
        ed.font_key = idx
        _, _, _, qt_family = _INLINE_FONT_OPTIONS[idx]
        from PySide6.QtGui import QFont
        f = QFont(qt_family)
        f.setPointSizeF(max(6.0, ed.fs * self._zoom))
        ed.setFont(f)

    # ── 접근자 ──────────────────────────────────────────────────────
    def doc(self):            return self._doc
    def renderer(self):       return self._renderer
    def pending_layer(self):  return self._pending

    def page_at_scene(self, scene_pos: QPointF) -> int:
        """씬 좌표가 속한 페이지 인덱스. 양면 모드에서 좌/우 페이지 자동 판별."""
        if not self._double_mode or self._right_page < 0:
            return self._cur_page
        right_off = self._page_offsets.get(self._right_page)
        if right_off is not None and scene_pos.x() >= right_off.x():
            return self._right_page
        return self._cur_page

    def page_offset(self, page_idx: int) -> QPointF:
        """페이지의 씬 내 좌상단 오프셋 (단일 모드 = (0,0))."""
        return self._page_offsets.get(page_idx, QPointF(0, 0))

    def rebuild_pending_item(self, pa: PendingAnnotation):
        if pa.page_index != self._cur_page:
            pa.remove_from_scene()
            return
        pa.remove_from_scene()
        offset = self._page_offsets.get(pa.page_index, QPointF(0, 0))
        item = _make_pending_item(pa, offset, _BASE_RENDER_ZOOM)
        if item is not None:
            item.setZValue(20)
            self.scene().addItem(item)
            pa.q_item = item

    def notify_pending_changed(self):
        """미확정 어노테이션 수가 변경됐음을 UI에 알린다."""
        self.pending_count_changed.emit(self._pending.count())

    def zoom(self) -> float:
        """어노테이션 좌표 변환용 렌더 줌 반환 (scene px / zoom = fitz pt)."""
        return _BASE_RENDER_ZOOM

    def display_zoom(self) -> float:
        """현재 표시 배율 (뷰 트랜스폼 기준)."""
        return self._zoom

    def current_page(self): return self._cur_page
    def is_double_mode(self) -> bool: return self._double_mode
    def is_scroll_mode(self) -> bool: return self._scroll_mode
    def is_segment_mode(self) -> bool: return self._segment_mode

    # ── 도구 교체 ────────────────────────────────────────────────────
    def set_tool(self, tool: BaseTool):
        self._tool.deactivate(self)
        self._tool = tool
        self._tool.activate(self)

    def current_tool(self) -> BaseTool:
        return self._tool

    def take_insert_pos(self):
        """현재 도구에 저장된 마커 위치를 꺼낸다 (없으면 None).
        컨텍스트 메뉴에서 메모/텍스트 삽입 위치로 사용."""
        if hasattr(self._tool, 'take_pos'):
            return self._tool.take_pos(self)
        return None

    # ── 뷰 트랜스폼 적용 ─────────────────────────────────────────────
    def _apply_transform(self):
        """현재 _zoom 값으로 QGraphicsView 트랜스폼 업데이트 (즉시, 재렌더 없음)."""
        t = QTransform()
        t.scale(self._zoom, self._zoom)
        self.setTransform(t)
        self._update_zoom_hud_label()

    # ── 페이지 표시 ──────────────────────────────────────────────────
    def show_page(self, index: int):
        if not self._doc.is_open:
            return
        index = max(0, min(index, self._doc.page_count() - 1))
        prev_page = self._cur_page
        if self._book_mode_visual and self._page_item is not None and index != prev_page:
            self._start_book_turn_animation(index > prev_page)
        self._stop_scroll_worker()
        self._cur_page = index
        self._double_mode = False
        self._scroll_mode = False
        self._segment_mode = False
        self._segment_count = 1
        self._segment_index = 0
        self._hq_text_page_cache.clear()
        self._render_single(index)
        self._schedule_hq_refresh()
        self.page_changed.emit(index)

    def show_double(self, left: int, right: int | None = None):
        if not self._doc.is_open:
            return
        n = self._doc.page_count()
        left = max(0, min(left, n - 1))
        right = min(right if right is not None else left + 1, n - 1)
        if left == right:
            right = -1
        self._stop_scroll_worker()
        self._right_page = right
        prev_page = self._cur_page
        if self._book_mode_visual and self._page_item is not None and left != prev_page:
            self._start_book_turn_animation(left > prev_page)
        self._cur_page = left
        self._double_mode = True
        self._scroll_mode = False
        self._segment_mode = False
        self._segment_count = 1
        self._segment_index = 0
        self._hq_text_page_cache.clear()
        # 책보기 표시 전에 표시용 이미지 캐시를 미리 채운다
        # (renderer 는 렌더링 전용 분리 fitz.Document 를 사용하므로
        #  get_text() 에 의한 CID 폰트 오염이 렌더링에 영향을 주지 않는다)
        self._renderer.get(left, _BASE_RENDER_ZOOM)
        if right >= 0:
            self._renderer.get(right, _BASE_RENDER_ZOOM)

        if self._book_mode_visual:
            self._ensure_book_clips(left, right)
            # 두 페이지 크기 동기화: 한쪽이 좁거나 짧아도 항상 같은 크기로 표시
            if right >= 0:
                clip_l = self._book_page_clips.get(left)
                clip_r = self._book_page_clips.get(right)
                if clip_l is not None and clip_r is not None:
                    # x·y 모두 union → 두 페이지가 같은 가로/세로 크기
                    x0 = min(clip_l.x0, clip_r.x0)
                    y0 = min(clip_l.y0, clip_r.y0)
                    x1 = max(clip_l.x1, clip_r.x1)
                    y1 = max(clip_l.y1, clip_r.y1)
                    merged = fitz.Rect(x0, y0, x1, y1)
                    self._book_page_clips[left]  = merged
                    self._book_page_clips[right] = merged
        self._render_double(left, right)
        if self._book_mode_visual:
            self._refresh_visible_page_quality()
        self._schedule_hq_refresh()
        self.page_changed.emit(left)

    def show_segment(self, index: int, segment_index: int = 0, segment_count: int = 2):
        if not self._doc.is_open:
            return
        index = max(0, min(index, self._doc.page_count() - 1))
        segment_count = max(1, int(segment_count))
        segment_index = max(0, min(segment_count - 1, int(segment_index)))
        self._cur_page = index
        self._double_mode = False
        self._scroll_mode = False
        self._segment_mode = True
        self._segment_count = segment_count
        self._segment_index = segment_index
        self._hq_text_page_cache.clear()
        self._render_segment(index, segment_index, segment_count)
        self._schedule_hq_refresh()
        self.page_changed.emit(index)

    def step_segment(self, forward: bool) -> bool:
        if not self._doc.is_open or not self._segment_mode:
            return False
        last = max(0, self._doc.page_count() - 1)
        if forward:
            if self._cur_page < last:
                self.show_segment(self._cur_page + 1, 0, self._segment_count)
                return True
            return False
        if self._cur_page > 0:
            self.show_segment(self._cur_page - 1, 0, self._segment_count)
            return True
        return False

    def goto_in_scroll(self, index: int):
        """스크롤 모드를 유지한 채 특정 페이지로 스크롤 이동한다.

        show_page() 는 _scroll_mode=False 로 강제 전환하므로 스크롤 모드에서는
        이 메서드를 사용해야 한다.
        """
        if not self._scroll_mode or not self._doc.is_open:
            return
        index = max(0, min(index, self._doc.page_count() - 1))
        item = self._scroll_page_items.get(index)
        if item is not None:
            rect = item.sceneBoundingRect()
            viewport_scene_h = max(1.0, self.viewport().height() / max(0.05, self._zoom))
            target_center_y = rect.top() + viewport_scene_h * 0.5
            self.centerOn(rect.center().x(), target_center_y)
            self._cur_page = index
            self.page_changed.emit(index)

    def show_scroll(self):
        if not self._doc.is_open:
            return
        anchor_page = self._cur_page
        prev_zoom = self._zoom
        self._hq_text_page_cache.clear()
        self._scroll_mode = True
        self._double_mode = False
        self._segment_mode = False
        self._segment_count = 1
        self._segment_index = 0
        self._suppress_scroll_tracking = True
        self._render_scroll()

        def _restore_scroll_anchor():
            self._zoom = max(0.05, min(10.0, prev_zoom))
            self._apply_transform()
            hsb = self.horizontalScrollBar()
            hsb.setValue(hsb.minimum())
            item = self._scroll_page_items.get(anchor_page)
            if item is not None:
                rect = item.sceneBoundingRect()
                viewport_scene_h = max(1.0, self.viewport().height() / max(0.05, self._zoom))
                target_center_y = rect.top() + viewport_scene_h * 0.5
                self.centerOn(rect.center().x(), target_center_y)
                self._cur_page = anchor_page
                self.page_changed.emit(anchor_page)
            self._suppress_scroll_tracking = False
            self._schedule_hq_refresh()

        QTimer.singleShot(0, _restore_scroll_anchor)
    def refresh_page(self):
        """????? ?? ? ?? ??? ???? (? ??)."""
        self._hq_text_page_cache.clear()
        self._renderer.invalidate(self._cur_page)
        if self._segment_mode:
            self._render_segment(self._cur_page, self._segment_index, self._segment_count)
            self._schedule_hq_refresh()
        elif self._double_mode:
            right = self._right_page
            self._render_double(self._cur_page, right)
            self._schedule_hq_refresh()
        elif self._scroll_mode:
            self._render_scroll()
        else:
            self._render_single(self._cur_page)
            self._schedule_hq_refresh()


    # ── 내부 렌더링 ──────────────────────────────────────────────────

    def _clear_scene(self):
        """씬 초기화: 모든 아이템 제거 및 페이지 아이템 참조 리셋."""
        self.scene().clear()
        self._page_item = None
        self._page_item_r = None

    def _make_page_item(self, index: int, zoom: float) -> QGraphicsPixmapItem:
        """페이지를 렌더링하여 QGraphicsPixmapItem 반환. zoom=0 이면 BASE_RENDER_ZOOM 사용."""
        render_zoom = zoom if zoom > 0 else _BASE_RENDER_ZOOM
        img = self._renderer.get(index, render_zoom)
        if self._book_mode_visual:
            clip = self._effective_book_clip(index)
            if clip is not None:
                img = self._crop_img_for_book(img, index, render_zoom, clip)
        pxm = QPixmap.fromImage(img)
        ratio = max(1.0, render_zoom / _BASE_RENDER_ZOOM)
        pxm.setDevicePixelRatio(ratio)
        item = QGraphicsPixmapItem(pxm)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        return item

    def _render_single(self, index: int):
        """단일 페이지 모드 렌더링."""
        self._clear_scene()
        self._scroll_page_items = {}
        self._page_offsets = {index: QPointF(0, 0)}
        item = self._make_page_item(index, _BASE_RENDER_ZOOM)
        self._page_item = item
        self._page_item_r = None
        self.scene().addItem(item)
        page_rect = item.mapRectToScene(item.boundingRect())
        self.scene().setSceneRect(page_rect.adjusted(-20, -20, 20, 20))
        self._apply_transform()
        # 페이지 이동 시 항상 맨 위로 스크롤 초기화
        self.verticalScrollBar().setValue(self.verticalScrollBar().minimum())
        self._restore_pending([index])

    def _render_double(self, left: int, right: int):
        """양면 페이지 모드 렌더링. right=-1 이면 오른쪽 빈 페이지."""
        self._clear_scene()
        self._scroll_page_items = {}
        GAP = 4
        rz = _BASE_RENDER_ZOOM
        item_l = self._make_page_item(left, rz)
        self._page_item = item_l
        self._page_item_r = None
        item_l.setPos(0, 0)
        self.scene().addItem(item_l)
        w_l = item_l.boundingRect().width()

        # 크롭 적용 시 어노테이션 offset 보정
        clip_l = self._effective_book_clip(left) if self._book_mode_visual else None
        if clip_l is not None:
            try:
                pr = self._doc.fitz_page(left).rect
                self._page_offsets = {left: QPointF(-(clip_l.x0 - pr.x0) * rz,
                                                    -(clip_l.y0 - pr.y0) * rz)}
            except Exception:
                self._page_offsets = {left: QPointF(0, 0)}
        else:
            self._page_offsets = {left: QPointF(0, 0)}

        visible = [left]
        if right >= 0:
            item_r = self._make_page_item(right, rz)
            self._page_item_r = item_r
            x_r = w_l + GAP
            item_r.setPos(x_r, 0)
            self.scene().addItem(item_r)
            clip_r = self._effective_book_clip(right) if self._book_mode_visual else None
            if clip_r is not None:
                try:
                    pr = self._doc.fitz_page(right).rect
                    self._page_offsets[right] = QPointF(x_r - (clip_r.x0 - pr.x0) * rz,
                                                        -(clip_r.y0 - pr.y0) * rz)
                except Exception:
                    self._page_offsets[right] = QPointF(x_r, 0)
            else:
                self._page_offsets[right] = QPointF(x_r, 0)
            visible.append(right)

        if self._book_mode_visual:
            left_rect = item_l.mapRectToScene(item_l.boundingRect())
            self._add_book_texture(left_rect)
            self._add_book_frame(left_rect)
            self._add_book_stack(left_rect, 'left')
            self._add_book_corner_details(left_rect, 'left')
            if self._page_item_r is not None:
                right_rect = self._page_item_r.mapRectToScene(self._page_item_r.boundingRect())
                self._add_book_texture(right_rect)
                self._add_book_frame(right_rect)
                self._add_book_stack(right_rect, 'right')
                self._add_book_corner_details(right_rect, 'right')
                self._add_book_spine(left_rect, right_rect)

        self.scene().setSceneRect(
            self.scene().itemsBoundingRect().adjusted(-20, -20, 20, 20))
        self._apply_transform()
        self._restore_pending(visible)

    def _render_segment(self, index: int, segment_index: int, segment_count: int):
        """분할 보기 모드 렌더링. 페이지를 segment_count등분하여 segment_index번째 구간 표시."""
        self._clear_scene()
        self._scroll_page_items = {}
        img = self._renderer.get(index, _BASE_RENDER_ZOOM)
        h = img.height()
        seg_h = max(1, h // segment_count)
        y0 = segment_index * seg_h
        y1 = y0 + seg_h if segment_index < segment_count - 1 else h
        seg_img = img.copy(0, y0, img.width(), y1 - y0)
        pxm = QPixmap.fromImage(seg_img)
        item = QGraphicsPixmapItem(pxm)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._page_item = item
        self._page_item_r = None
        # offset: 어노테이션 좌표 보정 (잘린 위쪽 영역만큼 y 보정)
        self._page_offsets = {index: QPointF(0, -float(y0))}
        self.scene().addItem(item)
        page_rect = item.mapRectToScene(item.boundingRect())
        self.scene().setSceneRect(page_rect.adjusted(-20, -20, 20, 20))
        self._apply_transform()
        self._restore_pending([index])

    def _add_page_mask(self, page_rects: list):
        """페이지 경계 주변 마스킹 (현재 배경색으로 커버). 스크롤 모드에서 사용."""
        pass

    def _on_scroll_bar_moved(self):
        if self._scroll_mode:
            if getattr(self, '_suppress_scroll_tracking', False):
                return
            if self._scroll_page_items:
                vp_scene = self.mapToScene(self.viewport().rect()).boundingRect()
                best_idx = None
                best_score = -1.0
                vp_center_y = vp_scene.center().y()
                for idx, item in self._scroll_page_items.items():
                    rect = item.sceneBoundingRect()
                    inter = vp_scene.intersected(rect)
                    if inter.isEmpty():
                        score = -abs(rect.center().y() - vp_center_y)
                    else:
                        score = inter.height() * inter.width()
                    if score > best_score:
                        best_score = score
                        best_idx = idx
                if best_idx is not None and best_idx != self._cur_page:
                    self._cur_page = best_idx
                    self.page_changed.emit(best_idx)
            self._schedule_hq_refresh()
            self._scroll_window_timer.start()   # 200ms 디바운스 후 윈도우 갱신

    def _schedule_hq_refresh(self):
        if not self._doc.is_open:
            self._hq_timer.stop()
            return
        self._hq_timer.start(_HQ_IDLE_DELAY_MS)

    def _page_has_extractable_text(self, index: int) -> bool:
        cached = self._hq_text_page_cache.get(index)
        if cached is not None:
            return cached
        ok = False
        try:
            words = self._doc.fitz_page(index).get_text('words')
            ok = len(words) >= 8
        except Exception:
            ok = False
        self._hq_text_page_cache[index] = ok
        return ok
    def _target_render_zoom(self, index: int) -> float:
        if not self._doc.is_open:
            return _BASE_RENDER_ZOOM
        if not self._page_has_extractable_text(index):
            return _BASE_RENDER_ZOOM
        page = self._doc.fitz_page(index)
        screen_dpr = max(1.0, self.devicePixelRatioF())
        base_target = max(
            _HQ_RENDER_MIN_ZOOM,
            _BASE_RENDER_ZOOM * max(1.0, self._zoom) * screen_dpr,
        )
        if self._double_mode or self._book_mode_visual:
            spread_boost = 1.35
            spread_floor = 4.2
            if self._book_mode_visual:
                spread_boost = 1.60
                spread_floor = 4.8
            base_target = max(base_target * spread_boost, spread_floor)
        max_by_pixels = (_HQ_RENDER_MAX_PIXELS / max(1.0, page.rect.width * page.rect.height)) ** 0.5
        target = min(_HQ_RENDER_MAX_ZOOM, max_by_pixels, base_target)
        return max(_BASE_RENDER_ZOOM, target)

    def _apply_render_zoom_to_item(self, item: QGraphicsPixmapItem | None,
                                   index: int, render_zoom: float):
        if item is None:
            return
        img = self._renderer.get(index, render_zoom)
        if self._book_mode_visual:
            clip = self._effective_book_clip(index)
            if clip is not None:
                img = self._crop_img_for_book(img, index, render_zoom, clip)
        pxm = QPixmap.fromImage(img)
        ratio = max(1.0, render_zoom / _BASE_RENDER_ZOOM)
        pxm.setDevicePixelRatio(ratio)
        item.setPixmap(pxm)
    def _refresh_visible_page_quality(self):
        if not self._doc.is_open:
            return
        if self._segment_mode:
            self._render_segment(self._cur_page, self._segment_index, self._segment_count)
            return
        if self._scroll_mode:
            self._refresh_scroll_page_quality()
            return
        left_zoom = self._target_render_zoom(self._cur_page)
        if left_zoom > _BASE_RENDER_ZOOM + 0.05:
            self._apply_render_zoom_to_item(self._page_item, self._cur_page, left_zoom)
        if self._double_mode and self._page_item_r is not None:
            right = self._right_page
            if right < 0:
                return
            right_zoom = self._target_render_zoom(right)
            if right_zoom > _BASE_RENDER_ZOOM + 0.05:
                self._apply_render_zoom_to_item(self._page_item_r, right, right_zoom)


    def _refresh_scroll_page_quality(self):
        """스크롤 모드에서 현재 뷰포트에 보이는 페이지를 HQ로 재렌더링."""
        if not self._scroll_page_items:
            return
        vp_scene = self.mapToScene(self.viewport().rect()).boundingRect()
        for idx, item in self._scroll_page_items.items():
            rect = item.sceneBoundingRect()
            if not vp_scene.intersects(rect):
                continue
            target_zoom = self._target_render_zoom(idx)
            if target_zoom > _BASE_RENDER_ZOOM + 0.05:
                self._apply_render_zoom_to_item(item, idx, target_zoom)

    def _render_scroll(self):
        self._stop_scroll_worker()
        self._clear_scene()
        self._scroll_page_items = {}
        n   = self._doc.page_count()
        y   = 0.0
        GAP = 12
        self._page_offsets = {}
        visible_pages = []
        page_rects    = []

        # Phase 1: placeholder 배치
        # 4×4 픽셀 단색 pixmap + scale transform → 메모리 절약 (full-size 시 ~8MB/장 × 300 = 2.4GB)
        _PH = 4  # placeholder 크기(px)
        ph_pxm = QPixmap(_PH, _PH)
        ph_pxm.fill(QColor(230, 226, 218))
        vp = self.viewport()
        vp.setUpdatesEnabled(False)
        try:
            for i in range(n):
                try:
                    pr = self._doc.fitz_page(i).rect
                    w  = max(1, int(pr.width  * _BASE_RENDER_ZOOM))
                    h  = max(1, int(pr.height * _BASE_RENDER_ZOOM))
                except Exception:
                    w, h = int(595 * _BASE_RENDER_ZOOM), int(842 * _BASE_RENDER_ZOOM)
                item = QGraphicsPixmapItem(ph_pxm)
                item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
                from PySide6.QtGui import QTransform as _QT
                item.setTransform(_QT.fromScale(w / _PH, h / _PH))
                item.setPos(0, y)
                self.scene().addItem(item)
                logical_rect = item.mapRectToScene(item.boundingRect())
                self._page_offsets[i] = logical_rect.topLeft()
                visible_pages.append(i)
                self._scroll_page_items[i] = item
                if self._page_item is None:
                    self._page_item = item
                page_rects.append(logical_rect)
                y = logical_rect.bottom() + GAP
        finally:
            vp.setUpdatesEnabled(True)

        self.scene().setSceneRect(
            self.scene().itemsBoundingRect().adjusted(-20, -20, 20, 20))
        self._apply_transform()
        self._add_page_mask(page_rects)
        self._restore_pending(visible_pages)
        vp.update()

        # Phase 2: 백그라운드 워커로 실제 이미지 렌더링
        doc_path = getattr(self._doc, 'path', None)
        if doc_path:
            worker = _ScrollRenderWorker(str(doc_path), _BASE_RENDER_ZOOM, self)
            worker.page_ready.connect(self._on_scroll_page_ready)
            self._scroll_worker = worker
            worker.start()   # 빈 큐로 시작 — 80ms 후 visible window만 요청
            QTimer.singleShot(80, self._prioritize_visible_scroll_pages)
        else:
            # 경로 없는 경우(이미지 PDF 등) 기존 방식으로 폴백
            for i in range(n):
                item = self._scroll_page_items.get(i)
                if item is None:
                    continue
                img = self._renderer.get(i, _BASE_RENDER_ZOOM)
                item.setPixmap(QPixmap.fromImage(img))

    def _stop_scroll_worker(self):
        """기존 스크롤 워커를 중단하고 배치 큐도 정리한다."""
        self._scroll_batch_timer.stop()
        self._scroll_window_timer.stop()
        self._scroll_pending_updates.clear()
        worker = self._scroll_worker
        if worker is not None:
            worker.page_ready.disconnect()
            worker.stop()
            worker.wait(1500)
            self._scroll_worker = None

    def _on_scroll_page_ready(self, idx: int, img: QImage):
        """워커가 렌더링한 페이지를 배치 큐에 쌓는다 (40ms 타이머로 일괄 반영)."""
        if not self._scroll_mode:
            return
        self._scroll_pending_updates[idx] = img
        if not self._scroll_batch_timer.isActive():
            self._scroll_batch_timer.start()

    def _flush_scroll_page_updates(self):
        """배치 큐에 쌓인 페이지 이미지를 한 번에 씬에 반영한다."""
        if not self._scroll_pending_updates or not self._scroll_mode:
            self._scroll_batch_timer.stop()
            return
        updates, self._scroll_pending_updates = self._scroll_pending_updates, {}
        self.viewport().setUpdatesEnabled(False)
        for idx, img in updates.items():
            item = self._scroll_page_items.get(idx)
            if item is not None:
                from PySide6.QtGui import QTransform as _QT
                item.setTransform(_QT())          # placeholder scale 제거
                item.setPixmap(QPixmap.fromImage(img))
        self.viewport().setUpdatesEnabled(True)
        self.viewport().update()
        if not self._scroll_pending_updates:
            self._scroll_batch_timer.stop()

    def _prioritize_visible_scroll_pages(self):
        """현재 뷰포트 기준으로 워커 윈도우를 visible ± buffer 로만 교체."""
        worker = self._scroll_worker
        if worker is None or not self._scroll_mode:
            return
        vp_scene = self.mapToScene(self.viewport().rect()).boundingRect()
        visible = [idx for idx, item in self._scroll_page_items.items()
                   if vp_scene.intersects(item.sceneBoundingRect())]
        if not visible:
            visible = [0]
        first, last = min(visible), max(visible)
        n = self._doc.page_count()
        start = max(0, first - _SCROLL_PREFETCH_BUFFER)
        end   = min(n - 1, last + _SCROLL_PREFETCH_BUFFER)
        worker.set_window(list(range(start, end + 1)))

    def _restore_pending(self, page_indices: list[int]):
        """재렌더 후 pending 어노테이션의 q_item을 씬에 다시 추가."""
        for pa in self._pending.all():
            if pa.page_index not in page_indices:
                continue
            offset = self._page_offsets.get(pa.page_index, QPointF(0, 0))
            item   = _make_pending_item(pa, offset, _BASE_RENDER_ZOOM)
            if item is not None:
                item.setZValue(20)
                self.scene().addItem(item)
                pa.q_item = item

    def commit_all_pending(self):
        """?? ??? ?????? PDF? ???? ??? ????."""
        if self._pending.count() == 0:
            return True
        committed, failed = self._pending.commit_all(self._doc.fitz_doc())
        affected = {pa.page_index for pa in committed}
        if committed:
            self._doc.mark_dirty()
            for pg in affected:
                self._renderer.invalidate(pg)
                # 책보기 마진 캐시도 무효화 — 어노테이션 후 다시 감지
                self._book_page_clips.pop(pg, None)
            self.annot_committed.emit()
        self.refresh_page()
        self.notify_pending_changed()
        return len(failed) == 0

    def discard_all_pending(self):
        """모든 미확정 어노테이션을 취소(씬 + 목록에서 제거)."""
        for pa in self._pending.all():
            pa.remove_from_scene()
        self._pending.remove_all_from_scene_and_clear()
        self.notify_pending_changed()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, '_zoom_hud') and self._zoom_hud.isVisible():
            self._reposition_zoom_hud()

    # ── 줌 ──────────────────────────────────────────────────────────
    def wheelEvent(self, event: QWheelEvent):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor   = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            new_zoom = max(0.05, min(10.0, self._zoom * factor))
            if abs(new_zoom - self._zoom) > 0.001:
                self._zoom = new_zoom
                self._apply_transform()
                self._schedule_hq_refresh()
                self._show_hud_timed()
        elif self._double_mode:
            # 책보기: 휠 아래 → 다음 장, 휠 위 → 이전 장
            # 300 ms 쿨다운 — 휠 이벤트가 연속 발화해도 한 번만 처리
            import time
            now = time.monotonic()
            if now - getattr(self, '_book_wheel_ts', 0.0) < 0.30:
                event.accept()
                return
            self._book_wheel_ts = now

            delta = event.angleDelta().y()
            if delta == 0:
                event.accept()
                return
            cur  = self._cur_page
            last = max(0, self._doc.page_count() - 1)
            left = cur if cur % 2 == 0 else cur - 1
            if delta < 0:                                       # 아래 → 다음
                new_left = min(max(0, last - 1), left + 2)
            else:                                               # 위 → 이전
                new_left = max(0, left - 2)
            if new_left != left:
                self.show_double(new_left)
            event.accept()
        else:
            super().wheelEvent(event)

    def set_zoom(self, zoom: float):
        self._zoom = max(0.05, min(10.0, zoom))
        self._apply_transform()
        self._schedule_hq_refresh()

    def _current_page_scene_rect(self) -> QRectF:
        """현재 페이지 아이템의 scene rect 반환. 스크롤 모드에서도 단일 페이지 기준."""
        if self._scroll_mode:
            item = self._scroll_page_items.get(self._cur_page) or self._page_item
        else:
            item = self._page_item
        if item is None:
            return self.sceneRect()
        return item.mapRectToScene(item.boundingRect())

    def fit_page(self):
        if not self._page_item:
            return
        content = self._current_page_scene_rect()
        if content.width() <= 0 or content.height() <= 0:
            return
        vw = max(1, self.viewport().width()  - 10)
        vh = max(1, self.viewport().height() - 10)
        fit_scale = min(vw / content.width(), vh / content.height())
        self._zoom = max(0.05, min(10.0, fit_scale))
        self._apply_transform()
        self.centerOn(content.center())
        self._schedule_hq_refresh()

    def fit_width(self):
        if not self._page_item:
            return
        if self._scroll_mode:
            content = self._current_page_scene_rect()
        else:
            content = self.sceneRect()
        if content.width() <= 0:
            return
        vw = max(1, self.viewport().width() - 10)
        fit_scale = vw / content.width()
        if self._book_mode_visual and content.height() > 0:
            vh = max(1, self.viewport().height() - 10)
            fit_scale = min(fit_scale, vh / content.height())
        self._zoom = max(0.05, min(10.0, fit_scale))
        self._apply_transform()
        self.centerOn(content.center())
        self._schedule_hq_refresh()

    # ── 영역 캡처 ────────────────────────────────────────────────────
    def start_region_capture(self):
        """영역 선택 캡처 모드 진입. 사용자가 드래그로 영역을 선택한다."""
        from PySide6.QtWidgets import QRubberBand
        self._region_capture_mode = True
        self._region_rb_start = None
        if self._region_rubber_band is None:
            self._region_rubber_band = QRubberBand(
                QRubberBand.Shape.Rectangle, self.viewport())
        self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)

    def cancel_region_capture(self):
        """영역 캡처 모드 취소."""
        self._region_capture_mode = False
        self._region_rb_start = None
        if self._region_rubber_band:
            self._region_rubber_band.hide()
        self.viewport().unsetCursor()
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag
                         if self._scroll_mode else QGraphicsView.DragMode.NoDrag)

    # ── 마우스 → 도구 위임 ──────────────────────────────────────────
    def mousePressEvent(self, event: QMouseEvent):
        # ── 영역 캡처 모드 처리 ──────────────────────────────────
        if self._region_capture_mode and event.button() == Qt.MouseButton.LeftButton:
            self._region_rb_start = event.pos()
            if self._region_rubber_band:
                self._region_rubber_band.setGeometry(
                    QRect(self._region_rb_start, self._region_rb_start))
                self._region_rubber_band.show()
            return

        # 클릭 시 키보드 포커스 획득 (화살키 등 사용 가능)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        pos = self.mapToScene(event.pos())
        # 좌클릭 시 사전 즉시 조회 (sticky 팝업)
        if (event.button() == Qt.MouseButton.LeftButton):
            self._dict_timer.stop()
            self._dict_lookup_at(pos, event.globalPosition().toPoint(), sticky=True)
        try:
            self._tool.on_press(pos, event, self)
        except Exception as e:
            import logging
            logging.getLogger('pdf_editor').error(f'[Canvas] on_press error: {e}')
        if not isinstance(self._tool, SelectTool):
            return
        # 어노테이션이 선택된 경우 super() 생략 — Qt scene이 sel_item을
        # mouse grabber로 잡으면 드래그 중 이벤트 전달이 꼬임
        sel = self._tool
        if getattr(sel, '_sel_xref', None) is None and getattr(sel, '_sel_pending', None) is None:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        # ── 영역 캡처 모드: 고무줄 업데이트 ─────────────────────
        if self._region_capture_mode and self._region_rb_start is not None:
            if self._region_rubber_band:
                rect = QRect(self._region_rb_start, event.pos()).normalized()
                self._region_rubber_band.setGeometry(rect)
            return

        pos = self.mapToScene(event.pos())
        try:
            self._tool.on_move(pos, event, self)
        except Exception as e:
            import logging
            logging.getLogger('pdf_editor').error(f'[Canvas] on_move error: {e}')
        if (event.buttons() & Qt.MouseButton.LeftButton) and self._dict_drag_anchor is not None:
            drag_rect = QRectF(self._dict_drag_anchor, pos).normalized()
            if drag_rect.width() > 6 or drag_rect.height() > 6:
                self._dict_selected_text = self._text_in_scene_rect(drag_rect)

        if not event.buttons():
            self._global_hover_tooltip(pos, event)
            self._dict_hover_pos  = pos
            self._dict_hover_gpos = event.globalPosition().toPoint()
            self._dict_timer.start(500)   # 500ms 대기 후 사전 조회
        else:
            self._dict_timer.stop()
            if self._dict_popup:
                self._dict_popup.dismiss()
        super().mouseMoveEvent(event)

    # ── 전역 hover 툴팁 ──────────────────────────────────────────────
    _ANNOT_TEXT      = 0   # 스티키 메모
    _ANNOT_FREE_TEXT = 2   # FreeText
    _HOVER_TOL       = 8   # fitz pt 오차

    def _global_hover_tooltip(self, scene_pos: QPointF, event: QMouseEvent):
        """모든 도구에서 메모/텍스트 어노테이션 위 hover 시 내용 툴팁."""
        if not self._doc.is_open:
            QToolTip.hideText()
            return
        from utils.annot_mapper import scene_to_fitz_pt
        fitz_pt = scene_to_fitz_pt(scene_pos, self.zoom())
        page    = self._doc.fitz_page(self._cur_page)
        t = self._HOVER_TOL
        for annot in list(page.annots()):
            try:
                atype = annot.type[0]
            except Exception:
                continue
            if atype not in (self._ANNOT_TEXT, self._ANNOT_FREE_TEXT):
                continue
            r = annot.rect
            if r.x0 - t <= fitz_pt.x <= r.x1 + t and \
               r.y0 - t <= fitz_pt.y <= r.y1 + t:
                content = annot.info.get('content', '')
                if content:
                    QToolTip.showText(
                        self.mapToGlobal(event.pos()), content, self)
                    return
        QToolTip.hideText()

    # ── 롤오버 사전 ──────────────────────────────────────────────────────
    def _on_dict_hover(self):
        """500ms 정지 후 커서 아래 단어를 사전에서 조회 (자동 숨김)."""
        self._dict_lookup_at(self._dict_hover_pos, self._dict_hover_gpos,
                             sticky=False)

    def _dict_lookup_at(self, scene_pos: QPointF | None,
                        global_pos: QPoint | None, sticky: bool = False):
        """주어진 위치의 단어를 사전 조회 후 팝업 표시."""
        from utils.dict_manager import dict_manager
        dm = dict_manager()
        if not dm.enabled:
            return

        online_mode = getattr(self._settings, 'dict_online_mode', False)

        # 온라인 모드가 아닌데 사전 미로드 → 종료
        if not online_mode and not dm.is_loaded:
            return

        word = self._word_at(scene_pos)
        if not word:
            if not sticky and self._dict_popup:
                self._dict_popup.dismiss()
            if not sticky:
                self._dict_last_word = ''
            return

        # hover일 때 같은 단어면 팝업 유지
        if not sticky and word == self._dict_last_word:
            return
        self._dict_last_word = word

        if online_mode:
            # 온라인 모드: 로컬 사전 없이 팝업에 웹 버튼만 표시
            defn = dm.lookup(word) if dm.is_loaded else ''
            if not defn:
                defn = '▶ 아래 버튼을 클릭해 온라인 사전에서 검색하세요.'
            if self._dict_popup is None:
                from ui.dict_popup import DictPopup
                self._dict_popup = DictPopup(settings=self._settings)
            self._dict_popup.show_at(word, defn, global_pos, sticky=sticky)
        else:
            # 로컬 사전 모드
            defn = dm.lookup(word)
            if defn:
                if self._dict_popup is None:
                    from ui.dict_popup import DictPopup
                    self._dict_popup = DictPopup(settings=self._settings)
                self._dict_popup.show_at(word, defn, global_pos, sticky=sticky)
            else:
                if self._dict_popup:
                    self._dict_popup.dismiss()

    def word_at_scene(self, scene_pos) -> str | None:
        """외부에서 호출 가능한 단어 추출."""
        word = self._word_at(scene_pos)
        return word if self._dict_word_allowed(word) else None

    def _dict_word_allowed(self, word: str | None) -> bool:
        word = (word or '').strip()
        if not word:
            return False
        if not getattr(self._settings, 'dict_english_only', False):
            return True
        import re as _re
        return _re.fullmatch(r"[A-Za-z][A-Za-z0-9'_-]*", word) is not None

    def _word_at(self, scene_pos: QPointF | None) -> str | None:
        """?? fitz ??? ?? ?? (?? ??)."""
        if scene_pos is None or not self._doc.is_open:
            return None
        try:
            from utils.annot_mapper import scene_to_fitz_pt
            fitz_pt = scene_to_fitz_pt(scene_pos, self.zoom())
            page = self._doc.fitz_page(self._cur_page)

            def _char_mode(ch: str) -> str:
                if not ch:
                    return 'other'
                code = ord(ch)
                if 0xAC00 <= code <= 0xD7A3 or 0x1100 <= code <= 0x11FF:
                    return 'hangul'
                if ch.isalpha() or ch.isdigit() or ch in ("'", '-', '_'):
                    return 'latin'
                return 'other'

            def _gap_too_wide(prev_bbox, next_bbox) -> bool:
                gap = float(next_bbox[0]) - float(prev_bbox[2])
                prev_w = max(1.0, float(prev_bbox[2]) - float(prev_bbox[0]))
                next_w = max(1.0, float(next_bbox[2]) - float(next_bbox[0]))
                return gap > max(prev_w, next_w) * 0.45

            try:
                for block in page.get_text('rawdict').get('blocks', []):
                    for line in block.get('lines', []):
                        line_rect = None
                        line_chars: list[dict] = []
                        for span in line.get('spans', []):
                            bbox = span.get('bbox')
                            if bbox:
                                rect = fitz.Rect(bbox)
                                line_rect = rect if line_rect is None else (line_rect | rect)
                            for info in span.get('chars', []):
                                if info.get('c') and info.get('bbox'):
                                    line_chars.append(info)
                        if not line_rect or not line_chars:
                            continue
                        if not (line_rect.x0 - 2 <= fitz_pt.x <= line_rect.x1 + 2 and line_rect.y0 - 2 <= fitz_pt.y <= line_rect.y1 + 2):
                            continue

                        best_idx = -1
                        best_dist = float('inf')
                        for idx, info in enumerate(line_chars):
                            x0, y0, x1, y1 = info['bbox']
                            if x0 - 1 <= fitz_pt.x <= x1 + 1 and y0 - 1 <= fitz_pt.y <= y1 + 1:
                                best_idx = idx
                                break
                            cx = (x0 + x1) * 0.5
                            cy = (y0 + y1) * 0.5
                            dist = abs(cx - fitz_pt.x) + abs(cy - fitz_pt.y) * 1.8
                            if dist < best_dist:
                                best_dist = dist
                                best_idx = idx
                        if best_idx < 0:
                            continue

                        seed = line_chars[best_idx].get('c', '')
                        seed_mode = _char_mode(seed)
                        if seed_mode == 'other':
                            continue

                        left = best_idx
                        while left > 0:
                            prev_char = line_chars[left - 1].get('c', '')
                            if _char_mode(prev_char) != seed_mode:
                                break
                            if _gap_too_wide(line_chars[left - 1]['bbox'], line_chars[left]['bbox']):
                                break
                            left -= 1

                        right = best_idx
                        while right + 1 < len(line_chars):
                            next_char = line_chars[right + 1].get('c', '')
                            if _char_mode(next_char) != seed_mode:
                                break
                            if _gap_too_wide(line_chars[right]['bbox'], line_chars[right + 1]['bbox']):
                                break
                            right += 1

                        word = ''.join(info.get('c', '') for info in line_chars[left:right + 1]).strip()
                        word = word.strip(".,!?;:\"'()[]{}")
                        if word:
                            normalized = _normalize_lookup_word(word)
                            return normalized if self._dict_word_allowed(normalized) else None
            except Exception:
                pass

            for w_info in page.get_text('words'):
                x0, y0, x1, y1, word = w_info[:5]
                if x0 - 3 <= fitz_pt.x <= x1 + 3 and y0 - 3 <= fitz_pt.y <= y1 + 3:
                    best = _best_lookup_word_at(word, fitz_pt.x, x0, x1)
                    normalized = _normalize_lookup_word(best or word.strip())
                    return normalized if self._dict_word_allowed(normalized) else None
        except Exception:
            pass
        return None
    def selected_text_for_dict(self) -> str:
        text = (self._dict_selected_text or '').strip()
        return text if self._dict_word_allowed(text) else ''

    def _text_in_scene_rect(self, scene_rect: QRectF) -> str:
        if not self._doc.is_open or scene_rect.isNull():
            return ''
        try:
            from utils.annot_mapper import scene_to_fitz_pt
            p0 = scene_to_fitz_pt(scene_rect.topLeft(), self.zoom())
            p1 = scene_to_fitz_pt(scene_rect.bottomRight(), self.zoom())
            sel = fitz.Rect(min(p0.x, p1.x), min(p0.y, p1.y), max(p0.x, p1.x), max(p0.y, p1.y))
            page = self._doc.fitz_page(self._cur_page)
            words = []
            for w in page.get_text('words'):
                x0, y0, x1, y1, token = w[:5]
                wr = fitz.Rect(x0, y0, x1, y1)
                if not token or not wr.intersects(sel):
                    continue
                words.append((round(y0, 1), x0, token.strip()))
            words.sort(key=lambda item: (item[0], item[1]))
            tokens = [token for _, _, token in words if token]
            return _normalize_lookup_word(_join_word_tokens(tokens)) if tokens else ''
        except Exception:
            return ''

    def mouseReleaseEvent(self, event: QMouseEvent):
        # ── 영역 캡처 모드: 선택 완료 → 캡처 ────────────────────
        if self._region_capture_mode and event.button() == Qt.MouseButton.LeftButton:
            if self._region_rubber_band:
                self._region_rubber_band.hide()
            if self._region_rb_start is not None:
                grab_rect = QRect(self._region_rb_start, event.pos()).normalized()
                if grab_rect.width() > 4 and grab_rect.height() > 4:
                    # 뷰포트 기준 좌표에서 실제 픽스맵 캡처
                    px = self.viewport().grab(grab_rect)
                    if not px.isNull():
                        self.region_captured.emit(px)
            self._region_capture_mode = False
            self._region_rb_start = None
            self.viewport().unsetCursor()
            return

        pos = self.mapToScene(event.pos())
        if event.button() == Qt.MouseButton.LeftButton and self._dict_drag_anchor is not None:
            drag_rect = QRectF(self._dict_drag_anchor, pos).normalized()
            self._dict_selected_text = self._text_in_scene_rect(drag_rect) if (drag_rect.width() > 6 or drag_rect.height() > 6) else ''
            self._dict_drag_anchor = None
        try:
            self._tool.on_release(pos, event, self)
        except Exception as e:
            import logging
            logging.getLogger('pdf_editor').error(f'[Canvas] on_release error: {e}')
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        pos = self.mapToScene(event.pos())
        # 먼저 도구의 더블클릭 처리 시도 (어노테이션 편집 등)
        handled = False
        if hasattr(self._tool, 'on_double_click'):
            result = self._tool.on_double_click(pos, event, self)
            handled = bool(result)
        # 어노테이션이 없고 SelectTool 활성 상태면 PDF 본문 텍스트 인라인 편집
        if not handled and isinstance(self._tool, SelectTool):
            self._try_inline_text_edit(pos)
        elif not handled:
            super().mouseDoubleClickEvent(event)

    # ── PDF 본문 텍스트 인라인 편집 ──────────────────────────────────
    def _try_inline_text_edit(self, scene_pos: QPointF):
        """더블클릭 위치의 PDF 텍스트 스팬을 찾아 인라인 에디터를 띄운다."""
        if not self._doc.is_open or self._inline_ed is None:
            return
        from utils.annot_mapper import scene_to_fitz_pt
        fitz_pt = scene_to_fitz_pt(scene_pos, self.zoom())
        page    = self._doc.fitz_page(self._cur_page)

        # 커서 위치의 텍스트 스팬 + 해당 줄(line) 전체 찾기
        target_span = None
        target_line_spans: list = []
        target_rect = None
        try:
            blocks = page.get_text('dict')['blocks']
            for b in blocks:
                for line in b.get('lines', []):
                    for span in line.get('spans', []):
                        r = fitz.Rect(span['bbox'])
                        if (r.x0 - 2 <= fitz_pt.x <= r.x1 + 2 and
                                r.y0 - 2 <= fitz_pt.y <= r.y1 + 2):
                            target_span = span
                            target_line_spans = line.get('spans', [span])
                            break
                    if target_span:
                        break
                if target_span:
                    break
        except Exception as e:
            print(f'[InlineEdit] 텍스트 감지 오류: {e}')
            return

        if target_span is None:
            return
        # 같은 줄의 모든 스팬을 합쳐 공백 포함 전체 라인 텍스트 재구성
        # 우선 words 추출로 단어 간 공백을 복원하고, 실패 시 스팬 gap 휴리스틱으로 폴백
        def _join_spans(spans: list) -> str:
            if not spans:
                return ''
            line_rect = fitz.Rect(spans[0]['bbox'])
            for span in spans[1:]:
                line_rect |= fitz.Rect(span['bbox'])

            try:
                words = []
                for w in page.get_text('words'):
                    x0, y0, x1, y1, token = w[:5]
                    wr = fitz.Rect(x0, y0, x1, y1)
                    if wr.y1 < line_rect.y0 - 1 or wr.y0 > line_rect.y1 + 1:
                        continue
                    if wr.x1 < line_rect.x0 - 2 or wr.x0 > line_rect.x1 + 2:
                        continue
                    token = (token or '').strip()
                    if token:
                        words.append((x0, token))
                words.sort(key=lambda item: item[0])
                if words:
                    return _join_word_tokens([token for _, token in words])
            except Exception:
                pass

            parts = [spans[0].get('text', '')]
            for prev, curr in zip(spans, spans[1:]):
                gap = curr['bbox'][0] - prev['bbox'][2]
                txt_len = max(1, len(prev.get('text', 'x').strip()) or 1)
                char_w = max(1.0, (prev['bbox'][2] - prev['bbox'][0]) / txt_len)
                parts.append(' ' if gap >= char_w * 0.18 else '')
                parts.append(curr.get('text', ''))
            return ''.join(parts).strip()

        text = _join_spans(target_line_spans)

        text = _join_spans(target_line_spans)
        if not text:
            text = target_span.get('text', '').strip()
        if not text:
            return

        # 전체 라인의 bounding rect (리댁트/위치 기준으로 사용)
        if len(target_line_spans) > 1:
            all_bboxes = [fitz.Rect(s['bbox']) for s in target_line_spans]
            target_rect = all_bboxes[0]
            for br in all_bboxes[1:]:
                target_rect = target_rect | br
        else:
            target_rect = fitz.Rect(target_span['bbox'])

        fs = float(target_span.get('size', 11))

        # 스팬 rect → 뷰포트 좌표 변환
        zoom = self.zoom()   # BASE_RENDER_ZOOM (1.5)
        tl = self.mapFromScene(QPointF(target_rect.x0 * zoom,
                                       target_rect.y0 * zoom))
        br = self.mapFromScene(QPointF(target_rect.x1 * zoom,
                                       target_rect.y1 * zoom))

        w = max(120, int(br.x() - tl.x()) + 40)
        h = max(26,  int(br.y() - tl.y()) + 10)

        ed = self._inline_ed
        ed.fitz_rect     = fitz.Rect(target_rect)
        ed.fs            = fs
        ed.original_text = text
        ed._committed    = False
        # 첫 스팬의 origin (실제 베이스라인 좌표) 저장
        ed.origin = target_span.get('origin')

        # 깨진 텍스트 감지 (폰트 설정 전에 먼저 판단)
        garbled = _looks_garbled(text)

        # 글꼴: 한글 포함 시 또는 garbled(PDF 인코딩 문제) 시에도
        # Malgun Gothic 사용 → 한글 IME 입력이 에디터에서 바로 보임
        from PySide6.QtGui import QFont
        use_ko = _has_cjk(text) or garbled
        f = QFont('KoPubBatang' if use_ko else 'Malgun Gothic')
        f.setPointSizeF(max(6.0, fs * self._zoom))
        ed.setFont(f)

        ed.set_warning(garbled)
        display_text = '' if garbled else text

        # 글꼴 선택 바: 에디터 바로 위에 표시
        bar = self._inline_font_bar
        bar_w = max(w, 170)
        bar_y = max(0, int(tl.y()) - 30)
        bar.setFixedWidth(bar_w)
        bar.setGeometry(int(tl.x()), bar_y, bar_w, 28)
        bar._combo.blockSignals(True)
        bar._combo.setCurrentIndex(ed.font_key)
        bar._combo.blockSignals(False)
        bar.show()
        bar.raise_()

        ed.setGeometry(int(tl.x()), int(tl.y()), w, h)
        ed.setText(display_text)
        if not garbled:
            ed.selectAll()
        ed.setPlaceholderText('한글(또는 새 텍스트) 입력 후 Enter' if garbled else '')
        ed.show()
        ed.raise_()
        ed.setFocus()

    def _on_inline_committed(self, new_text: str):
        """인라인 에디터 확정 → redact + insert 적용."""
        ed = self._inline_ed
        if ed is None or ed.fitz_rect is None:
            return
        original = ed.original_text
        fitz_rect = ed.fitz_rect
        fs        = ed.fs

        # 변경 없으면 무시
        if new_text == original:
            return

        page = self._doc.fitz_page(self._cur_page)
        # fill=None → 지운 영역을 흰색으로 채우지 않고 투명(배경 유지)으로 처리
        # 흰 박스가 도드라져 보이는 현상 방지
        page.add_redact_annot(fitz_rect, fill=None)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)

        if new_text.strip():
            # origin[1] 은 fitz 가 저장한 실제 베이스라인 Y — 이것을 우선 사용
            origin = ed.origin
            if origin and len(origin) >= 2:
                baseline_y = float(origin[1])
            else:
                baseline_y = fitz_rect.y1 - max(1.0, (fitz_rect.height - fs) * 0.5)
            pt = fitz.Point(fitz_rect.x0, baseline_y)
            try:
                import os as _os
                fidx = max(0, min(getattr(ed, 'font_key', 0),
                                  len(_INLINE_FONT_OPTIONS) - 1))
                _, fpath, fname, _ = _INLINE_FONT_OPTIONS[fidx]
                if _os.path.exists(fpath):
                    page.insert_text(pt, new_text, fontsize=fs,
                                     color=(0, 0, 0),
                                     fontfile=fpath, fontname=fname)
                else:
                    # 폰트 파일 없으면 freetext 어노테이션으로 폴백
                    page.add_freetext_annot(
                        fitz_rect, new_text,
                        fontsize=fs, text_color=(0, 0, 0))
            except Exception as e:
                print(f'[InlineEdit] insert 오류: {e}')

        self._doc.mark_dirty()
        self._renderer.invalidate(self._cur_page)
        # 에디터 참조 초기화 (scene 재렌더 전)
        ed.fitz_rect = None
        self.refresh_page()

    def contextMenuEvent(self, event):
        """우클릭 → 도구가 먼저 처리, 미처리 시 main_window로 전달."""
        scene_pos = self.mapToScene(event.pos())
        if hasattr(self._tool, 'on_context_menu'):
            if self._tool.on_context_menu(scene_pos, event.globalPos(), self):
                return   # 도구가 소비한 경우 main_window 메뉴 억제
        self.context_menu_requested.emit(scene_pos, event.globalPos())

    # ── Ctrl+Z 실행취소 ──────────────────────────────────────────────
    def undo_last_annot(self):
        """마지막으로 배치한 어노테이션을 취소.
        우선순위: 미확정(pending) → 확정(fitz) 어노테이션 순.
        """
        # 1) 미확정 어노테이션 우선 취소
        if self._pending.count() > 0:
            all_pa = self._pending.all()
            if all_pa:
                last_pa = all_pa[-1]
                last_pa.remove_from_scene()
                self._pending.remove_uid(last_pa.uid)
                self.notify_pending_changed()
                return

        # 2) 확정 어노테이션: 현재 페이지의 마지막 어노테이션 삭제
        if not self._doc.is_open:
            return
        idx   = self._cur_page
        page  = self._doc.fitz_page(idx)
        annots = list(page.annots())
        if annots:
            page.delete_annot(annots[-1])
            self._doc.mark_dirty()
            self._renderer.invalidate(idx)
            self.refresh_page()

    # ── 키보드 ──────────────────────────────────────────────────────
    def keyPressEvent(self, event: QKeyEvent):
        # Ctrl+Z: 실행취소
        if (event.key() == Qt.Key.Key_Z and
                event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.undo_last_annot()
            return

        if not self._tool.on_key(event, self):
            key = event.key()
            mw = self.window()
            book_mode = bool(getattr(mw, '_book_view_active', False))
            spread_mode = book_mode or self._double_mode
            segment_mode = self._segment_mode
            if key in (Qt.Key.Key_Right, Qt.Key.Key_PageDown):
                if segment_mode:
                    self.step_segment(True)
                elif spread_mode:
                    left = min(max(0, self._doc.page_count() - 2), self._cur_page + 2)
                    self.show_double(left)
                else:
                    self.show_page(self._cur_page + 1)
            elif key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp):
                if segment_mode:
                    self.step_segment(False)
                elif spread_mode:
                    left = max(0, self._cur_page - 2)
                    self.show_double(left)
                else:
                    self.show_page(self._cur_page - 1)
            elif key == Qt.Key.Key_Home:
                if segment_mode:
                    self.show_segment(0, 0, self._segment_count)
                elif spread_mode:
                    self.show_double(0)
                else:
                    self.show_page(0)
            elif key == Qt.Key.Key_End:
                if segment_mode:
                    self.show_segment(self._doc.page_count() - 1, self._segment_count - 1, self._segment_count)
                elif spread_mode:
                    left = max(0, self._doc.page_count() - 2)
                    self.show_double(left)
                else:
                    self.show_page(self._doc.page_count() - 1)
            elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
                self._zoom_step(1)
            elif key == Qt.Key.Key_Minus:
                self._zoom_step(-1)
            elif key == Qt.Key.Key_0:
                self.fit_width()
            else:
                super().keyPressEvent(event)

    # ── 검색 결과 하이라이트 ──────────────────────────────────────────

    def set_search_hits(self, rects, page_idx: int):
        """검색 결과 직사각형을 화면에 표시."""
        from PySide6.QtWidgets import QGraphicsRectItem
        from PySide6.QtGui import QPen, QBrush, QColor
        self.clear_search_hits()
        zoom = self._zoom
        offset = self._page_offsets.get(page_idx, None)
        if offset is None:
            return
        for r in rects:
            item = QGraphicsRectItem(
                r.x0 * zoom + offset.x(),
                r.y0 * zoom + offset.y(),
                r.width * zoom,
                r.height * zoom,
            )
            item.setPen(QPen(QColor(255, 140, 0), 1.5))
            item.setBrush(QBrush(QColor(255, 220, 0, 110)))
            item.setZValue(250)
            self.scene().addItem(item)
            self._search_hit_items.append(item)

    def clear_search_hits(self):
        """검색 하이라이트 전부 제거."""
        for item in self._search_hit_items:
            try:
                sc = item.scene()
                if sc:
                    sc.removeItem(item)
            except RuntimeError:
                pass
        self._search_hit_items.clear()

