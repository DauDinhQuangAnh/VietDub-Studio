"""Translate in resumable batches with a single offline fallback per job."""

from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path

from pipeline.application.sentence_merging import merge_into_sentences, rejoin_broken_clauses
from pipeline.application.stage_cache import key, restore_segments
from pipeline.application.subtitle_optimizer import (
    DEFAULT_MAX_CHARS_PER_LINE,
    DEFAULT_MAX_LINES,
    optimize_segments,
)
from pipeline.application.translation_glossary import mask_terms, parse_glossary, restore_terms
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.export.subtitle_export import FORMAT_WRITERS
from pipeline.infrastructure.gemini_translator import (
    BATCH_SIZE,
    GeminiTranslator,
    resolve_gemini_api_keys,
)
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
    sentences,
    source_language,
    target_language,
    device,
    *,
    cache=None,
    identity=None,
    on_progress=None,
):
    src = normalize_language_code(source_language)
    tgt = normalize_language_code(target_language)
    total = len(sentences)
    result = []
    offline = None
    use_cloud = bool(resolve_gemini_api_keys())
    with ExitStack() as stack:
        cloud = stack.enter_context(GeminiTranslator(src, tgt)) if use_cloud else None
        for offset in range(0, total, BATCH_SIZE):
            batch = sentences[offset : offset + BATCH_SIZE]
            previous = [s.text for s in result[-2:]]
            upcoming = [s.text for s in sentences[offset + BATCH_SIZE : offset + BATCH_SIZE + 2]]
            digest = key(
                "translation-batch-v1", identity, src, tgt, offset, batch, previous, upcoming
            )
            name = f"translated-{offset // BATCH_SIZE + 1:03}.json"
            saved = cache.load(name, digest) if cache else None
            translated = None
            if saved:
                try:
                    rows = restore_segments(saved)
                    if len(rows) == len(batch):
                        translated = rows
                except (ValueError, TypeError, AttributeError):
                    pass
            engine = "bộ nhớ đệm"
            if translated is None:
                if cloud:
                    engine = "Gemini"
                    if on_progress:
                        on_progress(offset, total, engine)
                    try:
                        context = (
                            {"previous": previous or None, "upcoming": upcoming or None}
                            if previous or upcoming
                            else {}
                        )
                        translated = cloud.translate(batch, **context)
                        if len(translated) != len(batch) or any(
                            not s.text.strip() for s in translated
                        ):
                            raise ValueError("Gemini trả thiếu câu.")
                    except Exception as exc:
                        print(f"[translate] Gemini lỗi ({type(exc).__name__}), dùng NLLB.")
                        cloud = None
                        translated = None
                if translated is None:
                    engine = "NLLB offline"
                    if on_progress:
                        on_progress(offset, total, engine)
                    if offline is None:
                        offline = stack.enter_context(NLLBTranslator(src, tgt, "cpu"))
                    translated = offline.translate(batch)
                if len(translated) != len(batch) or any(not s.text.strip() for s in translated):
                    raise ValueError("Bản dịch không có đủ câu.")
                if cache:
                    cache.save(name, digest, translated)
            result.extend(translated)
            if on_progress:
                on_progress(len(result), total, engine, True)
    return result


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
    *,
    cache=None,
    identity=None,
    on_progress=None,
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

    translated = _translate_segments(
        sentences,
        source_language,
        target_language,
        device,
        cache=cache,
        identity=identity,
        on_progress=on_progress,
    )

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
