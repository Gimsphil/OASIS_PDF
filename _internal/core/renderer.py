# core/renderer.py — PageRenderer: fitz → QImage, LRU 캐시
from __future__ import annotations
from collections import OrderedDict
import logging
import fitz
from PySide6.QtGui import QImage
from utils.fitz_qt_bridge import render_page

logger = logging.getLogger('pdf_editor')


class PageRenderer:
    """
    fitz 페이지를 QImage로 렌더링하고 LRU 캐시로 관리.
    캐시 키: (page_index, zoom_100)  → zoom을 정수 %로 정규화

    ── CID 폰트 깨짐 방지 ──
    get_text() 호출은 MuPDF 내부 CID 폰트 상태를 문서 레벨에서 오염시킨다.
    오염된 Document로 get_pixmap()을 호출하면 한글 등이 □로 렌더링된다.

    해결: 렌더링 전용 분리 Document(_render_doc)를 유지한다.
      - _render_doc 에는 절대 get_text()를 호출하지 않는다.
      - 어노테이션 반영 후 invalidate() 시 메인 doc을 tobytes()로 직렬화해
        _render_doc을 새로 연다 → 오염 전 깨끗한 상태로 렌더링 가능.
    """

    def __init__(self, doc, cache_size: int = 12):
        self._doc        = doc        # PdfDocument
        self._cache_size = cache_size
        self._cache: OrderedDict[tuple, QImage] = OrderedDict()
        self._render_doc: fitz.Document | None = None   # 렌더링 전용

    # ── 렌더링 전용 문서 관리 ────────────────────────────────────────

    def _sync_render_doc(self):
        """메인 문서를 bytes로 복사해 렌더링 전용 문서를 재생성한다.

        garbage=0, deflate=False 옵션으로 압축/정리를 생략해 최대한 빠르게
        직렬화한다. 렌더링 doc이므로 파일 크기는 중요하지 않다.
        """
        try:
            if self._render_doc is not None:
                try:
                    self._render_doc.close()
                except Exception:
                    pass
                self._render_doc = None

            main = self._doc.fitz_doc()
            if main is None:
                return
            data = main.tobytes(garbage=0, deflate=False)
            self._render_doc = fitz.open(stream=data, filetype='pdf')
        except Exception as e:
            logger.warning('[Renderer] render_doc 동기화 실패: %s', e)
            self._render_doc = None

    def _render_page_obj(self, index: int) -> fitz.Page:
        """렌더링 전용 문서에서 페이지 객체를 반환한다.

        render_doc이 없거나 page_count가 다르면 자동으로 동기화한다.
        """
        main = self._doc.fitz_doc()
        need_sync = (
            self._render_doc is None
            or self._render_doc.is_closed
            or self._render_doc.page_count != main.page_count
        )
        if need_sync:
            self._sync_render_doc()

        if self._render_doc is not None:
            return self._render_doc[index]
        # 동기화 실패 시 메인 doc 폴백 (오염 위험 있지만 최후 수단)
        return self._doc.fitz_page(index)

    def close(self):
        """렌더링 전용 문서를 닫는다 (앱 종료 또는 문서 닫기 시 호출)."""
        if self._render_doc is not None:
            try:
                self._render_doc.close()
            except Exception:
                pass
            self._render_doc = None

    # ── 공개 API ─────────────────────────────────────────────────────

    def _key(self, index: int, zoom: float) -> tuple:
        return (index, round(zoom * 100))

    def get(self, index: int, zoom: float = 1.0) -> QImage:
        """캐시 우선 조회 후 렌더링."""
        k = self._key(index, zoom)
        if k in self._cache:
            self._cache.move_to_end(k)
            return self._cache[k]

        try:
            img = self._render(index, zoom)
        except MemoryError:
            logger.error('[Renderer] 페이지 %d 렌더 메모리 부족', index)
            img = self._blank_image(index, zoom)
        except Exception as e:
            logger.error('[Renderer] 페이지 %d 렌더 실패: %s', index, e)
            img = self._blank_image(index, zoom)
        self._cache[k] = img
        if len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return img

    def _render(self, index: int, zoom: float) -> QImage:
        page = self._render_page_obj(index)
        return render_page(page, zoom=zoom)

    def _blank_image(self, index: int, zoom: float) -> QImage:
        """렌더 실패 시 반환할 빈(연회색) 이미지."""
        try:
            page = self._render_page_obj(index)
            w = max(100, int(page.rect.width  * zoom))
            h = max(100, int(page.rect.height * zoom))
        except Exception:
            w, h = 595, 842
        img = QImage(w, h, QImage.Format.Format_RGB888)
        img.fill(0xEEEEEE)
        return img

    def invalidate(self, index: int):
        """특정 페이지 캐시 무효화 + 렌더링 문서 재동기화.

        어노테이션 변경 후 반드시 호출해야 한다.
        get_text() 오염을 차단하기 위해 render_doc을 새로 연다.
        """
        to_del = [k for k in self._cache if k[0] == index]
        for k in to_del:
            del self._cache[k]
        self._sync_render_doc()

    def invalidate_all(self):
        """전체 캐시 무효화 + 렌더링 문서 재동기화."""
        self._cache.clear()
        self._sync_render_doc()

    def thumb(self, index: int, width: int = 120) -> QImage:
        """썸네일용 소형 렌더링."""
        page = self._render_page_obj(index)
        pw   = page.rect.width
        zoom = width / pw if pw > 0 else 1.0
        return self.get(index, zoom)
