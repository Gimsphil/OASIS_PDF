# utils/translator.py — 오프라인 번역 (NLLB-200 / MarianMT)
# 필요 패키지: pip install transformers torch sentencepiece
from __future__ import annotations
import re
import logging
from typing import Any

logger = logging.getLogger(__name__)

# ── 모델 정의 ────────────────────────────────────────────────────────

NLLB_MODEL_ID = "facebook/nllb-200-distilled-600M"

# NLLB 내부 언어 코드 (BCP-47 + 문자 계통)
NLLB_LANG_MAP: dict[str, str] = {
    "en": "eng_Latn",
    "ko": "kor_Hang",
    "ja": "jpn_Jpan",
    "zh": "zho_Hans",
    "id": "ind_Latn",
}

# MarianMT: 지원 언어쌍 → HuggingFace 모델 ID
# opus-mt-en-ko 는 비공개 전환됨. 대체 tc-big 모델은 일반 문서 품질 미달.
# → ko→en 만 지원. en→ko 는 NLLB-200 사용 권장.
MARIAN_MODEL_IDS: dict[tuple[str, str], str] = {
    ("ko", "en"): "Helsinki-NLP/opus-mt-ko-en",
}

# UI에 표시할 모델 목록 (오프라인 단일 모델)
MODELS: dict[str, dict] = {
    "NLLB-200 — 고품질 번역": {
        "type": "nllb",
        "size": "약 1.2 GB",
        "desc": "Meta · 4개 언어쌍 지원 · 고품질 · 최초 1회 다운로드 후 완전 오프라인",
    },
}

# 번역 방향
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

# ── 모델 캐시 (세션 동안 유지) ────────────────────────────────────────
# key → (tokenizer, model)
_model_cache: dict[str, tuple[Any, Any]] = {}


def clear_model_cache() -> None:
    """로드된 모델을 메모리에서 해제한다."""
    _model_cache.clear()


# ── 가용성 확인 ────────────────────────────────────────────────────────

_transformers_available: bool | None = None  # 최초 1회 검사 후 캐시


def is_transformers_available() -> bool:
    """transformers + torch가 설치돼 있는지 확인 (결과 캐시됨)."""
    global _transformers_available
    if _transformers_available is None:
        try:
            import transformers  # noqa
            import torch  # noqa

            _transformers_available = True
        except ImportError:
            _transformers_available = False
    return _transformers_available


def get_marian_model_id(src: str, tgt: str) -> str | None:
    """MarianMT에서 지원하는 언어쌍이면 모델 ID 반환, 없으면 None."""
    return MARIAN_MODEL_IDS.get((src, tgt))


def is_model_downloaded(model_id: str) -> bool:
    """해당 모델이 HuggingFace 캐시에 존재하는지 확인 (오프라인 체크)."""
    try:
        from transformers import AutoConfig

        AutoConfig.from_pretrained(model_id, local_files_only=True)
        return True
    except Exception:
        return False


def is_ready(model_name: str, src: str, tgt: str) -> tuple[bool, str]:
    """번역 준비 여부와 에러 메시지 반환.

    Returns:
        (ready: bool, message: str)
    """
    if not is_transformers_available():
        return (
            False,
            "transformers / torch 미설치\npip install transformers torch sentencepiece",
        )

    model_info = MODELS.get(model_name, {})
    mtype = model_info.get("type", "nllb")

    if mtype == "nllb":
        if not is_model_downloaded(NLLB_MODEL_ID):
            return (
                False,
                f"NLLB 모델 미다운로드\n📥 다운로드 버튼을 눌러 설치하세요 ({MODELS['NLLB-200 — 고품질 번역']['size']})",
            )
        return True, ""

    elif mtype == "marian":
        mid = get_marian_model_id(src, tgt)
        if mid is None:
            return False, (
                f"MarianMT는 [{src}→{tgt}] 방향을 지원하지 않습니다.\n"
                "NLLB-200 — 고품질 번역 모델을 사용하세요."
            )
        if not is_model_downloaded(mid):
            size = MODELS["MarianMT — 빠른 번역"]["size"]
            return (
                False,
                f"MarianMT 모델 미다운로드 — ▶ 번역을 누르면 자동으로 다운로드됩니다 ({size})",
            )
        return True, ""

    return False, f"알 수 없는 모델: {model_name}"


def get_download_model_id(model_name: str, src: str, tgt: str) -> str | None:
    """다운로드할 모델 ID 반환. 지원 불가 언어쌍이면 None."""
    mtype = MODELS.get(model_name, {}).get("type", "nllb")
    if mtype == "nllb":
        return NLLB_MODEL_ID
    elif mtype == "marian":
        return get_marian_model_id(src, tgt)
    return None


# ── 텍스트 전처리 ────────────────────────────────────────────────────


def clean_pdf_text(text: str) -> str:
    """깨끗한 PDF 텍스트(OCR 아님)를 번역에 적합하게 전처리한다.

    OCR 아티팩트 처리는 하지 않고 메타데이터만 제거한다.
    (URL, 각주 기호, 페이지 번호 줄, 구분선)
    - clean_ocr_text 와 달리: 점선 리더, 노이즈 비율 필터 미적용
    - 문단 구조(\n\n)는 100% 보존
    """
    # 1) OCR 패널 헤더 제거 (페이지 번역에서도 올 수 있음)
    text = re.sub(r"─+\s*페이지\s*\d+\s*─+", "", text)

    # 2) URL / DOI 제거
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"doi:\s*\S+", "", text, flags=re.IGNORECASE)

    # 3) 각주 기호 제거
    text = re.sub(r"[\*†‡§※◆◇●○▲△▶▷■□]{1,4}", "", text)

    # 4) 기호·구분선만으로 이루어진 줄 제거
    text = re.sub(r"(?m)^\s*[-=_─━~\s]{4,}\s*$", "", text)

    # 5) 중복 공백 정리 (블록 내 공백)
    text = re.sub(r"[ \t]{2,}", " ", text)

    # 6) 빈 줄 정규화 (3개 이상 연속 빈 줄 → 2개)
    text = re.sub(r"\n{3,}", "\n\n", text)

    # 7) 5자 이하 단편 제거 (빈 줄 구분자는 유지)
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text)]
    filtered = [p for p in paragraphs if len(p) > 5]
    return "\n\n".join(filtered)


def clean_ocr_text(text: str) -> str:
    """OCR/PDF 추출 텍스트를 번역에 적합하게 전처리한다.

    1)  페이지 헤더(── 페이지 N ──) 제거
    2)  URL / DOI 제거
    3)  각주 superscript 기호 제거 (**, †, §, ※ 등)
    4)  목차 점선 리더 제거: ". . . . . ." / "·····" / "......" 패턴
    5)  점선 제거 후 줄 끝에 남은 페이지 번호 제거
    6)  줄 전체가 숫자/로마 숫자만인 페이지 번호 줄 제거
    7)  기호만으로 이루어진 줄 제거 (—, =, _ 등 구분선)
    8)  하이픈 줄바꿈 복원: "sen-\nten" → "sentence"
    9)  단일 줄바꿈 → 공백 (문단 내 단어 연결)
    10) 중복 공백 정리
    11) 5자 이하 단편 제거
    12) 점·공백이 50% 이상인 문단 폐기 (목차 잔재)
    """
    # 1) OCR 패널 헤더 제거
    text = re.sub(r"─+\s*페이지\s*\d+\s*─+", "", text)

    # 2) URL / DOI 제거
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"doi:\s*\S+", "", text, flags=re.IGNORECASE)

    # 3) 각주 기호 제거: **, *, †, ‡, §, ※, ◆ 등
    text = re.sub(r"[\*†‡§※◆◇●○▲△▶▷■□]{1,4}", "", text)

    # 4) 목차 점선 리더 제거: "." 또는 "·" 이 공백과 섞여 3회 이상 반복
    text = re.sub(r"(\s*[.·•…]\s*){3,}", " ", text)

    # 5) 점선 제거 후 줄 끝에 남은 페이지 번호 제거
    #    예) "제1장 서론  i" → "제1장 서론"  /  "Background  12" → "Background"
    text = re.sub(
        r"[ \t]+(?:\d+|[ivxlcdmIVXLCDM]{1,8})\s*$", "", text, flags=re.MULTILINE
    )

    # 6) 줄 전체가 숫자만 / 로마 숫자만인 페이지 번호 줄 제거
    text = re.sub(r"(?m)^\s*(?:\d+|[ivxlcdmIVXLCDM]+)\s*$", "", text)

    # 7) 기호·구분선만으로 이루어진 줄 제거
    #    예) "──────"  /  "======"  /  "- - - -"
    text = re.sub(r"(?m)^\s*[-=_─━~\s]{4,}\s*$", "", text)

    # 8) 하이픈 줄바꿈 복원
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)

    # 9) 단일 줄바꿈 → 공백
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)

    # 10) 중복 공백 정리
    text = re.sub(r"[ \t]{2,}", " ", text)

    # 11-12) 단편 제거 + 노이즈 비율 검사
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text)]
    filtered = []
    for p in paragraphs:
        if len(p) <= 5:
            continue
        # 점·공백이 50% 이상이면 목차/장식 잔재로 간주
        noise_chars = sum(1 for c in p if c in ". \t·•…")
        if noise_chars / len(p) >= 0.5:
            continue
        filtered.append(p)
    return "\n\n".join(filtered)


def _split_sentences(text: str) -> list[str]:
    """텍스트를 문장 단위로 분리한다.

    한국어: 가-힣 문자 뒤 마침표+공백 패턴 (다. / 이다. / 한다. 등)
    영어:   알파벳 뒤 마침표+공백 패턴
    숫자 뒤 마침표(Vol. 3 / No. 2 / p. 273 등)는 분리하지 않음.
    """
    parts = re.split(r"(?<=[가-힣a-zA-Z])\.\s+", text)
    result = []
    for i, part in enumerate(parts):
        s = part.strip()
        if not s:
            continue
        # 마지막 조각이 아니라면 마침표를 복원
        if i < len(parts) - 1:
            s += "."
        result.append(s)
    return result if result else [text]


def chunk_paragraphs(text: str, max_chars: int = 400) -> list[str]:
    """문단을 번역 단위(청크)로 묶는다.

    · max_chars 이내로 인접 문단을 합친다.
    · 단일 문단이 max_chars를 초과하면 문장 단위로 분할 후 재조합한다
      (번역 모델 토큰 한계 512 내에서 최대한 많은 내용을 번역하기 위해).
    """
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if len(p.strip()) > 5]

    # 긴 문단은 문장 단위로 분해
    units: list[str] = []
    for para in paragraphs:
        if len(para) > max_chars:
            sents = _split_sentences(para)
            units.extend(sents)
        else:
            units.append(para)

    # 문장/문단들을 max_chars 청크로 묶음
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for unit in units:
        if current_len + len(unit) + 2 > max_chars and current:
            chunks.append("\n\n".join(current))
            current = [unit]
            current_len = len(unit)
        else:
            current.append(unit)
            current_len += len(unit) + 2

    if current:
        chunks.append("\n\n".join(current))
    return chunks


# ── 모델 로딩 (캐시됨) ────────────────────────────────────────────────


def _device() -> str:
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


def _load_nllb() -> tuple[Any, Any]:
    """NLLB 토크나이저+모델 로딩 (세션 캐시)."""
    key = "__nllb__"
    if key not in _model_cache:
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        logger.info("NLLB 모델 로딩 중 (최초 1회, 수십 초 소요)…")
        dev = _device()
        # CPU: float32 필수 (float16은 CPU에서 오작동)
        # GPU: float16으로 메모리 절약
        load_kw = {"local_files_only": True}
        if dev == "cuda":
            load_kw["dtype"] = torch.float16
        tok = AutoTokenizer.from_pretrained(NLLB_MODEL_ID, local_files_only=True)
        mdl = (
            AutoModelForSeq2SeqLM.from_pretrained(NLLB_MODEL_ID, **load_kw)
            .to(dev)
            .eval()
        )
        _model_cache[key] = (tok, mdl)
        logger.info("NLLB 모델 로딩 완료 (device=%s)", dev)
    return _model_cache[key]


def _load_marian(model_id: str) -> tuple[Any, Any]:
    """MarianMT 토크나이저+모델 로딩 (세션 캐시)."""
    if model_id not in _model_cache:
        import torch
        from transformers import MarianMTModel, MarianTokenizer

        logger.info("MarianMT 모델 로딩: %s", model_id)
        dev = _device()
        load_kw = {"local_files_only": True}
        if dev == "cuda":
            load_kw["dtype"] = torch.float16
        tok = MarianTokenizer.from_pretrained(model_id, local_files_only=True)
        mdl = MarianMTModel.from_pretrained(model_id, **load_kw).to(dev).eval()
        _model_cache[model_id] = (tok, mdl)
        logger.info("MarianMT 로딩 완료 (device=%s)", dev)
    return _model_cache[model_id]


# ── 번역 함수 ────────────────────────────────────────────────────────


def translate_chunk_nllb(text: str, src: str, tgt: str) -> str:
    """NLLB-200으로 단일 청크 번역."""
    import torch

    src_code = NLLB_LANG_MAP.get(src)
    tgt_code = NLLB_LANG_MAP.get(tgt)
    if not src_code or not tgt_code:
        raise ValueError(f"NLLB 미지원 언어: {src} → {tgt}")

    tok, mdl = _load_nllb()
    tok.src_lang = src_code
    dev = next(mdl.parameters()).device

    # NLLB max_position_embeddings=1024 → 토크나이저도 1024까지 허용
    inputs = tok(
        text, return_tensors="pt", padding=True, truncation=True, max_length=1024
    )
    inputs = {k: v.to(dev) for k, v in inputs.items()}

    # lang_code_to_id (NllbTokenizer) 또는 convert_tokens_to_ids 로 폴백
    if hasattr(tok, "lang_code_to_id"):
        forced_bos = tok.lang_code_to_id[tgt_code]
    else:
        forced_bos = tok.convert_tokens_to_ids(tgt_code)

    with torch.no_grad():
        out = mdl.generate(
            **inputs,
            forced_bos_token_id=forced_bos,
            max_new_tokens=512,  # 입력 길이와 무관하게 최대 512 토큰 출력
            num_beams=4,
            no_repeat_ngram_size=3,
            repetition_penalty=1.3,
            early_stopping=True,
        )

    return tok.batch_decode(out, skip_special_tokens=True)[0]


def translate_chunk_marian(text: str, src: str, tgt: str) -> str:
    """MarianMT로 단일 청크 번역."""
    import torch

    model_id = get_marian_model_id(src, tgt)
    if model_id is None:
        raise ValueError(
            f"MarianMT는 [{src}→{tgt}] 언어쌍을 지원하지 않습니다.\n"
            "NLLB-200 모델을 사용하세요."
        )
    tok, mdl = _load_marian(model_id)
    dev = next(mdl.parameters()).device

    inputs = tok(
        [text], return_tensors="pt", padding=True, truncation=True, max_length=512
    )
    inputs = {k: v.to(dev) for k, v in inputs.items()}

    with torch.no_grad():
        out = mdl.generate(
            **inputs,
            max_new_tokens=512,  # 입력 길이와 무관하게 최대 512 토큰 출력
            num_beams=4,
            no_repeat_ngram_size=3,
            repetition_penalty=1.3,
            early_stopping=True,
        )

    return tok.decode(out[0], skip_special_tokens=True)


def _clean_translation_output(text: str) -> str:
    """번역 결과에서 모델 degeneration 잔재(점열 등)를 제거한다."""
    lines = text.splitlines()
    cleaned = []
    for line in lines:
        if not line.strip():
            cleaned.append(line)
            continue
        # 줄 끝의 점열 제거: "Good translation . . . . ." → "Good translation"
        line = re.sub(r"(\s*[.·•…]\s*){3,}\s*$", "", line).rstrip()
        if not line:
            continue
        # 남은 줄에서도 점·공백이 60% 이상이면 degeneration으로 간주
        noise = sum(1 for c in line if c in ". \t·•…")
        if noise / len(line) >= 0.6:
            continue
        cleaned.append(line)
    return "\n".join(cleaned).strip()


def translate_chunk(text: str, src: str, tgt: str, model_type: str) -> str:
    """통합 번역 함수.

    Args:
        text:       번역할 텍스트 (단일 청크)
        src:        원본 언어 코드 ('en'|'ko'|'ja'|'zh')
        tgt:        대상 언어 코드
        model_type: 'nllb' | 'marian'
    """
    if model_type == "nllb":
        result = translate_chunk_nllb(text, src, tgt)
    elif model_type == "marian":
        result = translate_chunk_marian(text, src, tgt)
    else:
        raise ValueError(f"알 수 없는 모델 타입: {model_type!r}")
    return _clean_translation_output(result)
