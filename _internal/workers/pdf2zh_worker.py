# workers/pdf2zh_worker.py — PDF 번역 워커 (pdf2zh)
# 필요 패키지: pip install pdf2zh
from __future__ import annotations
import logging
import os
from PySide6.QtCore import QRunnable, QObject, Signal

logger = logging.getLogger(__name__)

# ── 번역 서비스 정의 ────────────────────────────────────────────────
# key_env : API 키를 담을 환경변수명 (None = 키 불필요)
# online  : True = 인터넷 필요, False = 로컬 실행
SERVICES: dict[str, dict] = {
    "Google (무료)": {"id": "google", "key_env": None, "online": True},
    "Bing (무료)": {"id": "bing", "key_env": None, "online": True},
    "DeepL": {"id": "deepl", "key_env": "DEEPL_AUTH_KEY", "online": True},
    "OpenAI": {"id": "openai", "key_env": "OPENAI_API_KEY", "online": True},
    "DeepSeek": {"id": "deepseek", "key_env": "DEEPSEEK_API_KEY", "online": True},
    "Ollama (오프라인)": {"id": "ollama", "key_env": None, "online": False},
}

LANG_PAIRS: dict[str, tuple[str, str]] = {
    "en_to_ko": ("en", "ko"),
    "ko_to_en": ("ko", "en"),
    "ko_to_zh": ("ko", "zh"),
    "zh_to_ko": ("zh", "ko"),
    "ko_to_id": ("ko", "id"),
    "id_to_ko": ("id", "ko"),
    "en_to_zh": ("en", "zh"),
    "zh_to_en": ("zh", "en"),
    "en_to_id": ("en", "id"),
    "id_to_en": ("id", "en"),
    "zh_to_id": ("zh", "id"),
    "id_to_zh": ("id", "zh"),
}

DEFAULT_OLLAMA_HOST = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "gemma4:e4b"


def is_pdf2zh_available() -> bool:
    """pdf2zh 패키지 설치 여부 확인."""
    try:
        import pdf2zh  # noqa

        return True
    except ImportError:
        return False


class Pdf2ZhSignals(QObject):
    status = Signal(str)
    finished = Signal(str, str)  # (mono_path, dual_path)
    error = Signal(str)


class Pdf2ZhWorker(QRunnable):
    """pdf2zh를 백그라운드에서 실행해 PDF를 통째로 번역한다."""

    def __init__(
        self,
        pdf_path: str,
        lang_in: str,
        lang_out: str,
        service_id: str,
        api_key: str = "",
        ollama_host: str = DEFAULT_OLLAMA_HOST,
        ollama_model: str = DEFAULT_OLLAMA_MODEL,
    ):
        super().__init__()
        self.signals = Pdf2ZhSignals()
        self._pdf_path = pdf_path
        self._lang_in = lang_in
        self._lang_out = lang_out
        self._service_id = service_id
        self._api_key = api_key
        self._ollama_host = ollama_host
        self._ollama_model = ollama_model
        self.setAutoDelete(True)

    def run(self):
        try:
            self.signals.status.emit("번역 엔진 초기화 중…")

            self.signals.status.emit(
                f"{self._lang_in} → {self._lang_out}  번역 중…  "
                f"(서비스: {self._service_id}, 수 분 소요될 수 있습니다)"
            )

            from pdf2zh import translate

            results = translate(
                files=[self._pdf_path],
                lang_in=self._lang_in,
                lang_out=self._lang_out,
                service=self._service_id,
                thread=4,
                envs=self._build_envs(),
            )

            if not results:
                raise RuntimeError("pdf2zh가 결과를 반환하지 않았습니다.")

            file_mono, file_dual = results[0]
            self.signals.finished.emit(
                str(file_mono) if file_mono else "",
                str(file_dual) if file_dual else "",
            )

        except Exception as e:
            logger.exception("Pdf2ZhWorker 실패")
            self.signals.error.emit(str(e))

    def _build_envs(self) -> dict:
        """서비스별 환경변수 딕셔너리 생성 (os.environ 을 오염시키지 않음)."""
        envs = {}
        if self._service_id == "ollama":
            envs["OLLAMA_HOST"] = self._ollama_host
            envs["OLLAMA_MODEL"] = self._ollama_model
        elif self._api_key:
            svc = next(
                (v for v in SERVICES.values() if v["id"] == self._service_id),
                {},
            )
            key_env = svc.get("key_env")
            if key_env:
                envs[key_env] = self._api_key
        return envs
