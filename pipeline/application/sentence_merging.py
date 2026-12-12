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
DEFAULT_MAX_MERGED_DURATION_SECONDS = 5.5
DEFAULT_MAX_MERGED_CHARS = 95

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
# Dau ket cau thuc (tranh tach giua so thap phan nhu 0.31, 13.8)
_SENTENCE_END_RE = re.compile(r"(?<!\d)[.!?…。！？]+[\"'”’」』)）]*(?=\s|$)")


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
    if not segments:
        return []

    # Khi nguon STT thieu dau cham cau (vd. faster-whisper tieng Trung phon the),
    # cho phep tach mem tai khoang nghi thuc >= 0.18s khi da tich >= 3.2s de
    # giu block gon (~4-5.5s), khong don thanh khoi lon lam cau dich troi som.
    punct_count = sum(1 for s in segments if _ends_with_terminator(s.text))
    unpunctuated_source = len(segments) >= 8 and (punct_count / len(segments)) < 0.25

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
            buf_duration = buffer[-1].end - buffer[0].start
            projected_duration = seg.end - buffer[0].start
            projected_chars = sum(len(s.text.strip()) for s in buffer) + len(seg.text.strip())
            speaker_changed = (
                seg.speaker is not None
                and buffer[-1].speaker is not None
                and seg.speaker != buffer[-1].speaker
            )
            soft_pause_cut = unpunctuated_source and buf_duration >= 3.2 and gap >= 0.18
            if (
                gap > max_pause_seconds
                or soft_pause_cut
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


def _join_clause_pair(prefix: str, suffix: str) -> str:
    p = prefix.strip()
    s = suffix.strip()
    if not p:
        return s
    if not s:
        return p
    if p[-1] in ",;:—-":
        return f"{p} {s}"
    # Neu prefix la chu ngu/cum mo dau treo (vd. "Nhất là Broadcom", "Phần thứ tư", "Đương nhiên")
    # va suffix bat dau bang chu thuong -> chen dau phay cho nhip doc tu nhien.
    if s[0].islower():
        return f"{p}, {s}"
    return f"{p} {s}"


def rejoin_broken_clauses(
    segments: list[SubtitleSegment],
    max_merged_duration: float = 11.0,
) -> list[SubtitleSegment]:
    """Chong ngat ngu canh sau khi dich: chuyen cac manh cau treo/chu ngu bi
    chat ngang o cuoi doan i sang dung dau doan i+1 (hoac keo ve ket cau tu
    doan i+1) va can lai moc timestamp ty le theo do dai ky tu.
    """
    if len(segments) <= 1:
        return list(segments)

    work = [
        SubtitleSegment(start=s.start, end=s.end, text=" ".join(s.text.split()), speaker=s.speaker)
        for s in segments
    ]

    i = 0
    while i < len(work) - 1:
        cur = work[i]
        nxt = work[i + 1]
        if cur.speaker != nxt.speaker:
            i += 1
            continue
        gap = nxt.start - cur.end
        if gap > 1.2 or not cur.text or not nxt.text:
            i += 1
            continue

        # 1. Pattern A: cur da ket thuc cau o giua nhung con du manh treo phia sau
        #    (vd. "...qua khung khiep phai khong? Nhat la Broadcom" + "khong chi om tron...")
        if not _ends_with_terminator(cur.text):
            matches = list(_SENTENCE_END_RE.finditer(cur.text))
            if matches:
                last_end_pos = matches[-1].end()
                head = cur.text[:last_end_pos].strip()
                tail = cur.text[last_end_pos:].strip()
                if head and tail and len(tail) <= max(80, int(len(cur.text) * 0.50)):
                    cur_dur = max(0.0, cur.end - cur.start)
                    if cur_dur >= 0.6:
                        # Uoc luong bao thu thoi gian phan tail de khong keo moc bat dau
                        # doan sau som hon thoi diem nguoi noi goc thuc su cat giong.
                        raw_tail_dur = cur_dur * (len(tail) / max(1, len(cur.text)))
                        max_back_shift = min(1.0, cur_dur * 0.30)
                        shift = min(raw_tail_dur * 0.65, max_back_shift)
                        new_bound = round(cur.end - shift, 3)
                        new_bound = max(
                            cur.start + 0.3,
                            min(cur.end - 0.1, nxt.end - 0.3, new_bound),
                        )
                        work[i] = SubtitleSegment(
                            start=cur.start,
                            end=new_bound,
                            text=head,
                            speaker=cur.speaker,
                        )
                        work[i + 1] = SubtitleSegment(
                            start=new_bound,
                            end=nxt.end,
                            text=_join_clause_pair(tail, nxt.text),
                            speaker=nxt.speaker,
                        )
                        i += 1
                        continue

            # 2. Pattern B: toan bo cur chua co dau ket cau va noi sang chu thuong o nxt
            #    -> keo menh de ket cau dau tien tu nxt ve dong cau cur (hoac gop neu ngan).
            if nxt.text[0].islower() or cur.text.endswith(","):
                nxt_matches = list(_SENTENCE_END_RE.finditer(nxt.text))
                if nxt_matches:
                    first_end_pos = nxt_matches[0].end()
                    closing = nxt.text[:first_end_pos].strip()
                    remainder = nxt.text[first_end_pos:].strip()
                    if closing and remainder:
                        ratio = max(0.1, min(0.85, len(closing) / max(1, len(nxt.text))))
                        new_bound = round(nxt.start + (nxt.end - nxt.start) * ratio, 3)
                        if (new_bound - cur.start) <= max_merged_duration and (
                            nxt.end - new_bound
                        ) >= 0.8:
                            work[i] = SubtitleSegment(
                                start=cur.start,
                                end=new_bound,
                                text=_join_clause_pair(cur.text, closing),
                                speaker=cur.speaker,
                            )
                            work[i + 1] = SubtitleSegment(
                                start=new_bound,
                                end=nxt.end,
                                text=remainder,
                                speaker=nxt.speaker,
                            )
                            i += 1
                            continue
                # Neu khong tach duoc tu nxt nhung gop ca 2 van gon <= max_merged_duration
                if (nxt.end - cur.start) <= max_merged_duration:
                    work[i] = SubtitleSegment(
                        start=cur.start,
                        end=nxt.end,
                        text=_join_clause_pair(cur.text, nxt.text),
                        speaker=cur.speaker,
                    )
                    work.pop(i + 1)
                    continue

        i += 1

    return work
