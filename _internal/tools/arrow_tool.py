from __future__ import annotations

import math

import fitz
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsItemGroup, QGraphicsLineItem, QGraphicsPathItem

from tools.base_tool import BaseTool
from utils.annot_mapper import resolve_page_and_fitz_pt, scene_to_fitz_pt
from utils.annot_style import tool_style
from utils.pending_layer import PendingAnnotation


def _arrow_head_points(x1: float, y1: float, x2: float, y2: float, width: float) -> tuple[tuple[float, float], tuple[float, float]] | None:
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length < 1e-3:
        return None
    arrow_len = max(12.0, min(28.0, width * 3.8))
    angle = 0.46
    ux, uy = dx / length, dy / length
    ax1 = x2 - arrow_len * (ux * math.cos(angle) - uy * math.sin(angle))
    ay1 = y2 - arrow_len * (uy * math.cos(angle) + ux * math.sin(angle))
    ax2 = x2 - arrow_len * (ux * math.cos(angle) + uy * math.sin(angle))
    ay2 = y2 - arrow_len * (uy * math.cos(angle) - ux * math.sin(angle))
    return (ax1, ay1), (ax2, ay2)


def _wave_points(x1: float, y1: float, x2: float, y2: float,
                 amplitude: float = 3.0,
                 wavelength: float = 18.0) -> list[tuple[float, float]]:
    dx, dy = x2 - x1, y2 - y1
    length = max(1.0, math.hypot(dx, dy))
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    steps = max(10, int(length / 2.5))
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        base_x = x1 + dx * t
        base_y = y1 + dy * t
        offset = amplitude * math.sin((length * t / wavelength) * 2 * math.pi)
        pts.append((base_x + nx * offset, base_y + ny * offset))
    return pts


def _path_from_points(points: list[tuple[float, float]]) -> QPainterPath:
    path = QPainterPath()
    if not points:
        return path
    path.moveTo(*points[0])
    for x, y in points[1:]:
        path.lineTo(x, y)
    return path


def _head_path(x1: float, y1: float, x2: float, y2: float, width: float, closed: bool) -> QPainterPath:
    pts = _arrow_head_points(x1, y1, x2, y2, width)
    if pts is None:
        return QPainterPath()
    (ax1, ay1), (ax2, ay2) = pts
    path = QPainterPath()
    path.moveTo(ax1, ay1)
    path.lineTo(x2, y2)
    path.lineTo(ax2, ay2)
    if closed:
        path.closeSubpath()
    return path


def _shaft_end_point(x1: float, y1: float, x2: float, y2: float, width: float) -> tuple[float, float]:
    pts = _arrow_head_points(x1, y1, x2, y2, width)
    if pts is None:
        return x2, y2
    (ax1, ay1), (ax2, ay2) = pts
    return (ax1 + ax2) / 2.0, (ay1 + ay2) / 2.0


def _build_arrow_preview(group: QGraphicsItemGroup | None,
                         x1: float, y1: float, x2: float, y2: float,
                         style):
    if group is None:
        return None
    for child in list(group.childItems()):
        child.setParentItem(None)
        sc = child.scene()
        if sc is not None:
            sc.removeItem(child)

    if style.is_emphasized():
        tri = _block_arrow_pts(x1, y1, x2, y2, style.width)
        if tri:
            path = QPainterPath()
            path.moveTo(*tri[0])
            for pt in tri[1:]:
                path.lineTo(*pt)
            path.closeSubpath()
            tri_item = QGraphicsPathItem(path)
            tri_item.setPen(QPen(style.color, 0.5))
            tri_item.setBrush(QBrush(style.color))
            tri_item.setParentItem(group)
        return group

    head_from_x, head_from_y = (x1, y1) if style.is_wavy() else (x1, y1)
    shaft_end = _shaft_end_point(head_from_x, head_from_y, x2, y2, style.width)
    if style.is_wavy():
        shaft_points = _wave_points(x1, y1, shaft_end[0], shaft_end[1], amplitude=max(2.0, style.width * 0.9))
    else:
        shaft_points = [(x1, y1), shaft_end]
    shaft_pen = QPen(style.color, max(0.5, style.width))
    if style.dashes and not style.is_wavy():
        shaft_pen.setDashPattern([float(v) for v in style.dashes])
    shaft = QGraphicsPathItem(_path_from_points(shaft_points))
    shaft.setPen(shaft_pen)
    shaft.setBrush(QBrush(Qt.BrushStyle.NoBrush))
    shaft.setParentItem(group)

    head_mode = getattr(style, 'arrow_head', 'closed')
    head_pen = QPen(style.color, max(1.0, min(3.0, style.width * 0.22)))
    head_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    head = QGraphicsPathItem(_head_path(head_from_x, head_from_y, x2, y2, style.width, head_mode == 'closed'))
    head.setPen(head_pen)
    if head_mode == 'closed' and getattr(style, 'arrow_fill', 'filled') == 'filled' and not style.is_wavy():
        head.setBrush(QBrush(style.color))
    else:
        head.setBrush(QBrush(Qt.BrushStyle.NoBrush))
    head.setParentItem(group)
    return group


def _build_double_arrow_preview(group: QGraphicsItemGroup | None,
                                x1: float, y1: float, x2: float, y2: float,
                                style):
    """Preview for double-headed arrow: arrow heads at both p1 and p2."""
    if group is None:
        return None
    for child in list(group.childItems()):
        child.setParentItem(None)
        sc = child.scene()
        if sc is not None:
            sc.removeItem(child)

    if style.is_emphasized():
        fill_brush = QBrush(style.color)
        pen = QPen(style.color, 0.5)
        tri = _block_double_arrow_pts(x1, y1, x2, y2, style.width)
        if tri:
            path = QPainterPath()
            path.moveTo(*tri[0])
            for pt in tri[1:]:
                path.lineTo(*pt)
            path.closeSubpath()
            item = QGraphicsPathItem(path)
            item.setPen(pen)
            item.setBrush(fill_brush)
            item.setParentItem(group)
        return group

    head_mode = getattr(style, 'arrow_head', 'closed')

    # shaft: trim both ends so shaft doesn't overdraw the arrow heads
    shaft_end_p2 = _shaft_end_point(x1, y1, x2, y2, style.width)
    shaft_end_p1 = _shaft_end_point(x2, y2, x1, y1, style.width)

    if style.is_wavy():
        shaft_points = _wave_points(
            shaft_end_p1[0], shaft_end_p1[1],
            shaft_end_p2[0], shaft_end_p2[1],
            amplitude=max(2.0, style.width * 0.9),
        )
    else:
        shaft_points = [shaft_end_p1, shaft_end_p2]

    shaft_pen = QPen(style.color, max(0.5, style.width))
    if style.dashes and not style.is_wavy():
        shaft_pen.setDashPattern([float(v) for v in style.dashes])
    shaft = QGraphicsPathItem(_path_from_points(shaft_points))
    shaft.setPen(shaft_pen)
    shaft.setBrush(QBrush(Qt.BrushStyle.NoBrush))
    shaft.setParentItem(group)

    head_pen = QPen(style.color, max(1.0, min(3.0, style.width * 0.22)))
    head_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    fill_brush = (QBrush(style.color)
                  if head_mode == 'closed'
                  and getattr(style, 'arrow_fill', 'filled') == 'filled'
                  and not style.is_wavy()
                  else QBrush(Qt.BrushStyle.NoBrush))

    # head at p2 end
    head2 = QGraphicsPathItem(_head_path(x1, y1, x2, y2, style.width, head_mode == 'closed'))
    head2.setPen(head_pen)
    head2.setBrush(fill_brush)
    head2.setParentItem(group)

    # head at p1 end (reverse direction)
    head1 = QGraphicsPathItem(_head_path(x2, y2, x1, y1, style.width, head_mode == 'closed'))
    head1.setPen(head_pen)
    head1.setBrush(fill_brush)
    head1.setParentItem(group)

    return group


def _arrow_fill_color(style):
    if getattr(style, 'arrow_head', 'closed') == 'open':
        return None
    if getattr(style, 'arrow_fill', 'filled') == 'filled':
        return style.fitz_color()
    return [1.0, 1.0, 1.0]


def _fusiform_body_pts(
    x1: float, y1: float, x2: float, y2: float,
    width: float,
    t_start: float = 0.0,
    t_end: float = 1.0,
    n: int = 28,
) -> list[tuple[float, float]]:
    """
    유선형(방추형) 화살축 폴리곤.
    t_start~t_end 범위에서 사인 곡선으로 굵기가 변함 (양 끝 → 0, 중앙 → max).
    Returns 닫힌 폴리곤 [(x,y)...] in FITZ 좌표.
    """
    dx, dy = x2 - x1, y2 - y1
    L = math.hypot(dx, dy)
    if L < 2.0:
        return []
    ux, uy = dx / L, dy / L
    nx, ny = -uy, ux  # 왼쪽 수직 방향

    max_half_w = width * 1.5  # 최대 반폭 (fitz 포인트)

    upper: list[tuple[float, float]] = []
    lower: list[tuple[float, float]] = []
    span = t_end - t_start

    for i in range(n + 1):
        t = t_start + span * i / n
        t_norm = (t - t_start) / span if span > 1e-9 else 0.0
        half_w = max_half_w * math.sin(math.pi * t_norm)
        cx = x1 + t * L * ux
        cy = y1 + t * L * uy
        upper.append((cx + nx * half_w, cy + ny * half_w))
        lower.append((cx - nx * half_w, cy - ny * half_w))

    return upper + list(reversed(lower))


def _arrow_head_poly_pts(
    x1: float, y1: float, x2: float, y2: float,
    width: float,
) -> list[tuple[float, float]]:
    """채워진 삼각 화살촉 폴리곤 [(x,y)...] in FITZ 좌표."""
    pts = _arrow_head_points(x1, y1, x2, y2, width)
    if pts is None:
        return []
    (ax1, ay1), (ax2, ay2) = pts
    return [(ax1, ay1), (x2, y2), (ax2, ay2)]


def _triangle_arrow_pts(
    x1: float, y1: float, x2: float, y2: float,
    width: float,
) -> list[tuple[float, float]]:
    """삼각형 화살표 폴리곤: 시작점(x1,y1)에서 넓고 끝점(x2,y2)이 꼭짓점."""
    dx, dy = x2 - x1, y2 - y1
    L = math.hypot(dx, dy)
    if L < 2.0:
        return []
    ux, uy = dx / L, dy / L
    nx, ny = -uy, ux
    half_w = max(width * 2.0, 6.0)
    return [
        (x1 + nx * half_w, y1 + ny * half_w),
        (x2, y2),
        (x1 - nx * half_w, y1 - ny * half_w),
    ]


def _block_arrow_pts(
    x1: float, y1: float, x2: float, y2: float,
    width: float,
) -> list[tuple[float, float]]:
    """?? + ??? ?? ??? ??? ??? ???."""
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length < 4.0:
        return []
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    shaft_half = max(width * 0.42, 2.2)
    head_len = min(max(width * 4.0, 16.0), max(10.0, length * 0.42))
    head_half = max(width * 1.35, shaft_half * 1.9, 7.0)
    base_x = x2 - ux * head_len
    base_y = y2 - uy * head_len
    return [
        (x1 + nx * shaft_half, y1 + ny * shaft_half),
        (base_x + nx * shaft_half, base_y + ny * shaft_half),
        (base_x + nx * head_half, base_y + ny * head_half),
        (x2, y2),
        (base_x - nx * head_half, base_y - ny * head_half),
        (base_x - nx * shaft_half, base_y - ny * shaft_half),
        (x1 - nx * shaft_half, y1 - ny * shaft_half),
    ]


def _block_double_arrow_pts(
    x1: float, y1: float, x2: float, y2: float,
    width: float,
) -> list[tuple[float, float]]:
    """? ?? ?? ???? ?? ?? ??? ???."""
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length < 8.0:
        return []
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    shaft_half = max(width * 0.42, 2.2)
    head_len = min(max(width * 3.6, 14.0), max(8.0, length * 0.28))
    head_half = max(width * 1.35, shaft_half * 1.9, 7.0)
    left_x = x1 + ux * head_len
    left_y = y1 + uy * head_len
    right_x = x2 - ux * head_len
    right_y = y2 - uy * head_len
    return [
        (x1, y1),
        (left_x + nx * head_half, left_y + ny * head_half),
        (left_x + nx * shaft_half, left_y + ny * shaft_half),
        (right_x + nx * shaft_half, right_y + ny * shaft_half),
        (right_x + nx * head_half, right_y + ny * head_half),
        (x2, y2),
        (right_x - nx * head_half, right_y - ny * head_half),
        (right_x - nx * shaft_half, right_y - ny * shaft_half),
        (left_x - nx * shaft_half, left_y - ny * shaft_half),
        (left_x - nx * head_half, left_y - ny * head_half),
    ]


def _wavy_arrow_strokes(x1: float, y1: float, x2: float, y2: float,
                        width: float,
                        head_mode: str) -> list[list[tuple[float, float]]]:
    shaft_end = _shaft_end_point(x1, y1, x2, y2, width)
    body = _wave_points(x1, y1, shaft_end[0], shaft_end[1], amplitude=max(2.0, width * 0.9))
    strokes = [body]
    points = _arrow_head_points(x1, y1, x2, y2, width)
    if points is None:
        return strokes
    (ax1, ay1), (ax2, ay2) = points
    tip = body[-1]
    if head_mode == 'open':
        strokes.append([(ax1, ay1), tip])
        strokes.append([tip, (ax2, ay2)])
    else:
        strokes.append([(ax1, ay1), tip, (ax2, ay2), (ax1, ay1)])
    return strokes


class LineTool(BaseTool):
    name = 'line'
    label = '??'
    cursor = Qt.CursorShape.CrossCursor
    shortcut = 'L'

    def __init__(self):
        self._start: QPointF | None = None
        self._preview = None

    def activate(self, view):
        super().activate(view)
        view.setDragMode(view.DragMode.NoDrag)

    def on_press(self, pos, event, view):
        self._start = pos
        style = tool_style(self.name)
        if style.is_wavy():
            item = QGraphicsPathItem()
            pen = QPen(style.color, max(0.5, style.width))
            item.setPen(pen)
        else:
            item = QGraphicsLineItem()
            w = style.width * 3.0 if style.is_emphasized() else style.width
            pen = QPen(style.color, max(0.5, w))
            if style.dashes:
                pen.setDashPattern([float(v) for v in style.dashes])
            item.setPen(pen)
        item.setZValue(10)
        view.scene().addItem(item)
        self._preview = item

    def on_move(self, pos, event, view):
        if not self._start or not self._preview:
            return
        style = tool_style(self.name)
        if style.is_wavy():
            self._preview.setPath(_path_from_points(_wave_points(self._start.x(), self._start.y(), pos.x(), pos.y(), amplitude=max(2.0, style.width * 0.9))))
        else:
            self._preview.setLine(self._start.x(), self._start.y(), pos.x(), pos.y())

    def on_release(self, pos, event, view):
        if not self._start:
            return
        preview = self._preview
        self._preview = None
        page_idx, p1 = resolve_page_and_fitz_pt(view, self._start)
        offset = view.page_offset(page_idx)
        p2 = scene_to_fitz_pt(pos, view.zoom(), offset)
        self._start = None
        if abs(p1.x - p2.x) < 2 and abs(p1.y - p2.y) < 2:
            if preview:
                view.scene().removeItem(preview)
            return
        style = tool_style(self.name)
        if style.is_wavy():
            pending = PendingAnnotation(
                uid=view.pending_layer().next_uid(),
                page_index=page_idx,
                tool_name=self.name,
                annot_type='ink',
                points=[_wave_points(p1.x, p1.y, p2.x, p2.y, amplitude=max(1.2, style.width * 0.6), wavelength=14.0)],
                stroke_color=style.fitz_color(),
                border_width=max(0.5, style.width),
                q_item=preview,
            )
            view.pending_layer().add(pending)
        else:
            w = style.width * 3.0 if style.is_emphasized() else style.width
            pending = PendingAnnotation(
                uid=view.pending_layer().next_uid(),
                page_index=page_idx,
                tool_name=self.name,
                annot_type='line',
                p1=p1,
                p2=p2,
                stroke_color=style.fitz_color(),
                border_width=max(0.5, w),
                dashes=style.dashes if style.dashes else None,
                line_end_start=0,
                line_end_end=0,
                q_item=preview,
            )
            view.pending_layer().add(pending)
        view.doc().mark_dirty()
        view.notify_pending_changed()


class ArrowTool(BaseTool):
    name = 'arrow'
    label = '???'
    cursor = Qt.CursorShape.CrossCursor
    shortcut = 'A'

    def __init__(self):
        self._start: QPointF | None = None
        self._preview: QGraphicsItemGroup | None = None

    def activate(self, view):
        super().activate(view)
        view.setDragMode(view.DragMode.NoDrag)

    def on_press(self, pos, event, view):
        self._start = pos
        item = QGraphicsItemGroup()
        item.setZValue(10)
        view.scene().addItem(item)
        self._preview = item

    def on_move(self, pos, event, view):
        if not self._start or not self._preview:
            return
        style = tool_style(self.name)
        _build_arrow_preview(self._preview, self._start.x(), self._start.y(), pos.x(), pos.y(), style)

    def on_release(self, pos, event, view):
        if not self._start:
            return
        preview = self._preview
        self._preview = None
        page_idx, p1 = resolve_page_and_fitz_pt(view, self._start)
        offset = view.page_offset(page_idx)
        p2 = scene_to_fitz_pt(pos, view.zoom(), offset)
        self._start = None
        if abs(p1.x - p2.x) < 2 and abs(p1.y - p2.y) < 2:
            if preview:
                view.scene().removeItem(preview)
            return
        style = tool_style(self.name)
        head_mode = getattr(style, 'arrow_head', 'closed')
        if style.is_emphasized():
            if preview:
                view.scene().removeItem(preview)
            tri = _block_arrow_pts(p1.x, p1.y, p2.x, p2.y, style.width)
            pending = PendingAnnotation(
                uid=view.pending_layer().next_uid(),
                page_index=page_idx,
                tool_name=self.name,
                annot_type='polygon',
                points=[tri] if tri else [],
                stroke_color=style.fitz_color(),
                fill_color=style.fitz_color(),
                border_width=max(0.5, style.width * 0.18),
            )
            view.pending_layer().add(pending)
            view.rebuild_pending_item(pending)
        elif style.is_wavy():
            pending = PendingAnnotation(
                uid=view.pending_layer().next_uid(),
                page_index=page_idx,
                tool_name=self.name,
                annot_type='ink',
                points=_wavy_arrow_strokes(p1.x, p1.y, p2.x, p2.y, style.width, head_mode),
                stroke_color=style.fitz_color(),
                border_width=max(0.5, style.width),
                q_item=preview,
            )
            view.pending_layer().add(pending)
        else:
            line_end = fitz.PDF_ANNOT_LE_OPEN_ARROW if head_mode == 'open' else fitz.PDF_ANNOT_LE_CLOSED_ARROW
            pending = PendingAnnotation(
                uid=view.pending_layer().next_uid(),
                page_index=page_idx,
                tool_name=self.name,
                annot_type='line',
                p1=p1,
                p2=p2,
                stroke_color=style.fitz_color(),
                fill_color=_arrow_fill_color(style),
                border_width=max(0.5, style.width),
                dashes=style.dashes if style.dashes else None,
                line_end_start=0,
                line_end_end=line_end,
                q_item=preview,
            )
            view.pending_layer().add(pending)
        view.doc().mark_dirty()
        view.notify_pending_changed()


class DoubleArrowTool(BaseTool):
    name = 'double_arrow'
    label = '\u2194 \uc591\ubc29\ud5a5 \ud654\uc0b4\ud45c'
    cursor = Qt.CursorShape.CrossCursor
    shortcut = None

    def __init__(self):
        self._start: QPointF | None = None
        self._preview: QGraphicsItemGroup | None = None

    def activate(self, view):
        super().activate(view)
        view.setDragMode(view.DragMode.NoDrag)

    def on_press(self, pos, event, view):
        self._start = pos
        item = QGraphicsItemGroup()
        item.setZValue(10)
        view.scene().addItem(item)
        self._preview = item

    def on_move(self, pos, event, view):
        if not self._start or not self._preview:
            return
        style = tool_style(self.name)
        _build_double_arrow_preview(
            self._preview,
            self._start.x(), self._start.y(),
            pos.x(), pos.y(),
            style,
        )

    def on_release(self, pos, event, view):
        if not self._start:
            return
        preview = self._preview
        self._preview = None
        page_idx, p1 = resolve_page_and_fitz_pt(view, self._start)
        offset = view.page_offset(page_idx)
        p2 = scene_to_fitz_pt(pos, view.zoom(), offset)
        self._start = None
        if abs(p1.x - p2.x) < 2 and abs(p1.y - p2.y) < 2:
            if preview:
                view.scene().removeItem(preview)
            return
        style = tool_style(self.name)
        head_mode = getattr(style, 'arrow_head', 'closed')
        if style.is_emphasized():
            if preview:
                view.scene().removeItem(preview)
            poly = _block_double_arrow_pts(p1.x, p1.y, p2.x, p2.y, style.width)
            pending = PendingAnnotation(
                uid=view.pending_layer().next_uid(),
                page_index=page_idx,
                tool_name=self.name,
                annot_type='polygon',
                points=[poly] if poly else [],
                stroke_color=style.fitz_color(),
                fill_color=style.fitz_color(),
                border_width=max(0.5, style.width * 0.18),
            )
            view.pending_layer().add(pending)
            view.rebuild_pending_item(pending)
        elif style.is_wavy():
            strokes_p2 = _wavy_arrow_strokes(p1.x, p1.y, p2.x, p2.y, style.width, head_mode)
            strokes_p1 = _wavy_arrow_strokes(p2.x, p2.y, p1.x, p1.y, style.width, head_mode)
            pending = PendingAnnotation(
                uid=view.pending_layer().next_uid(),
                page_index=page_idx,
                tool_name=self.name,
                annot_type='ink',
                points=strokes_p2 + strokes_p1[1:],
                stroke_color=style.fitz_color(),
                border_width=max(0.5, style.width),
                q_item=preview,
            )
            view.pending_layer().add(pending)
        else:
            line_end = (fitz.PDF_ANNOT_LE_OPEN_ARROW if head_mode == 'open'
                        else fitz.PDF_ANNOT_LE_CLOSED_ARROW)
            pending = PendingAnnotation(
                uid=view.pending_layer().next_uid(),
                page_index=page_idx,
                tool_name=self.name,
                annot_type='line',
                p1=p1,
                p2=p2,
                stroke_color=style.fitz_color(),
                fill_color=_arrow_fill_color(style),
                border_width=max(0.5, style.width),
                dashes=style.dashes if style.dashes else None,
                line_end_start=line_end,
                line_end_end=line_end,
                q_item=preview,
            )
            view.pending_layer().add(pending)
        view.doc().mark_dirty()
        view.notify_pending_changed()
