# core/document.py — PdfDocument: fitz.Document 래퍼
from __future__ import annotations
from pathlib import Path
import fitz
from PySide6.QtCore import QObject, Signal


class PdfDocument(QObject):
    # ── 시그널 ──────────────────────────────────────────────────────
    opened          = Signal(str)       # 파일 경로
    closed          = Signal()
    page_modified   = Signal(int)       # 변경된 페이지 인덱스
    structure_changed = Signal()        # 페이지 수/순서 변경
    saved           = Signal(str)       # 저장 경로

    def __init__(self, parent=None):
        super().__init__(parent)
        self._doc:  fitz.Document | None = None
        self._path: str = ''
        self._dirty: bool = False
        self._is_image: bool = False   # open_image()로 열린 경우 True
        # undo 스택: (page_idx, [xref, ...]) — 마지막 배치 어노테이션
        self._undo_stack: list[tuple[int, list[int]]] = []

    def push_undo(self, page_idx: int, xrefs: list[int]):
        """새 어노테이션 배치 후 undo 스택에 등록."""
        self._undo_stack.append((page_idx, list(xrefs)))
        if len(self._undo_stack) > 50:
            self._undo_stack.pop(0)

    def pop_undo(self) -> tuple[int, list[int]] | None:
        """undo 스택에서 꺼냄. 없으면 None."""
        return self._undo_stack.pop() if self._undo_stack else None

    def clear_undo(self):
        self._undo_stack.clear()

    # ── 기본 프로퍼티 ────────────────────────────────────────────────
    @property
    def is_open(self) -> bool:
        return self._doc is not None

    @property
    def is_image_doc(self) -> bool:
        """open_image()로 열린 이미지→PDF 문서 여부."""
        return self._is_image

    @property
    def path(self) -> str:
        return self._path

    @property
    def dirty(self) -> bool:
        return self._dirty

    def page_count(self) -> int:
        return self._doc.page_count if self._doc else 0

    def fitz_doc(self) -> fitz.Document:
        return self._doc

    def fitz_page(self, index: int) -> fitz.Page:
        return self._doc[index]

    # ── 열기 / 닫기 ──────────────────────────────────────────────────
    def open(self, path: str) -> bool:
        try:
            if self._doc:
                self._doc.close()
            self._doc  = fitz.open(path)
            self._path = path
            self._dirty = False
            self._is_image = False
            self.opened.emit(path)
            return True
        except Exception as e:
            print(f'[Document] open error: {e}')
            self._doc = None
            return False

    def open_image(self, path: str) -> bool:
        """이미지 파일(PNG/JPG 등)을 단일 페이지 PDF로 변환하여 로드.

        매우 긴 스크린샷도 페이지 크기 그대로 한 장으로 처리.
        저장 시 '다른 이름으로 저장'을 통해 PDF로 내보낼 수 있음.
        """
        try:
            if self._doc:
                self._doc.close()
            # fitz로 이미지를 열면 래스터 이미지 Document로 취급됨
            img_doc   = fitz.open(path)
            pdf_bytes = img_doc.convert_to_pdf()   # bytes 변환
            img_doc.close()
            # bytes 로 PDF 열기 (파일 없이 메모리 내 운영)
            self._doc   = fitz.open('pdf', pdf_bytes)
            # 경로를 비워 두면 저장 시 _save_as()로 분기됨
            self._path  = ''
            self._dirty = False   # 아무 편집 안 한 상태 → 닫을 때 경고 없음
            self._is_image = True
            # opened 시그널에는 원본 이미지 경로 전달 (제목 표시용)
            self.opened.emit(path)
            return True
        except Exception as e:
            print(f'[Document] open_image error: {e}')
            self._doc = None
            return False

    def new_empty(self):
        """빈 새 문서 생성"""
        if self._doc:
            self._doc.close()
        self._doc   = fitz.open()
        self._doc.new_page()
        self._path  = ''
        self._dirty = True
        self._is_image = False
        self.opened.emit('')

    def close(self):
        if self._doc:
            self._doc.close()
            self._doc  = None
            self._path = ''
            self._dirty = False
            self.closed.emit()

    # ── 저장 ─────────────────────────────────────────────────────────
    def save(self, path: str = '', garbage: int = 4,
             deflate: bool = True):
        if not self._doc:
            return
        out = path or self._path
        if not out:
            raise ValueError('저장 경로를 지정하세요.')
        # PyMuPDF는 열린 파일과 같은 경로로 doc.save() 호출 시
        # "can't save to input file" 예외를 발생시킨다.
        # 같은 경로 저장은 tobytes() → 직접 쓰기로 우회.
        src = Path(self._path).resolve() if self._path else None
        same = src is not None and Path(out).resolve() == src
        if same:
            data = self._doc.tobytes(garbage=garbage, deflate=deflate,
                                     deflate_images=True)
            Path(out).write_bytes(data)
        else:
            self._doc.save(out, garbage=garbage, deflate=deflate,
                           deflate_images=True)
        self._path  = out
        self._dirty = False
        self.saved.emit(out)

    def save_copy(self, path: str):
        """현재 경로 변경 없이 사본 저장"""
        if self._doc:
            self._doc.save(path, garbage=4, deflate=True)

    # ── 페이지 관리 ──────────────────────────────────────────────────
    def insert_blank_page(self, at: int,
                          width: float = 595, height: float = 842):
        self._doc.new_page(pno=at, width=width, height=height)
        self._dirty = True
        self.structure_changed.emit()

    def insert_page_from_pdf(self, at: int, src_path: str,
                              src_page: int = 0):
        src = fitz.open(src_path)
        self._doc.insert_pdf(src, from_page=src_page,
                              to_page=src_page, start_at=at)
        src.close()
        self._dirty = True
        self.structure_changed.emit()

    def insert_image_as_page(self, at: int, img_path: str):
        """이미지 한 장 → 새 페이지로 삽입 (긴 스크린샷 지원)"""
        img = fitz.open(img_path)
        img_rect = img[0].rect
        page = self._doc.new_page(pno=at,
                                   width=img_rect.width,
                                   height=img_rect.height)
        page.insert_image(img_rect, filename=img_path)
        img.close()
        self._dirty = True
        self.structure_changed.emit()

    def delete_page(self, index: int):
        self._doc.delete_page(index)
        self._dirty = True
        self.structure_changed.emit()

    def move_page(self, from_idx: int, to_idx: int):
        self._doc.move_page(from_idx, to_idx)
        self._dirty = True
        self.structure_changed.emit()

    def rotate_page(self, index: int, degrees: int):
        page = self._doc[index]
        page.set_rotation((page.rotation + degrees) % 360)
        self._dirty = True
        self.page_modified.emit(index)

    def crop_page(self, index: int, rect: fitz.Rect):
        page = self._doc[index]
        page.set_cropbox(rect)
        self._dirty = True
        self.page_modified.emit(index)

    def mark_dirty(self):
        """어노테이션 직접 수정 후 dirty 플래그 설정."""
        self._dirty = True

    def delete_annotation(self, page_idx: int, annot: fitz.Annot):
        page = self._doc[page_idx]
        page.delete_annot(annot)
        self._dirty = True
        self.page_modified.emit(page_idx)
