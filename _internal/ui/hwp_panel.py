# ui/hwp_panel.py — HWP 파일 뷰어/에디터 패널 (rhwp-studio WASM)
from __future__ import annotations
import os
import sys
import shutil
import base64
import html
import json
import logging
import subprocess
import tempfile
from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton,
    QFileDialog, QMessageBox,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import (
    QWebEngineUrlSchemeHandler,
    QWebEngineProfile,
    QWebEngineUrlRequestJob,
    QWebEngineScript,
)
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtCore import (
    QObject, Signal, Slot,
    QByteArray, QBuffer, QIODevice, QUrl,
    QMetaObject, Qt as _Qt, Q_ARG,
)

logger = logging.getLogger('pdf_editor')

# hwp_studio/ 경로 (이 파일 기준 ../hwp_studio)
_STUDIO_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), '..', 'hwp_studio')
)
# PyInstaller 패키징 환경 대응
if getattr(__import__('sys'), 'frozen', False):
    import sys as _sys
    _STUDIO_DIR = os.path.join(_sys._MEIPASS, 'hwp_studio')

_MIME_MAP = {
    '.html': b'text/html; charset=utf-8',
    '.js':   b'text/javascript',
    '.wasm': b'application/wasm',
    '.css':  b'text/css',
    '.json': b'application/json',
    '.png':  b'image/png',
    '.svg':  b'image/svg+xml',
    '.ico':  b'image/x-icon',
    '.woff2': b'font/woff2',
    '.woff':  b'font/woff',
    '.ttf':   b'font/ttf',
    '.hwp':   b'application/x-hwp',
    '.hwpx':  b'application/hwp+zip',
}


# ── DOCX → HWP 변환 (LibreOffice) ──────────────────────────────────────

class _DocxConvertError(Exception):
    """DOCX 변환 불가 예외 (LibreOffice 미설치 등)."""


def _find_soffice() -> str | None:
    """LibreOffice/soffice 실행 파일 경로를 찾는다."""
    # Windows 기본 설치 경로
    win_candidates = [
        r'C:\Program Files\LibreOffice\program\soffice.exe',
        r'C:\Program Files (x86)\LibreOffice\program\soffice.exe',
    ]
    if sys.platform == 'win32':
        for p in win_candidates:
            if os.path.isfile(p):
                return p
    # PATH 탐색
    return shutil.which('soffice') or shutil.which('libreoffice')


def _convert_docx_to_hwp(docx_path: str) -> tuple[bytes, str]:
    """DOCX 파일을 HWPX로 변환하여 (bytes, 파일명) 반환.

    LibreOffice의 HWP/HWPX 내보내기 필터(writer_hwp_WriterFilter)는
    현재 버전에서 내보내기가 지원되지 않으므로 (오류 0x81a),
    python-docx로 텍스트/단락을 추출하고 HWPX 템플릿에 삽입하는 방식을 사용한다.
    """
    logger.debug('[HwpBridge] DOCX → HWPX 변환 시작: %s', docx_path)
    return _convert_docx_to_hwpx_basic(docx_path)


def _convert_docx_to_hwpx_basic(docx_path: str) -> tuple[bytes, str]:
    """python-docx로 텍스트 추출 → HWPX 생성 (서식 손실, 텍스트 보존).

    form-002.hwpx 템플릿의 XML 구조를 그대로 유지하고
    </hs:sec> 직전에 새 단락들을 삽입한다.
    (XML을 처음부터 재구성하면 namespaces/secPr 구조가 깨질 수 있으므로
     템플릿에 직접 삽입하는 방식을 사용한다.)
    """
    try:
        from docx import Document as DocxDocument
    except ImportError:
        raise _DocxConvertError(
            'DOCX 변환에 필요한 python-docx 라이브러리가 없습니다.\n'
            'pip install python-docx 를 실행해주세요.'
        )

    import zipfile, io

    # ── DOCX 파싱: 단락 + 표 텍스트 수집 ──
    docx_doc = DocxDocument(docx_path)
    para_texts: list[str] = []
    for para in docx_doc.paragraphs:
        para_texts.append(para.text)
    for table in docx_doc.tables:
        for row in table.rows:
            row_text = '\t'.join(c.text for c in row.cells if c.text.strip())
            if row_text:
                para_texts.append(row_text)

    # ── HWPX 템플릿 로드 ──
    template_path = os.path.join(_STUDIO_DIR, 'samples', 'form-002.hwpx')
    if not os.path.isfile(template_path):
        raise _DocxConvertError(
            'HWPX 템플릿(samples/form-002.hwpx)을 찾을 수 없습니다.'
        )

    with zipfile.ZipFile(template_path) as tmpl:
        header_xml    = tmpl.read('Contents/header.xml')
        version_xml   = tmpl.read('version.xml')
        container_xml = tmpl.read('META-INF/container.xml')
        manifest_xml  = tmpl.read('META-INF/manifest.xml')
        content_hpf   = tmpl.read('Contents/content.hpf')
        section_tmpl  = tmpl.read('Contents/section0.xml').decode('utf-8')

    # ── 단락 XML 생성 ──
    def _esc(s: str) -> str:
        return (s.replace('&', '&amp;')
                 .replace('<', '&lt;')
                 .replace('>', '&gt;')
                 .replace('"', '&quot;'))

    body_paras_xml = ''.join(
        f'<hp:p id="{i + 200}" paraPrIDRef="0" styleIDRef="0"'
        f' pageBreak="0" columnBreak="0" merged="0">'
        f'<hp:run charPrIDRef="0"><hp:t>{_esc(text)}</hp:t></hp:run>'
        f'</hp:p>'
        for i, text in enumerate(para_texts)
    )

    # ── 템플릿 section0.xml 의 섹션 껍데기만 유지하고 본문은 교체 ──
    open_at = section_tmpl.find('<hs:sec')
    close_tag = '</hs:sec>'
    open_end = section_tmpl.find('>', open_at)
    close_at = section_tmpl.rfind(close_tag)
    secpr_start = section_tmpl.find('<hp:secPr')
    secpr_end = section_tmpl.find('</hp:secPr>', secpr_start)
    if (
        open_at == -1 or open_end == -1 or close_at == -1
        or secpr_start == -1 or secpr_end == -1
    ):
        raise _DocxConvertError('HWPX 템플릿 section0.xml 구조를 해석할 수 없습니다.')
    secpr_xml = section_tmpl[secpr_start:secpr_end + len('</hp:secPr>')]
    layout_xml = (
        '<hp:p id="100" paraPrIDRef="0" styleIDRef="0"'
        ' pageBreak="0" columnBreak="0" merged="0">'
        f'<hp:run charPrIDRef="0">{secpr_xml}</hp:run>'
        '</hp:p>'
    )
    new_section_xml = (
        section_tmpl[:open_end + 1] + layout_xml + body_paras_xml + close_tag
    ).encode('utf-8')

    # ── HWPX ZIP 조립 ──
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('mimetype',                'application/hwp+zip',
                    compress_type=zipfile.ZIP_STORED)
        zf.writestr('version.xml',             version_xml)
        zf.writestr('META-INF/container.xml',  container_xml)
        zf.writestr('META-INF/manifest.xml',   manifest_xml)
        zf.writestr('Contents/content.hpf',    content_hpf)
        zf.writestr('Contents/header.xml',     header_xml)
        zf.writestr('Contents/section0.xml',   new_section_xml)
        zf.writestr('Preview/PrvText.txt',
                    '\n'.join(para_texts).encode('utf-8'))

    stem = Path(docx_path).stem
    data = buf.getvalue()
    logger.info('[HwpBridge] python-docx 텍스트 변환 완료: %s.hwpx (%d bytes, %d단락)',
                stem, len(data), len(para_texts))
    return data, stem + '.hwpx'


# ── 커스텀 URL 스킴 핸들러 ──────────────────────────────────────────────

class HwpSchemeHandler(QWebEngineUrlSchemeHandler):
    """hwpapp:// 스킴으로 hwp_studio/ 정적 파일을 서빙한다.

    WASM 실행에 필요한 application/wasm MIME 타입과
    Cross-Origin 관련 설정을 포함한다.
    """

    def requestStarted(self, request: QWebEngineUrlRequestJob):
        url      = request.requestUrl()
        rel_path = url.path().lstrip('/')
        if not rel_path:
            rel_path = 'index.html'

        file_path = os.path.join(_STUDIO_DIR, rel_path)

        if not os.path.isfile(file_path):
            logger.warning('[HwpScheme] 파일 없음: %s', file_path)
            request.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return

        ext  = Path(file_path).suffix.lower()
        mime = _MIME_MAP.get(ext, b'application/octet-stream')

        try:
            with open(file_path, 'rb') as f:
                data = f.read()

            buf = QBuffer(request)   # parent = request → 수명 자동 관리
            buf.setData(QByteArray(data))
            buf.open(QIODevice.OpenMode.ReadOnly)
            request.reply(mime, buf)

        except Exception as e:
            logger.error('[HwpScheme] 파일 읽기 오류 %s: %s', file_path, e)
            request.fail(QWebEngineUrlRequestJob.Error.RequestFailed)


# ── Python ↔ JS 브리지 ──────────────────────────────────────────────────

class HwpBridge(QObject):
    """QWebChannel 브리지 객체.

    Python → JS : openHwpFile(base64_data, filename)
    JS → Python : editorReady() / requestSave() / requestSaveAs() / reportError()
    """

    # ── Python → JS 시그널 ──
    openHwpFile = Signal(str, str)   # (base64_bytes, filename)

    def __init__(self, parent: 'HwpPanel'):
        super().__init__(parent)
        self._panel     = parent
        self._file_path = ''          # 현재 열린 파일 경로
        self._ready     = False
        self._pending   = None        # 준비 전에 요청된 파일 경로

    # ── JS → Python 슬롯 ──

    @Slot()
    def editorReady(self):
        """JS WASM 초기화 완료 → 대기 중인 파일 로드."""
        self._ready = True
        logger.debug('[HwpBridge] 에디터 준비 완료')
        if self._pending:
            path, self._pending = self._pending, None
            self._do_load(path)

    @Slot(str, str)
    def requestSave(self, b64: str, filename: str):
        """현재 파일에 덮어쓰기 저장."""
        if not self._file_path:
            self.requestSaveAs(b64, filename)
            return
        self._write_bytes(b64, self._file_path)

    @Slot(str)
    def receivePdfExportPayload(self, payload: str):
        self._panel._receive_pdf_export_payload(payload)

    @Slot(str, str)
    def requestSaveAs(self, b64: str, suggested: str):
        """다른 이름으로 저장 (파일 다이얼로그)."""
        init_path = suggested if os.path.isabs(suggested) else os.path.join(
            os.path.expanduser('~'), suggested
        )
        path, _ = QFileDialog.getSaveFileName(
            self._panel, '다른 이름으로 저장', init_path,
            'HWP 파일 (*.hwp);;HWPX 파일 (*.hwpx);;모든 파일 (*)'
        )
        if path:
            self._write_bytes(b64, path)
            self._file_path = path

    @Slot()
    def requestOpen(self):
        """JS 파일 열기 요청 → Python 파일 다이얼로그 표시.

        HWP, HWPX, DOCX 파일을 선택할 수 있다.
        DOCX는 자동으로 HWPX로 변환해서 에디터에 로드한다.
        """
        path, _ = QFileDialog.getOpenFileName(
            self._panel,
            '파일 열기',
            '',
            'HWP/DOCX 파일 (*.hwp *.hwpx *.docx);;'
            'HWP 파일 (*.hwp *.hwpx);;'
            'Word 파일 (*.docx);;'
            '모든 파일 (*)',
        )
        if path:
            self.load_file(path)

    @Slot(str)
    def reportError(self, msg: str):
        """JS에서 오류 보고."""
        logger.error('[HwpPanel JS 오류] %s', msg)
        QMessageBox.critical(self._panel, 'HWP 오류', msg)

    # ── 내부 헬퍼 ──

    def load_file(self, path: str):
        """외부에서 HWP 파일 로드 요청. 에디터가 준비되면 로드."""
        self._file_path = path
        if self._ready:
            self._do_load(path)
        else:
            self._pending = path

    def _do_load(self, path: str):
        try:
            ext = Path(path).suffix.lower()
            if ext == '.docx':
                data, fname = _convert_docx_to_hwp(path)
            else:
                with open(path, 'rb') as f:
                    data = f.read()
                fname = Path(path).name

            b64 = base64.b64encode(data).decode('ascii')
            logger.debug('[HwpBridge] 파일 로드: %s (%d bytes)', fname, len(data))
            self.openHwpFile.emit(b64, fname)
        except _DocxConvertError as e:
            logger.warning('[HwpBridge] DOCX 변환 불가: %s', e)
            QMessageBox.warning(
                self._panel,
                'DOCX 열기',
                str(e),
            )
        except Exception as e:
            logger.error('[HwpBridge] 파일 읽기 오류: %s', e)
            QMessageBox.critical(self._panel, 'HWP 파일 열기 오류', str(e))

    def _write_bytes(self, b64: str, path: str):
        try:
            data = base64.b64decode(b64)
            with open(path, 'wb') as f:
                f.write(data)
            logger.info('[HwpBridge] 저장 완료: %s', path)
        except Exception as e:
            logger.error('[HwpBridge] 저장 오류: %s', e)
            QMessageBox.critical(self._panel, '저장 오류', str(e))


# ── HWP 패널 위젯 ────────────────────────────────────────────────────────

class HwpPanel(QWidget):
    """HWP/DOCX 파일을 rhwp-studio WASM 에디터로 표시/편집하는 패널.

    메인 창의 탭으로 삽입되어 PDF 탭과 나란히 사용된다.

    시그널:
        pdf_export_ready(str) — PDF 변환 완료 시 PDF 파일 경로를 emit
    """

    # 싱글턴 스킴 핸들러 (프로파일당 한 번만 설치)
    _scheme_handler: HwpSchemeHandler | None = None

    # PDF 변환 완료 → 메인 창에서 받아서 새 탭으로 열기
    pdf_export_ready = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 상단 Python 툴바 (얇은 행) ────────────────────────────────
        bar = QWidget()
        bar.setFixedHeight(34)
        bar.setStyleSheet(
            'QWidget { background: #2a2a3e; border-bottom: 1px solid #3a3a5e; }'
            'QLabel  { color: #a6adc8; font-size: 12px; background: transparent; }'
            'QPushButton { color: #cdd6f4; background: #3a3a5e; border: none;'
            '  border-radius: 4px; padding: 3px 10px; font-size: 12px; }'
            'QPushButton:hover { background: #4a4a6e; }'
            'QPushButton:pressed { background: #2a2a5e; }'
        )
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(10, 2, 10, 2)
        bar_lay.setSpacing(8)

        self._path_lbl = QLabel('준비 중…')
        self._path_lbl.setMaximumWidth(500)
        bar_lay.addWidget(self._path_lbl)
        bar_lay.addStretch()

        self._pdf_btn = QPushButton('📤  PDF 편집기로 보내기')
        self._pdf_btn.setToolTip(
            '현재 문서의 모든 페이지를 PDF로 변환한 후\n'
            'PDF 편집기의 새 탭에서 엽니다.\n'
            '(편집 내용을 먼저 Ctrl+S로 저장하세요)'
        )
        self._pdf_btn.setEnabled(False)   # 파일 로드 후 활성화
        self._pdf_btn.clicked.connect(self._on_export_pdf)
        bar_lay.addWidget(self._pdf_btn)
        self._print_view = None
        self._pending_pdf_export_path = ''

        root.addWidget(bar)

        # ── WebEngine 뷰 ───────────────────────────────────────────────
        self._view = QWebEngineView(self)
        page = self._view.page()

        # ── 커스텀 스킴 핸들러 설치 (최초 1회) ──
        profile = QWebEngineProfile.defaultProfile()
        if HwpPanel._scheme_handler is None:
            HwpPanel._scheme_handler = HwpSchemeHandler()
            profile.installUrlSchemeHandler(b'hwpapp', HwpPanel._scheme_handler)
            logger.debug('[HwpPanel] hwpapp:// 스킴 핸들러 설치')

        # ── qwebchannel.js 주입 ──
        qwc_script = QWebEngineScript()
        qwc_script.setName('qwebchannel_inject')
        qwc_script.setSourceUrl(QUrl('qrc:///qtwebchannel/qwebchannel.js'))
        qwc_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        qwc_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        page.scripts().insert(qwc_script)

        # ── QWebChannel 설정 ──
        self._bridge = HwpBridge(self)
        self._channel = QWebChannel(page)
        self._channel.registerObject('hwpBridge', self._bridge)
        page.setWebChannel(self._channel)

        root.addWidget(self._view)

        # rhwp-studio 로드
        self._view.setUrl(QUrl('hwpapp://host/index.html'))

    # ── 공개 API ──

    def load_file(self, path: str):
        """HWP/HWPX/DOCX 파일을 로드한다."""
        self._bridge.load_file(path)
        name = Path(path).name
        self._path_lbl.setText(f'📝  {name}')
        self._pdf_btn.setEnabled(True)

    def current_path(self) -> str:
        """현재 열린 파일 경로."""
        return self._bridge._file_path

    def is_open(self) -> bool:
        return bool(self._bridge._file_path)

    def dispose(self):
        """탭 제거 전에 WebEngine/WebChannel 연결을 끊는다."""
        try:
            self._pdf_btn.setEnabled(False)
        except Exception:
            pass
        try:
            self._view.stop()
            page = self._view.page()
            if page is not None:
                page.setWebChannel(None)
                page.setUrl(QUrl('about:blank'))
        except Exception:
            pass

    # ── PDF 내보내기 ───────────────────────────────────────────────────

    def _on_export_pdf(self):
        """전체 HWP 페이지 SVG를 인쇄용 HTML로 만들어 PDF로 출력."""
        src = self._bridge._file_path
        if not src:
            QMessageBox.warning(self, '경고', '열린 파일이 없습니다.')
            return

        stem = Path(src).stem
        pdf_path = os.path.join(
            tempfile.gettempdir(),
            f'hwp2pdf_{stem}_{os.getpid()}.pdf'
        )
        self._pdf_btn.setEnabled(False)
        self._pdf_btn.setText('⏳  변환 중…')
        self._pending_pdf_export_path = pdf_path

        page = self._view.page()
        script = r"""
(async () => {
  const getBridge = () => new Promise((resolve, reject) => {
    if (!window.qt || !window.QWebChannel) {
      reject('QWebChannel을 사용할 수 없습니다.');
      return;
    }
    new window.QWebChannel(window.qt.webChannelTransport, channel => {
      const bridge = channel.objects.hwpBridge;
      if (!bridge) reject('Python 브리지를 찾을 수 없습니다.');
      else resolve(bridge);
    });
  });
  const bridge = await getBridge();
  const send = payload => bridge.receivePdfExportPayload(JSON.stringify(payload));
  const call = (method, params = {}) => new Promise((resolve, reject) => {
    const id = 'pdf-export-' + Date.now() + '-' + Math.random().toString(16).slice(2);
    const timer = setTimeout(() => {
      window.removeEventListener('message', onMessage);
      reject('HWP 페이지 데이터를 가져오지 못했습니다.');
    }, 30000);
    function onMessage(event) {
      const data = event.data || {};
      if (data.type !== 'rhwp-response' || data.id !== id) return;
      clearTimeout(timer);
      window.removeEventListener('message', onMessage);
      if (data.error) reject(data.error);
      else resolve(data.result);
    }
    window.addEventListener('message', onMessage);
    window.postMessage({type: 'rhwp-request', id, method, params}, '*');
  });
  const pageCount = await call('pageCount');
  const svgs = [];
  for (let i = 0; i < pageCount; i++) {
    svgs.push(await call('getPageSvg', {page: i}));
  }
  send({pageCount, svgs});
})().catch(async err => {
  try {
    const bridge = await new Promise((resolve, reject) => {
      if (!window.qt || !window.QWebChannel) {
        reject(err);
        return;
      }
      new window.QWebChannel(window.qt.webChannelTransport, channel => {
        resolve(channel.objects.hwpBridge);
      });
    });
    bridge.receivePdfExportPayload(JSON.stringify({error: String(err)}));
  } catch (_) {}
})
"""
        page.runJavaScript(script)

    def _receive_pdf_export_payload(self, payload_text: str):
        pdf_path = self._pending_pdf_export_path
        self._pending_pdf_export_path = ''
        try:
            if not pdf_path:
                raise RuntimeError('PDF 출력 경로가 없습니다.')
            payload = json.loads(payload_text)
            if payload.get('error'):
                raise RuntimeError(str(payload['error']))
            self._print_hwp_pages_to_pdf(payload, pdf_path)
        except Exception as e:
            self._show_convert_error(str(e))

    def _print_hwp_pages_to_pdf(self, payload, pdf_path: str):
        try:
            if not isinstance(payload, dict):
                raise RuntimeError('HWP 페이지 데이터를 가져오지 못했습니다.')
            svgs = payload.get('svgs') or []
            if not svgs:
                raise RuntimeError('출력할 HWP 페이지가 없습니다.')
            title = html.escape(Path(self._bridge._file_path).name or 'document')
            pages = '\n'.join(f'<div class="page">{svg}</div>' for svg in svgs)
            doc_html = f'''<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>{title}</title>
<style>
  @page {{ size: A4; margin: 0; }}
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ background: #fff; }}
  .page {{ page-break-after: always; width: 210mm; height: 297mm; overflow: hidden; }}
  .page:last-child {{ page-break-after: auto; }}
  .page svg {{ width: 100%; height: 100%; display: block; }}
</style>
</head>
<body>
{pages}
</body>
</html>'''
        except Exception as e:
            self._show_convert_error(str(e))
            return

        print_view = QWebEngineView(self)
        self._print_view = print_view
        print_page = print_view.page()

        def _load_finished(ok: bool):
            try:
                print_page.loadFinished.disconnect(_load_finished)
            except Exception:
                pass
            if not ok:
                self._show_convert_error('인쇄용 페이지를 만들 수 없습니다.')
                self._print_view = None
                print_view.deleteLater()
                return

            def _finished(path: str, ok: bool):
                try:
                    print_page.pdfPrintingFinished.disconnect(_finished)
                except Exception:
                    pass
                self._pdf_btn.setEnabled(True)
                self._pdf_btn.setText('📤  PDF 편집기로 보내기')
                self._print_view = None
                print_view.deleteLater()
                if ok and os.path.isfile(path):
                    self.pdf_export_ready.emit(path)
                else:
                    QMessageBox.warning(self, 'PDF 변환 실패', 'WebEngine PDF 출력에 실패했습니다.')

            print_page.pdfPrintingFinished.connect(_finished)
            print_page.printToPdf(pdf_path)

        print_page.loadFinished.connect(_load_finished)
        print_view.setHtml(doc_html, QUrl('about:blank'))

    def _print_current_page_to_pdf(self, pdf_path: str):
        page = self._view.page()
        def _finished(path: str, ok: bool):
            try:
                page.pdfPrintingFinished.disconnect(_finished)
            except Exception:
                pass
            self._pdf_btn.setEnabled(True)
            self._pdf_btn.setText('📤  PDF 편집기로 보내기')
            if ok and os.path.isfile(path):
                self.pdf_export_ready.emit(path)
            else:
                QMessageBox.warning(self, 'PDF 변환 실패', 'WebEngine PDF 출력에 실패했습니다.')

        page.pdfPrintingFinished.connect(_finished)
        page.printToPdf(pdf_path)

    @Slot(str)
    def _emit_pdf_ready(self, pdf_path: str):
        self._pdf_btn.setEnabled(True)
        self._pdf_btn.setText('📤  PDF 편집기로 보내기')
        self.pdf_export_ready.emit(pdf_path)

    @Slot(str)
    def _show_convert_error(self, msg: str):
        self._pdf_btn.setEnabled(True)
        self._pdf_btn.setText('📤  PDF 편집기로 보내기')
        QMessageBox.warning(self, 'PDF 변환 실패', f'변환 중 오류가 발생했습니다:\n{msg}')
