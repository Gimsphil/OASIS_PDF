from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import fitz


@dataclass
class PendingAnnotation:
    uid: int
    page_index: int
    tool_name: str
    annot_type: str

    fitz_rect: fitz.Rect | None = None
    points: list | None = None
    p1: fitz.Point | None = None
    p2: fitz.Point | None = None

    stroke_color: tuple | None = (0.0, 0.0, 0.0)
    fill_color: tuple | None = None
    opacity: float = 1.0
    border_width: float = 1.5
    dashes: list | None = None

    text: str = ''
    fontsize: float = 11.0
    fontname: str = 'Helv'
    fontfile: str = ''
    text_color: tuple = (0.0, 0.0, 0.0)
    text_align: int = 0
    stamp_index: int = 0
    line_end_start: int = 0
    line_end_end: int = 0
    image_path: str = ''
    rotation_deg: float = 0.0   # 이미지 어노테이션 회전 각도

    q_item: Any = field(default=None, repr=False)

    def bounding_fitz_rect(self) -> fitz.Rect | None:
        pad = max(4.0, float(self.border_width) * 2.0)
        if self.fitz_rect is not None:
            return fitz.Rect(
                self.fitz_rect.x0 - pad,
                self.fitz_rect.y0 - pad,
                self.fitz_rect.x1 + pad,
                self.fitz_rect.y1 + pad,
            )
        if self.p1 is not None and self.p2 is not None:
            extra = max(pad, float(self.border_width) * 5.0)
            return fitz.Rect(
                min(self.p1.x, self.p2.x) - extra,
                min(self.p1.y, self.p2.y) - extra,
                max(self.p1.x, self.p2.x) + extra,
                max(self.p1.y, self.p2.y) + extra,
            )
        if self.points:
            all_pts = [pt for stroke in self.points for pt in stroke]
            if all_pts:
                xs = [p[0] for p in all_pts]
                ys = [p[1] for p in all_pts]
                return fitz.Rect(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
        return None

    def move(self, dx: float, dy: float):
        if self.fitz_rect is not None:
            rect = self.fitz_rect
            self.fitz_rect = fitz.Rect(rect.x0 + dx, rect.y0 + dy, rect.x1 + dx, rect.y1 + dy)
        if self.p1 is not None:
            self.p1 = fitz.Point(self.p1.x + dx, self.p1.y + dy)
        if self.p2 is not None:
            self.p2 = fitz.Point(self.p2.x + dx, self.p2.y + dy)
        if self.points is not None:
            self.points = [[(x + dx, y + dy) for x, y in stroke] for stroke in self.points]

    def geometry_snapshot(self) -> dict:
        return {
            'fitz_rect':    fitz.Rect(self.fitz_rect) if self.fitz_rect is not None else None,
            'p1':           fitz.Point(self.p1.x, self.p1.y) if self.p1 is not None else None,
            'p2':           fitz.Point(self.p2.x, self.p2.y) if self.p2 is not None else None,
            'points':       [[(float(x), float(y)) for x, y in stroke] for stroke in self.points] if self.points is not None else None,
            'rotation_deg': self.rotation_deg,
        }

    def resize_from_snapshot(self, snapshot: dict, source_rect: fitz.Rect, target_rect: fitz.Rect):
        src_w = max(1e-6, float(source_rect.width))
        src_h = max(1e-6, float(source_rect.height))
        dst_w = max(1e-6, float(target_rect.width))
        dst_h = max(1e-6, float(target_rect.height))

        def map_xy(x: float, y: float) -> tuple[float, float]:
            rx = (x - source_rect.x0) / src_w
            ry = (y - source_rect.y0) / src_h
            return target_rect.x0 + rx * dst_w, target_rect.y0 + ry * dst_h

        snap_rect = snapshot.get('fitz_rect')
        if snap_rect is not None:
            self.fitz_rect = fitz.Rect(target_rect)
        else:
            self.fitz_rect = None

        snap_p1 = snapshot.get('p1')
        snap_p2 = snapshot.get('p2')
        if snap_p1 is not None:
            x, y = map_xy(snap_p1.x, snap_p1.y)
            self.p1 = fitz.Point(x, y)
        else:
            self.p1 = None
        if snap_p2 is not None:
            x, y = map_xy(snap_p2.x, snap_p2.y)
            self.p2 = fitz.Point(x, y)
        else:
            self.p2 = None

        snap_points = snapshot.get('points')
        if snap_points is not None:
            self.points = [
                [map_xy(float(x), float(y)) for x, y in stroke]
                for stroke in snap_points
            ]
        else:
            self.points = None

    def rotate_from_snapshot(self, snapshot: dict, cx: float, cy: float, angle_rad: float):
        """snapshot 기준으로 (cx,cy) 중심 angle_rad 만큼 회전 적용."""
        import math
        cos_a, sin_a = math.cos(angle_rad), math.sin(angle_rad)

        def rot(x: float, y: float) -> tuple[float, float]:
            dx, dy = x - cx, y - cy
            return cx + dx * cos_a - dy * sin_a, cy + dx * sin_a + dy * cos_a

        snap_p1 = snapshot.get('p1')
        snap_p2 = snapshot.get('p2')
        snap_rect = snapshot.get('fitz_rect')
        snap_pts = snapshot.get('points')

        if snap_p1 is not None:
            self.p1 = fitz.Point(*rot(snap_p1.x, snap_p1.y))
        if snap_p2 is not None:
            self.p2 = fitz.Point(*rot(snap_p2.x, snap_p2.y))

        if snap_pts is not None:
            self.points = [[rot(x, y) for x, y in stroke] for stroke in snap_pts]
        elif snap_rect is not None:
            if self.annot_type in ('image', 'freetext', 'text', 'direct_text'):
                # 회전 각도를 누적 저장하고 중심점만 이동 (polygon 변환 없음)
                prev_deg = snapshot.get('rotation_deg', 0.0)
                self.rotation_deg = prev_deg + math.degrees(angle_rad)
                orig_cx = (snap_rect.x0 + snap_rect.x1) / 2
                orig_cy = (snap_rect.y0 + snap_rect.y1) / 2
                new_cx, new_cy = rot(orig_cx, orig_cy)
                hw = snap_rect.width  / 2
                hh = snap_rect.height / 2
                self.fitz_rect = fitz.Rect(new_cx - hw, new_cy - hh,
                                           new_cx + hw, new_cy + hh)
            else:
                # 일반 rect → 4개 꼭짓점 회전 → polygon으로 변환
                x0, y0, x1, y1 = snap_rect.x0, snap_rect.y0, snap_rect.x1, snap_rect.y1
                corners = [rot(x0, y0), rot(x1, y0), rot(x1, y1), rot(x0, y1)]
                self.points = [corners]
                self.fitz_rect = None
                self.annot_type = 'polygon'

    def remove_from_scene(self):
        if self.q_item is not None:
            try:
                scene = self.q_item.scene()
                if scene is not None:
                    scene.removeItem(self.q_item)
            except RuntimeError:
                pass
            self.q_item = None

    def commit(self, page: fitz.Page):
        annot = None
        if self.annot_type == 'rect':
            annot = page.add_rect_annot(self.fitz_rect)
            annot.set_colors(stroke=self.stroke_color, fill=self.fill_color)
            annot.set_opacity(self.opacity)
            kwargs = {'width': max(0.1, self.border_width)}
            if self.dashes:
                kwargs['dashes'] = self.dashes
            annot.set_border(**kwargs)
        elif self.annot_type == 'ink':
            annot = page.add_ink_annot(self.points)
            annot.set_colors(stroke=self.stroke_color)
            kwargs = {'width': max(0.5, self.border_width)}
            if self.dashes:
                kwargs['dashes'] = self.dashes
            annot.set_border(**kwargs)
        elif self.annot_type == 'circle':
            annot = page.add_circle_annot(self.fitz_rect)
            annot.set_colors(stroke=self.stroke_color, fill=self.fill_color)
            kwargs = {'width': max(0.5, self.border_width)}
            if self.dashes:
                kwargs['dashes'] = self.dashes
            annot.set_border(**kwargs)
        elif self.annot_type == 'line':
            annot = page.add_line_annot(self.p1, self.p2)
            annot.set_colors(stroke=self.stroke_color, fill=self.fill_color)
            kwargs = {'width': max(0.5, self.border_width)}
            if self.dashes:
                kwargs['dashes'] = self.dashes
            annot.set_border(**kwargs)
            if self.line_end_start or self.line_end_end:
                annot.set_line_ends(self.line_end_start, self.line_end_end)
        elif self.annot_type == 'polygon':
            annot = page.add_polygon_annot(self.points[0] if self.points else [])
            annot.set_colors(stroke=self.stroke_color, fill=self.fill_color)
            annot.set_opacity(self.opacity)
            kwargs = {'width': max(0.5, self.border_width)}
            if self.dashes:
                kwargs['dashes'] = self.dashes
            annot.set_border(**kwargs)
        elif self.annot_type == 'freetext':
            annot = page.add_freetext_annot(
                self.fitz_rect,
                self.text,
                fontsize=self.fontsize,
                fontname=self.fontname,
                align=self.text_align,
                text_color=list(self.text_color),
                fill_color=None,
                border_color=None,
            )
            rot_deg = getattr(self, 'rotation_deg', 0.0)
            if rot_deg != 0.0:
                try:
                    annot.set_rotation(int(rot_deg) % 360)
                except Exception:
                    pass
        elif self.annot_type == 'text':
            annot = page.add_text_annot(fitz.Point(self.fitz_rect.x0, self.fitz_rect.y0), self.text, icon='Note')
            annot.set_colors(stroke=[1.0, 0.8, 0.0], fill=[1.0, 0.9, 0.0])
        elif self.annot_type == 'stamp':
            from tools.stamp_tool import STAMP_NAMES, _stamp_idx
            stamp_name = STAMP_NAMES[self.stamp_index] if self.stamp_index < len(STAMP_NAMES) else 'Draft'
            annot = page.add_stamp_annot(self.fitz_rect, stamp=_stamp_idx(stamp_name))
        elif self.annot_type == 'direct_text':
            import os as _os
            font_path = self.fontfile or ''
            font_name = self.fontname or 'KPBT'
            try:
                if font_path and _os.path.exists(font_path):
                    page.insert_textbox(
                        self.fitz_rect,
                        self.text,
                        fontfile=font_path,
                        fontname=font_name,
                        fontsize=self.fontsize,
                        color=list(self.text_color),
                        align=self.text_align,
                    )
                else:
                    page.insert_textbox(
                        self.fitz_rect,
                        self.text,
                        fontname=self.fontname or 'helv',
                        fontsize=self.fontsize,
                        color=list(self.text_color),
                        align=self.text_align,
                    )
            except Exception as exc:
                print(f'[PendingAnnotation] direct_text error: {exc}')
                raise
            return
        elif self.annot_type == 'image':
            try:
                img_path = self.image_path
                needs_pil = self.rotation_deg != 0.0 or self.opacity < 0.99
                if needs_pil:
                    from PIL import Image as _PILImage
                    import tempfile, os as _os
                    pil_img = _PILImage.open(img_path).convert('RGBA')
                    if self.rotation_deg != 0.0:
                        pil_img = pil_img.rotate(-self.rotation_deg, expand=True,
                                                 resample=_PILImage.BICUBIC)
                    if self.opacity < 0.99:
                        r, g, b, a = pil_img.split()
                        a = a.point(lambda x: int(x * self.opacity))
                        pil_img = _PILImage.merge('RGBA', (r, g, b, a))
                    tmp = tempfile.NamedTemporaryFile(
                        suffix='.png', delete=False,
                        dir=_os.path.dirname(img_path))
                    pil_img.save(tmp.name)
                    tmp.close()
                    img_path = tmp.name
                page.insert_image(self.fitz_rect, filename=img_path)
            except Exception as exc:
                print(f'[PendingAnnotation] image commit error: {exc}')
                raise
            return
        elif self.annot_type == 'image_bytes':
            try:
                image_bytes = getattr(self, '_image_bytes', None)
                if image_bytes:
                    page.insert_image(self.fitz_rect, stream=image_bytes)
                else:
                    print('[PendingAnnotation] image_bytes commit: _image_bytes \ub370\uc774\ud130 \uc5c6\uc74c')
            except Exception as exc:
                print(f'[PendingAnnotation] image_bytes commit error: {exc}')
                raise
            return
        elif self.annot_type == 'ink_outlined':
            # 유선형 폴리곤: 각 polygon을 채워진 polygon 어노테이션으로 커밋
            for poly_pts in (self.points or []):
                if not poly_pts or len(poly_pts) < 3:
                    continue
                annot = page.add_polygon_annot(poly_pts)
                annot.set_colors(stroke=self.stroke_color, fill=self.stroke_color)
                annot.set_border(width=0.3)
                annot.update()
            return

        if annot is not None:
            annot.update()


class PendingLayer:
    """Manage unsaved annotations per page."""

    def __init__(self):
        self._annots: list[PendingAnnotation] = []
        self._uid_counter = 0

    def next_uid(self) -> int:
        self._uid_counter += 1
        return self._uid_counter

    def add(self, pa: PendingAnnotation):
        self._annots.append(pa)

    def remove_uid(self, uid: int) -> PendingAnnotation | None:
        for index, annot in enumerate(self._annots):
            if annot.uid == uid:
                return self._annots.pop(index)
        return None

    def for_page(self, page_index: int) -> list[PendingAnnotation]:
        return [annot for annot in self._annots if annot.page_index == page_index]

    def all(self) -> list[PendingAnnotation]:
        return list(self._annots)

    def count(self) -> int:
        return len(self._annots)

    def clear_q_items(self):
        for annot in self._annots:
            annot.q_item = None

    def remove_all_from_scene_and_clear(self):
        for annot in self._annots:
            annot.remove_from_scene()
        self._annots.clear()

    def commit_all(self, fitz_doc: fitz.Document):
        committed: list[PendingAnnotation] = []
        failed: list[PendingAnnotation] = []
        remaining: list[PendingAnnotation] = []
        for annot in self._annots:
            try:
                page = fitz_doc.load_page(annot.page_index)
                annot.commit(page)
                annot.remove_from_scene()
                committed.append(annot)
            except Exception as exc:
                print(f'[PendingLayer] commit error uid={annot.uid}: {exc}')
                failed.append(annot)
                remaining.append(annot)
        self._annots = remaining
        return committed, failed
