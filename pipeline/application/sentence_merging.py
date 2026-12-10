"""Gop cac subtitle segment lien tiep (thuong la manh cau do WhisperX chia o
muc tu/cum tu, xem infrastructure/aligner_whisperx.py) thanh 1 segment/cau
hoan chinh dua vao dau cau ket thuc. Dung TRUOC khi dich
(application/translate.py) de NLLB co du ngu canh ca cau, dich tu nhien hon
han so voi dich tung manh roi rac (xem HANDOFF.md).
"""

import re

from pipeline.domain.subtitle_types import SubtitleSegment

SENTENCE_TERMINATORS = (".", "!", "?", "…", "。", "！", "？")
TRAILING_CLOSERS = "\"'”’」』)）"
DEFAULT_MAX_PAUSE_SECONDS = 1.2
DEFAULT_MAX_MERGED_DURATION_SECONDS = 12.0
DEFAULT_MAX_MERGED_CHARS = 180

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def _ends_with_terminator(text: str) -> bool:
    stripped = text.strip().rstrip(TRAILING_CLOSERS)
    return bool(stripped) and stripped.endswith(SENTENCE_TERMINATORS)


def _join_texts(parts: list[str]) -> str:
    cleaned = [p.strip() for p in parts if p.strip()]
    if not cleaned:
        return ""
    joined = cleaned[0]
    for part in cleaned[1:]:
        if _CJK_CHAR_RE.search(joined[-1]) and _CJK_CHAR_RE.search(part[0]):
            joined += part
        else:
            joined += f" {part}"
    return joined


def merge_into_sentences(
    segments: list[SubtitleSegment],
    max_pause_seconds: float = DEFAULT_MAX_PAUSE_SECONDS,
    max_duration_seconds: float = DEFAULT_MAX_MERGED_DURATION_SECONDS,
    max_chars: int = DEFAULT_MAX_MERGED_CHARS,
) -> list[SubtitleSegment]:
    merged: list[SubtitleSegment] = []
    buffer: list[SubtitleSegment] = []

    def flush() -> None:
        if not buffer:
            return
        merged.append(
            SubtitleSegment(
                start=buffer[0].start,
                end=buffer[-1].end,
                text=_join_texts([seg.text for seg in buffer]),
                speaker=buffer[0].speaker,
            )
        )
        buffer.clear()

    for seg in segments:
        if buffer:
            gap = seg.start - buffer[-1].end
            projected_duration = seg.end - buffer[0].start
            projected_chars = sum(len(s.text.strip()) for s in buffer) + len(seg.text.strip())
            speaker_changed = (
                seg.speaker is not None
                and buffer[-1].speaker is not None
                and seg.speaker != buffer[-1].speaker
            )
            if (
                gap > max_pause_seconds
                or projected_duration > max_duration_seconds
                or projected_chars > max_chars
                or speaker_changed
            ):
                flush()

        buffer.append(seg)
        if _ends_with_terminator(seg.text):
            flush()
    flush()  # doan cuoi co the khong co dau cau ket thuc - van giu, khong bo

    return merged
