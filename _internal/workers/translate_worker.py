# workers/translate_worker.py — 번역 & 모델 다운로드 백그라운드 워커
from __future__ import annotations
import logging
from PySide6.QtCore import QRunnable, QObject, Signal

logger = logging.getLogger(__name__)


class TranslateSignals(QObject):
    """번역/다운로드 워커 공통 시그널."""
    progress = Signal(int, int)   # (완료 수, 전체 수)
    status   = Signal(str)        # 진행 상태 메시지
    finished = Signal(str)        # 완료 결과 텍스트
    error    = Signal(str)        # 오류 메시지


class TranslateWorker(QRunnable):
    """OCR 결과를 백그라운드에서 청크 단위로 번역한다."""

    def __init__(self, text: str, src_lang: str, tgt_lang: str, model_type: str):
        """
        Args:
            text:       OCR 결과 텍스트 (전처리 전)
            src_lang:   원본 언어 코드 ('en' | 'ko' | 'ja' | 'zh')
            tgt_lang:   대상 언어 코드
            model_type: 'nllb' | 'marian'
        """
        super().__init__()
        self.signals     = TranslateSignals()
        self._text       = text
        self._src        = src_lang
        self._tgt        = tgt_lang
        self._model_type = model_type
        self.setAutoDelete(True)

    def run(self):
        try:
            from utils.translator import clean_pdf_text, chunk_paragraphs, translate_chunk

            # 1) 전처리 — 페이지 번역 경로(PageTranslateWorker)와 동일한 함수 사용
            #    → OCR 패널에서 복사한 텍스트도 extract_page_text() 기반이므로 clean_pdf_text 충분
            self.signals.status.emit('텍스트 전처리 중…')
            cleaned = clean_pdf_text(self._text)
            chunks  = chunk_paragraphs(cleaned, max_chars=400)

            if not chunks:
                self.signals.error.emit('번역할 텍스트가 없습니다.')
                return

            total   = len(chunks)
            results = []

            # 2) 모델 첫 로딩 시 안내
            self.signals.status.emit(
                f'모델 로딩 중… (최초 1회 수십 초 소요, {total}개 청크 대기)'
            )

            # 3) 청크별 번역
            for i, chunk in enumerate(chunks):
                self.signals.status.emit(f'번역 중… ({i + 1}/{total})')
                self.signals.progress.emit(i, total)
                translated = translate_chunk(chunk, self._src, self._tgt, self._model_type)
                results.append(translated)

            self.signals.progress.emit(total, total)
            self.signals.finished.emit('\n\n'.join(results))

        except Exception as e:
            logger.exception('TranslateWorker 실패')
            self.signals.error.emit(str(e))


class PageTranslateWorker(QRunnable):
    """OCR + 번역 통합 워커.

    pages_data: list[tuple[int, str | np.ndarray]]
      str     → 이미 추출된 텍스트 (fast 모드)
      ndarray → 스캔 이미지 (Tesseract OCR 후 번역)
    """

    def __init__(self, pages_data, src: str, tgt: str, model_type: str,
                 ocr_lang: str = 'kor+eng'):
        super().__init__()
        self.signals = TranslateSignals()
        self._pages_data = pages_data   # list[(page_idx, str | np.ndarray)]
        self._src = src
        self._tgt = tgt
        self._model_type = model_type
        self._ocr_lang = ocr_lang
        self.setAutoDelete(True)

    def run(self):
        try:
            from utils.translator import (
                clean_pdf_text, clean_ocr_text, chunk_paragraphs, translate_chunk,
            )

            total_pages = len(self._pages_data)
            # (text, is_ocr) 쌍으로 수집
            page_entries: list[tuple[str, bool]] = []

            for step, (page_idx, data) in enumerate(self._pages_data):
                if isinstance(data, str):
                    # 텍스트 PDF — 이미 extract_page_text() 로 추출된 깨끗한 텍스트
                    self.signals.status.emit(
                        f'[{step + 1}/{total_pages}] 페이지 {page_idx + 1} 텍스트 준비 중…'
                    )
                    page_entries.append((data, False))
                else:
                    # 스캔 PDF — Tesseract OCR 수행
                    self.signals.status.emit(
                        f'[{step + 1}/{total_pages}] 페이지 {page_idx + 1} OCR 중…'
                    )
                    from workers.ocr_worker import _run_tesseract_ocr, _build_paragraphs
                    items = _run_tesseract_ocr(data, self._ocr_lang, 0.5)
                    page_entries.append((_build_paragraphs(items), True))

            # 경로별 전처리: 텍스트 PDF → clean_pdf_text, OCR → clean_ocr_text
            cleaned_pages = []
            for raw_text, is_ocr in page_entries:
                if not raw_text.strip():
                    continue
                cleaned_pages.append(
                    clean_ocr_text(raw_text) if is_ocr else clean_pdf_text(raw_text)
                )

            combined = '\n\n'.join(cleaned_pages)
            self.signals.status.emit('청크 분할 중…')
            chunks = chunk_paragraphs(combined, max_chars=400)

            if not chunks:
                self.signals.error.emit('번역할 텍스트가 없습니다.')
                return

            total_chunks = len(chunks)
            results = []
            self.signals.status.emit(f'모델 로딩 중… ({total_chunks}개 청크)')
            for i, chunk in enumerate(chunks):
                self.signals.status.emit(f'번역 중… ({i + 1}/{total_chunks})')
                self.signals.progress.emit(i, total_chunks)
                results.append(translate_chunk(chunk, self._src, self._tgt, self._model_type))

            self.signals.progress.emit(total_chunks, total_chunks)
            self.signals.finished.emit('\n\n'.join(results))

        except Exception as e:
            logger.exception('PageTranslateWorker 실패')
            self.signals.error.emit(str(e))


class DownloadModelWorker(QRunnable):
    """번역 모델을 HuggingFace Hub에서 다운로드한다 (최초 1회).

    다운로드된 모델은 ~/.cache/huggingface/hub/ 에 캐시되어
    이후 완전 오프라인으로 사용 가능하다.
    """

    def __init__(self, model_id: str, model_type: str = 'nllb'):
        """
        Args:
            model_id:   HuggingFace 모델 ID (예: 'facebook/nllb-200-distilled-600M')
            model_type: 'nllb' | 'marian'  (로딩 클래스 선택에 사용)
        """
        super().__init__()
        self.signals     = TranslateSignals()
        self._model_id   = model_id
        self._model_type = model_type
        self.setAutoDelete(True)

    def run(self):
        try:
            if self._model_type == 'nllb':
                self._download_nllb()
            elif self._model_type == 'marian':
                self._download_marian()
            else:
                raise ValueError(f'알 수 없는 모델 타입: {self._model_type!r}')

            self.signals.finished.emit(f'✅ 다운로드 완료: {self._model_id}')

        except Exception as e:
            logger.exception('DownloadModelWorker 실패')
            self.signals.error.emit(str(e))

    def _download_nllb(self):
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
        self.signals.status.emit('NLLB 토크나이저 다운로드 중…')
        AutoTokenizer.from_pretrained(self._model_id)
        self.signals.status.emit('NLLB 모델 다운로드 중… (약 1.2 GB, 잠시 기다려주세요)')
        AutoModelForSeq2SeqLM.from_pretrained(self._model_id)

    def _download_marian(self):
        from transformers import MarianMTModel, MarianTokenizer
        self.signals.status.emit(f'MarianMT 토크나이저 다운로드 중…')
        MarianTokenizer.from_pretrained(self._model_id)
        self.signals.status.emit(f'MarianMT 모델 다운로드 중… (약 300 MB)')
        MarianMTModel.from_pretrained(self._model_id)
