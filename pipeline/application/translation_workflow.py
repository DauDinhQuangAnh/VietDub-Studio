"""Dieu phoi dich + toi uu dong cho 1 danh sach segment - dung boi Celery task
translate_job (worker/jobs/tasks.py). Tach rieng khoi TranscriptionPipeline vi day
la hanh dong tuy chon nguoi dung kich hoat sau khi job chinh da xong, khong
phai buoc bat buoc trong pipeline chinh.

Engine dich chon tu dong theo cau hinh: co GEMINI_API_KEY -> Gemini (LLM,
dich theo ngu canh, xem translator_gemini.py), khong co -> NLLB local nhu
truoc. Gemini loi giua chung (mat mang/het quota) thi fallback ve NLLB ngay
trong cung lan dich - khong lam fail job, chi mat chat luong ngu canh.
"""

from dataclasses import replace
from pathlib import Path

from pipeline.application.sentence_merging import merge_into_sentences, rejoin_broken_clauses
from pipeline.application.subtitle_optimizer import (
    DEFAULT_MAX_CHARS_PER_LINE,
    DEFAULT_MAX_LINES,
    optimize_segments,
)
from pipeline.application.translation_glossary import mask_terms, parse_glossary, restore_terms
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.export.subtitle_export import FORMAT_WRITERS
from pipeline.infrastructure.gemini_translator import GeminiTranslator, resolve_gemini_api_keys
from pipeline.infrastructure.gpu_guard import gpu_slot
from pipeline.infrastructure.nllb_translator import NLLBTranslator

_LANGUAGE_ALIASES = {
    "zh-cn": "zh",
    "zh-tw": "zh",
    "zh-hans": "zh",
    "zh-hant": "zh",
    "chinese": "zh",
    "mandarin": "zh",
    "yue": "zh",
    "cmn": "zh",
    "english": "en",
    "vietnamese": "vi",
    "japanese": "ja",
    "korean": "ko",
}


def normalize_language_code(language: str) -> str:
    """Chuan hoa ma ngon ngu tra ve tu Whisper/Groq (vd. 'chinese', 'zh-cn',
    'yue' -> 'zh') de khop voi NLLB, WhisperX va Gemini.
    """
    cleaned = language.strip().lower().replace("_", "-")
    if cleaned in _LANGUAGE_ALIASES:
        return _LANGUAGE_ALIASES[cleaned]
    if "-" in cleaned:
        return cleaned.split("-", 1)[0]
    return cleaned


def _translate_segments(
    sentences: list[SubtitleSegment], source_language: str, target_language: str, device: str
) -> list[SubtitleSegment]:
    """Dich bang Gemini neu co GEMINI_API_KEY, fallback NLLB local khi khong
    co key hoac Gemini loi (da tu retry ben trong GeminiTranslator roi).
    """
    src = normalize_language_code(source_language)
    tgt = normalize_language_code(target_language)
    if resolve_gemini_api_keys():
        try:
            with GeminiTranslator(src, tgt) as translator:
                return translator.translate(sentences)
        except Exception as exc:
            print(f"[translate] Gemini lỗi ({exc}) - chuyển sang NLLB chạy máy")
    with gpu_slot(device), NLLBTranslator(src, tgt, device) as translator:
        return translator.translate(sentences)


def translate_and_export(
    segments: list[SubtitleSegment],
    source_language: str,
    target_language: str,
    device: str,
    out_dir: Path,
    stem: str,
    glossary_text: str = "",
    max_chars_per_line: int = DEFAULT_MAX_CHARS_PER_LINE,
    max_lines: int = DEFAULT_MAX_LINES,
) -> list[SubtitleSegment]:
    # Gop manh cau (WhisperX hay chia o muc tu/cum tu) thanh cau hoan chinh
    # TRUOC khi dich - NLLB co du ngu canh nen dich tu nhien hon han so voi
    # dich tung manh roi rac (xem HANDOFF.md). CHI ap dung cho nhanh dich,
    # khong dung toi phu de goc chua dich.
    sentences = merge_into_sentences(segments)

    # Bang thuat ngu: mask term nguon truoc khi dich, restore term dich sau -
    # cach duy nhat ep NLLB giu dung thuat ngu (xem glossary.py).
    glossary = parse_glossary(glossary_text)
    if glossary:
        sentences = [replace(seg, text=mask_terms(seg.text, glossary)) for seg in sentences]

    translated = _translate_segments(sentences, source_language, target_language, device)

    if glossary:
        translated = [replace(seg, text=restore_terms(seg.text, glossary)) for seg in translated]

    # Noi lai cac menh de/chu ngu bi chat ngang qua ranh gioi doan de ca phu de
    # lan giong long tieng deu tron y, lien mach, khong bi ngat ngu canh.
    translated = rejoin_broken_clauses(translated)

    optimized = optimize_segments(
        translated, max_chars_per_line=max_chars_per_line, max_lines=max_lines
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    for fmt, writer in FORMAT_WRITERS.items():
        (out_dir / f"{stem}.{target_language}.{fmt}").write_text(
            writer(optimized), encoding="utf-8"
        )
    return optimized
