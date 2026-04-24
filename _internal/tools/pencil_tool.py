from __future__ import annotations

import math

import fitz
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsPathItem

from tools.base_tool import BaseTool
from utils.annot_mapper import resolve_page_and_fitz_pt
from utils.annot_style import tool_style
from utils.pending_layer import PendingAnnotation

_ERASER_RADIUS = 10
_FITZ_INK_TYPE = 14  # PDF_ANNOT_INK


def _norm_pts(stroke) -> list[tuple[float, float]]:
    """stroke 점 목록을 (x, y) 튜플 리스트로 정규화."""
    result = []
    for pt in stroke:
        if hasattr(pt, 'x'):
            result.append((pt.x, pt.y))
        else:
            result.append((float(pt[0]), float(pt[1])))
    return result


def _resample_stroke_pts(pts: list[tuple], step: float) -> list[tuple]:
    """stroke 점을 step 간격으로 재샘플링."""
    if len(pts) < 2:
        return list(pts)
    result = [pts[0]]
    carry = 0.0
    for i in range(1, len(pts)):
        p0, p1 = pts[i - 1], pts[i]
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        seg_len = math.hypot(dx, dy)
        if seg_len < 1e-6:
            continue
        ux, uy = dx / seg_len, dy / seg_len
        d = step - carry
        while d < seg_len:
            result.append((p0[0] + ux * d, p0[1] + uy * d))
            d += step
        carry = max(0.0, d - seg_len)
    result.append(pts[-1])
    return result


def _hits_stroke(strokes: list, fx: float, fy: float, radius: float) -> bool:
    """stroke 목록 중 (fx, fy)에서 radius 이내에 점/선분이 있는지 검사."""
    r2 = radius * radius
    for stroke in strokes:
        pts = _norm_pts(stroke)
        for i, (x, y) in enumerate(pts):
            if (x - fx) ** 2 + (y - fy) ** 2 <= r2:
                return True
            if i > 0:
                px, py = pts[i - 1]
                dx, dy = x - px, y - py
                seg2 = dx * dx + dy * dy
                if seg2 > 0:
                    t = max(0.0, min(1.0, ((fx - px) * dx + (fy - py) * dy) / seg2))
                    cx, cy = px + t * dx, py + t * dy
                    if (cx - fx) ** 2 + (cy - fy) ** 2 <= r2:
                        return True
    return False


def _erode_strokes(strokes: list, fx: float, fy: float, radius: float) -> list[list[tuple]]:
    """지우개 원 안에 있는 구간만 제거하고 살아남은 sub-stroke 목록 반환."""
    r2 = radius * radius
    result = []
    for stroke in strokes:
        norm = _norm_pts(stroke)
        # 정밀한 교차 검출을 위해 밀도 높게 재샘플링
        dense = _resample_stroke_pts(norm, step=max(0.5, radius * 0.3))
        current: list[tuple] = []
        for pt in dense:
            if (pt[0] - fx) ** 2 + (pt[1] - fy) ** 2 <= r2:
                if len(current) >= 1:
                    result.append(current)
                current = []
            else:
                current.append(pt)
        if len(current) >= 1:
            result.append(current)
    return result


def _resample_points(points: list[QPointF], step: float = 4.0) -> list[QPointF]:
    if len(points) < 2:
        return list(points)
    sampled = [QPointF(points[0])]
    carry = 0.0
    for start, end in zip(points, points[1:]):
        dx = end.x() - start.x()
        dy = end.y() - start.y()
        seg_len = math.hypot(dx, dy)
        if seg_len < 1e-6:
            continue
        ux, uy = dx / seg_len, dy / seg_len
        dist = step - carry
        while dist < seg_len:
            sampled.append(QPointF(start.x() + ux * dist, start.y() + uy * dist))
            dist += step
        carry = max(0.0, dist - seg_len)
    if sampled[-1] != points[-1]:
        sampled.append(QPointF(points[-1]))
    return sampled


def _make_wavy_points(points: list[QPointF], amplitude: float = 4.0, wavelength: float = 22.0) -> list[QPointF]:
    base = _resample_points(points, step=max(3.0, wavelength / 5.0))
    if len(base) < 2:
        return base
    result: list[QPointF] = []
    distance = 0.0
    prev = base[0]
    for index, point in enumerate(base):
        if index > 0:
            distance += math.hypot(point.x() - prev.x(), point.y() - prev.y())
        prev_pt = base[index - 1] if index > 0 else point
        next_pt = base[index + 1] if index + 1 < len(base) else point
        dx = next_pt.x() - prev_pt.x()
        dy = next_pt.y() - prev_pt.y()
        length = math.hypot(dx, dy)
        if length < 1e-6:
            result.append(QPointF(point))
            prev = point
            continue
        nx, ny = -dy / length, dx / length
        offset = amplitude * math.sin((distance / wavelength) * 2 * math.pi)
        result.append(QPointF(point.x() + nx * offset, point.y() + ny * offset))
        prev = point
    return result


def _path_from_points(points: list[QPointF]) -> QPainterPath:
    path = QPainterPath()
    if not points:
        return path
    path.moveTo(points[0])
    for point in points[1:]:
        path.lineTo(point)
    return path


class PencilTool(BaseTool):
    name = 'pencil'
    label = '? ??'
    cursor = Qt.CursorShape.CrossCursor
    shortcut = 'P'

    def __init__(self):
        self._points: list[QPointF] = []
        self._preview: QGraphicsPathItem | None = None
        self._eraser_mode: bool = False
        self._eraser_cursor: QGraphicsEllipseItem | None = None

    @property
    def eraser_mode(self) -> bool:
        return self._eraser_mode

    @eraser_mode.setter
    def eraser_mode(self, val: bool):
        self._eraser_mode = val

    def activate(self, view):
        super().activate(view)
        view.setDragMode(view.DragMode.NoDrag)

    def deactivate(self, view):
        self._remove_eraser_cursor(view)
        super().deactivate(view)

    def _cursor_alive(self) -> bool:
        if self._eraser_cursor is None:
            return False
        try:
            self._eraser_cursor.scene()
            return True
        except RuntimeError:
            self._eraser_cursor = None
            return False

    def _remove_eraser_cursor(self, view):
        if not self._cursor_alive():
            self._eraser_cursor = None
            return
        try:
            scene = self._eraser_cursor.scene()
            if scene is not None:
                scene.removeItem(self._eraser_cursor)
        except Exception:
            pass
        self._eraser_cursor = None

    def _update_eraser_cursor(self, pos: QPointF, view):
        if not self._cursor_alive():
            self._eraser_cursor = None
        if self._eraser_cursor is None:
            size = _ERASER_RADIUS * view.zoom()
            item = QGraphicsEllipseItem(-size, -size, size * 2, size * 2)
            item.setPen(QPen(QColor(200, 50, 50), 1.5, Qt.PenStyle.DashLine))
            item.setZValue(200)
            view.scene().addItem(item)
            self._eraser_cursor = item
        try:
            size = _ERASER_RADIUS * view.zoom()
            self._eraser_cursor.setRect(-size, -size, size * 2, size * 2)
            self._eraser_cursor.setPos(pos)
        except RuntimeError:
            self._eraser_cursor = None

    def _erase_at(self, pos: QPointF, view):
        if not view.doc().is_open:
            return
        page_idx, fitz_pt = resolve_page_and_fitz_pt(view, pos)
        fx, fy = fitz_pt.x, fitz_pt.y
        layer = view.pending_layer()
        pending_changed = False

        # ── pending ink: 닿은 구간만 제거, 나머지는 분리된 stroke로 유지 ──
        for pa in list(layer.for_page(page_idx)):
            if pa.annot_type != 'ink' or not pa.points:
                continue
            if not _hits_stroke(pa.points, fx, fy, _ERASER_RADIUS):
                continue
            surviving = _erode_strokes(pa.points, fx, fy, _ERASER_RADIUS)
            pa.remove_from_scene()
            layer.remove_uid(pa.uid)
            for sub in surviving:
                new_pa = PendingAnnotation(
                    uid=layer.next_uid(),
                    page_index=pa.page_index,
                    tool_name=pa.tool_name,
                    annot_type='ink',
                    points=[sub],
                    stroke_color=pa.stroke_color,
                    border_width=pa.border_width,
                    dashes=pa.dashes,
                )
                layer.add(new_pa)
                view.rebuild_pending_item(new_pa)
            pending_changed = True

        if pending_changed:
            view.notify_pending_changed()

        # ── committed ink: 닿은 구간만 제거, 나머지는 새 annot으로 다시 추가 ──
        page = view.doc().fitz_page(page_idx)
        fitz_changed = False
        for annot in list(page.annots()):
            if annot.type[0] != _FITZ_INK_TYPE:
                continue
            strokes = [_norm_pts(s) for s in (annot.vertices or [])]
            if not _hits_stroke(strokes, fx, fy, _ERASER_RADIUS):
                continue
            stroke_color = annot.colors.get('stroke')
            border_width = annot.border.get('width', 1.0)
            border_dashes = annot.border.get('dashes')
            surviving = _erode_strokes(strokes, fx, fy, _ERASER_RADIUS)
            page.delete_annot(annot)
            for sub in surviving:
                new_annot = page.add_ink_annot([sub])
                if stroke_color:
                    new_annot.set_colors(stroke=stroke_color)
                new_annot.set_border(width=border_width, dashes=border_dashes)
                new_annot.update()
            fitz_changed = True

        if fitz_changed:
            view.doc().mark_dirty()
            self._eraser_cursor = None
            view.refresh_page()

    def on_press(self, pos, event, view):
        if self._eraser_mode:
            self._erase_at(pos, view)
            return
        self._points = [pos]
        style = tool_style(self.name)
        pen = QPen(style.color, max(0.5, style.width), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        if style.dashes and not style.is_wavy():
            pen.setDashPattern([float(v) for v in style.dashes])
        item = QGraphicsPathItem()
        item.setPen(pen)
        item.setZValue(10)
        view.scene().addItem(item)
        self._preview = item

    def on_move(self, pos, event, view):
        if self._eraser_mode:
            self._update_eraser_cursor(pos, view)
            if event.buttons() & Qt.MouseButton.LeftButton:
                self._erase_at(pos, view)
            return
        if not self._preview:
            return
        self._points.append(pos)
        style = tool_style(self.name)
        render_points = _make_wavy_points(self._points, amplitude=max(4.0, style.width * 1.4), wavelength=max(18.0, style.width * 7.0)) if style.is_wavy() else self._points
        self._preview.setPath(_path_from_points(render_points))

    def on_release(self, pos, event, view):
        if self._eraser_mode:
            return
        preview = self._preview
        self._preview = None
        if len(self._points) >= 2:
            style = tool_style(self.name)
            render_points = _make_wavy_points(self._points, amplitude=max(4.0, style.width * 1.4), wavelength=max(18.0, style.width * 7.0)) if style.is_wavy() else self._points
            zoom = view.zoom()
            page_idx = view.page_at_scene(self._points[0])
            offset = view.page_offset(page_idx)
            fitz_points = [((p.x() - offset.x()) / zoom, (p.y() - offset.y()) / zoom) for p in render_points]
            pending = PendingAnnotation(
                uid=view.pending_layer().next_uid(),
                page_index=page_idx,
                tool_name=self.name,
                annot_type='ink',
                points=[fitz_points],
                stroke_color=style.fitz_color(),
                border_width=max(0.5, style.width),
                dashes=style.dashes if (style.dashes and not style.is_wavy()) else None,
                q_item=preview,
            )
            view.pending_layer().add(pending)
            view.doc().mark_dirty()
            view.notify_pending_changed()
        elif preview:
            view.scene().removeItem(preview)
        self._points = []
