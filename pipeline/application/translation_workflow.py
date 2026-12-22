"""Translate in large resumable batches; a failed Gemini batch falls back to NLLB on its own.

- Dot lon (`plan_batches`: toi da 100 cau / 12000 ky tu): video <= ~6-7 phut chi ton 1 request
  Gemini, giu tron ngu canh ca video.
- Dot lon bi Gemini tra sai dinh dang/lech dong/bi cat: chia doi va dich lai tung nua bang
  Gemini; chi phan van loi moi dich bang NLLB.
- Mot dot loi (da thu lai/xoay khoa-model ben trong GeminiTranslator) chi chuyen RIENG phan do
  sang NLLB, cac dot sau van thu Gemini. Chi bo han Gemini khi loi la cung (moi khoa bi tu
  choi xac thuc) hoac nhieu dot lien tiep deu loi (mat mang).
- Dot co phan NLLB do Gemini loi khong luu cache, de lan chay sau dich lai bang Gemini.
"""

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
    SPLIT_MIN_LINES,
    GeminiFormatError,
    GeminiTranslator,
    plan_batches,
    resolve_gemini_api_keys,
)
from pipeline.infrastructure.nllb_translator import NLLBTranslator

MAX_CONSECUTIVE_CLOUD_FAILURES = 2
ERROR_LOG_CHARS = 220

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


def _describe(exc: BaseException) -> str:
    """Loai loi + message rut gon (vd. ma HTTP, ly do) de log biet Gemini loi gi."""
    detail = " ".join(str(exc).split())
    if len(detail) > ERROR_LOG_CHARS:
        detail = detail[: ERROR_LOG_CHARS - 3] + "..."
    return f"{type(exc).__name__}: {detail}" if detail else type(exc).__name__


def _complete(rows, batch) -> bool:
    return len(rows) == len(batch) and all(s.text.strip() for s in rows)


def _cloud_translate(cloud, batch, previous, upcoming, offline, where, first=0):
    """Dich 1 dot bang Gemini. Dot lon bi tra sai dinh dang/lech dong/bi cat thi chia doi va
    dich tung nua bang Gemini; phan nao van loi moi dich RIENG phan do bang NLLB.
    Tra ve (cac cau da dich, cac loi gap phai, so cau phai dich bang NLLB)."""
    try:
        context = (
            {"previous": previous or None, "upcoming": upcoming or None}
            if previous or upcoming
            else {}
        )
        rows = cloud.translate(batch, **context)
        if not _complete(rows, batch):
            raise ValueError("Gemini trả thiếu câu.")
        return rows, [], 0
    except Exception as exc:
        span = f"câu {first + 1}-{first + len(batch)}"
        if isinstance(exc, GeminiFormatError) and len(batch) > SPLIT_MIN_LINES:
            mid = len(batch) // 2
            print(
                f"[translate] Đợt {where} ({span}): {_describe(exc).rstrip('.')}. "
                f"Chia đôi {mid} + {len(batch) - mid} câu, dịch lại bằng Gemini."
            )
            head = [s.text for s in batch[mid : mid + 2]]
            left, left_errors, left_nllb = _cloud_translate(
                cloud, batch[:mid], previous, head, offline, where, first
            )
            tail = [s.text for s in left[-2:]]
            right, right_errors, right_nllb = _cloud_translate(
                cloud, batch[mid:], tail, upcoming, offline, where, first + mid
            )
            return left + right, left_errors + right_errors, left_nllb + right_nllb
        print(
            f"[translate] Gemini lỗi ở đợt {where} ({span}): "
            f"{_describe(exc).rstrip('.')}. Phần này dịch bằng NLLB."
        )
        return offline(batch), [exc], len(batch)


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
    spans = plan_batches([s.text for s in sentences])
    count = len(spans)
    result = []
    nllb = None
    failures = 0
    use_cloud = bool(resolve_gemini_api_keys())
    with ExitStack() as stack:
        cloud = stack.enter_context(GeminiTranslator(src, tgt)) if use_cloud else None

        def offline(batch):
            nonlocal nllb
            if nllb is None:
                nllb = stack.enter_context(NLLBTranslator(src, tgt, "cpu"))
            return nllb.translate(batch)

        def progress(done, engine, completed=False):
            if on_progress:
                on_progress(done, total, engine, completed, batch=number, batches=count)

        for number, (start, end) in enumerate(spans, 1):
            batch = sentences[start:end]
            previous = [s.text for s in result[-2:]]
            upcoming = [s.text for s in sentences[end : end + 2]]
            # v2: dot lon theo so cau + so ky tu, prompt van noi moi, JSON co id.
            digest = key(
                "translation-batch-v2", identity, src, tgt, start, batch, previous, upcoming
            )
            name = f"translated-{number:03}.json"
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
                errors = []
                if cloud:
                    engine = "Gemini"
                    progress(start, engine)
                    translated, errors, fallback = _cloud_translate(
                        cloud, batch, previous, upcoming, offline, f"{number}/{count}", start
                    )
                    if errors:
                        failures += 1
                        engine = "NLLB offline" if fallback == len(batch) else "Gemini + NLLB"
                        stop = any(getattr(e, "fatal", False) for e in errors) or (
                            failures >= MAX_CONSECUTIVE_CLOUD_FAILURES
                        )
                        if stop:
                            cloud = None
                            print("[translate] Dừng gọi Gemini, các đợt còn lại dịch bằng NLLB.")
                        elif number < count:
                            print("[translate] Đợt sau vẫn dịch bằng Gemini.")
                    else:
                        failures = 0
                if translated is None:
                    engine = "NLLB offline"
                    progress(start, engine)
                    translated = offline(batch)
                if not _complete(translated, batch):
                    raise ValueError("Bản dịch không có đủ câu.")
                # Dot co phan NLLB thay cho Gemini (do Gemini loi) khong luu: lan sau thu lai
                # Gemini. Khong co khoa Gemini thi NLLB la lua chon chinh, van luu de resume.
                degraded = bool(errors) or (use_cloud and engine == "NLLB offline")
                if cache and not degraded:
                    cache.save(name, digest, translated)
            result.extend(translated)
            progress(len(result), engine, True)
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
    export_files: bool = True,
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

    if export_files:
        out_dir.mkdir(parents=True, exist_ok=True)
        for fmt, writer in FORMAT_WRITERS.items():
            (out_dir / f"{stem}.{target_language}.{fmt}").write_text(
                writer(optimized), encoding="utf-8"
            )
    return optimized
