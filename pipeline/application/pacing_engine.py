"""Engine phan tich va phan phoi nhip doc tu dong (Adaptive Pacing) khop voi
nguoi noi goc cho toan bo video:
1. Khong ep tang toc vo co: clip da vua khung [seg.start, seg.end] cua nguoi
   noi goc se giu nguyen nhip tu nhien 1.0x (tranh noi nhanh hon ban goc va
   de lai khoang lang thua).
2. Chi tang toc vua du khi loi dich dai hon khung nguoi noi goc: uu tien khop
   [seg.start, seg.end] (tang nhe neu con khoang nghi) hoac khop toi
   [seg.start, next_start - breath_margin] voi tran tu nhien (1.45x, khan cap
   1.65x).
3. Smart Micro-Shift: neu 1 cau van tran nhe sang cau ke tiep, day nhe diem
   bat dau cau sau ve phia sau (khong bao gio keo som hon ban goc) de dam bao
   0% chong lan giong.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_MIN_BASE_TEMPO = 1.00
DEFAULT_MAX_BASE_TEMPO = 1.12
DEFAULT_MAX_TEMPO = 1.45
EMERGENCY_MAX_TEMPO = 1.65
DEFAULT_BREATH_MARGIN_SEC = 0.06
DEFAULT_MAX_NUDGE_SEC = 0.45
TEMPO_APPLY_THRESHOLD = 0.02  # bo qua stretch neu lech < 2%


@dataclass(frozen=True)
class ClipPlacement:
    index: int
    start_sec: float
    raw_duration_sec: float
    target_duration_sec: float | None  # None = giu nguyen raw
    effective_tempo: float
    nudged_sec: float
    overflowed: bool


@dataclass(frozen=True)
class PacingStats:
    base_tempo: float
    avg_tempo: float
    max_tempo_used: float
    speech_density_ratio: float
    nudged_count: int
    overflow_count: int


@dataclass(frozen=True)
class PacingPlan:
    placements: list[ClipPlacement]
    stats: PacingStats


def compute_global_base_tempo(
    clip_durations: list[float],
    seg_starts: list[float],
    total_duration: float,
    min_base_tempo: float = DEFAULT_MIN_BASE_TEMPO,
    max_base_tempo: float = DEFAULT_MAX_BASE_TEMPO,
    breath_margin: float = DEFAULT_BREATH_MARGIN_SEC,
    seg_ends: list[float] | None = None,
) -> tuple[float, float]:
    """Tinh toc do nen tham chieu cho ca video dua tren mat do thoai thuc te."""
    if not clip_durations:
        return min_base_tempo, 0.0

    ratios: list[float] = []
    total_speech = 0.0
    total_window = 0.0
    for i, dur in enumerate(clip_durations):
        next_start = seg_starts[i + 1] if i + 1 < len(seg_starts) else total_duration
        available = max(0.25, next_start - seg_starts[i] - breath_margin)
        if seg_ends is not None and i < len(seg_ends):
            speaker_span = max(0.25, seg_ends[i] - seg_starts[i])
            window = min(available, speaker_span)
        else:
            window = available
        total_speech += dur
        total_window += window
        if dur > 0:
            ratios.append(dur / window)

    density = total_speech / max(0.25, total_window)
    # Chi nang base_tempo khi mat do thoai thuc su > 1.0 (khong ep nhanh khi da vua)
    ratios.sort()
    p70 = ratios[int(0.7 * (len(ratios) - 1))] if ratios else density
    target_base = max(density, p70 * 0.96)
    base_tempo = max(min_base_tempo, min(max_base_tempo, target_base))
    return round(base_tempo, 3), round(density, 3)


def plan_adaptive_pacing(
    clip_durations: list[float],
    seg_starts: list[float],
    total_duration: float,
    min_base_tempo: float = DEFAULT_MIN_BASE_TEMPO,
    max_base_tempo: float = DEFAULT_MAX_BASE_TEMPO,
    max_tempo: float = DEFAULT_MAX_TEMPO,
    breath_margin: float = DEFAULT_BREATH_MARGIN_SEC,
    max_nudge_sec: float = DEFAULT_MAX_NUDGE_SEC,
    seg_ends: list[float] | None = None,
) -> PacingPlan:
    """Lap ke hoach phan phoi thoi gian & toc do khop nguoi noi goc cho tung clip."""
    if not clip_durations:
        return PacingPlan(
            placements=[],
            stats=PacingStats(
                base_tempo=min_base_tempo,
                avg_tempo=1.0,
                max_tempo_used=1.0,
                speech_density_ratio=0.0,
                nudged_count=0,
                overflow_count=0,
            ),
        )

    base_tempo, density = compute_global_base_tempo(
        clip_durations=clip_durations,
        seg_starts=seg_starts,
        total_duration=total_duration,
        min_base_tempo=min_base_tempo,
        max_base_tempo=max_base_tempo,
        breath_margin=breath_margin,
        seg_ends=seg_ends,
    )

    placements: list[ClipPlacement] = []
    prev_end = 0.0
    nudged_count = 0
    overflow_count = 0
    tempos: list[float] = []

    n = len(clip_durations)
    for i in range(n):
        raw_dur = clip_durations[i]
        orig_start = seg_starts[i]
        next_start = seg_starts[i + 1] if i + 1 < n else total_duration
        orig_end = seg_ends[i] if (seg_ends is not None and i < len(seg_ends)) else next_start

        # Smart micro-shift: neu clip truoc tran nhe sang cau nay, day nhe
        # diem bat dau toi da max_nudge_sec (mien van giu >= 0.35s cho cau nay).
        placed_start = orig_start
        nudged = 0.0
        desired_min_start = prev_end + breath_margin if i > 0 else orig_start
        if desired_min_start > orig_start:
            needed = desired_min_start - orig_start
            max_allowed = min(
                max_nudge_sec,
                max(0.0, (next_start - orig_start) - 0.35),
            )
            nudged = min(needed, max_allowed)
            if nudged > 0.01:
                placed_start = orig_start + nudged
                nudged_count += 1
            else:
                nudged = 0.0

        available = max(0.15, next_start - placed_start - breath_margin)
        speaker_dur = max(0.15, min(orig_end, next_start) - placed_start)
        if raw_dur <= 0:
            placements.append(
                ClipPlacement(
                    index=i,
                    start_sec=round(placed_start, 3),
                    raw_duration_sec=raw_dur,
                    target_duration_sec=None,
                    effective_tempo=1.0,
                    nudged_sec=round(nudged, 3),
                    overflowed=False,
                )
            )
            prev_end = placed_start
            continue

        if raw_dur <= min(speaker_dur, available):
            # Clip da vua van trong khung nguoi noi goc -> giu nhip tu nhien (1.0x)
            tempo = min_base_tempo
            target_dur = raw_dur / tempo
            overflowed = False
        elif raw_dur <= available:
            # Dai hon speaker_dur mot chut nhung con khoang nghi truoc cau ke tiep ->
            # tang toc rat nhe (toi da max(base_tempo, 1.12x)) de khop nhip nguoi noi
            gentle_cap = max(base_tempo, DEFAULT_MAX_BASE_TEMPO)
            tempo = max(min_base_tempo, min(gentle_cap, raw_dur / speaker_dur))
            target_dur = raw_dur / tempo
            overflowed = False
        else:
            # Dai hon cua so toi cau ke tiep -> tang toc vua du de khong chong lan
            needed_tempo = raw_dur / available
            tempo = min(max_tempo, max(min_base_tempo, needed_tempo))
            target_dur = raw_dur / tempo
            overflowed = target_dur > (next_start - placed_start)
            if overflowed:
                overflow_count += 1

        apply_stretch = abs(tempo - 1.0) >= TEMPO_APPLY_THRESHOLD
        final_dur = target_dur if apply_stretch else raw_dur
        prev_end = placed_start + final_dur
        tempos.append(tempo if apply_stretch else 1.0)

        placements.append(
            ClipPlacement(
                index=i,
                start_sec=round(placed_start, 3),
                raw_duration_sec=round(raw_dur, 3),
                target_duration_sec=round(target_dur, 3) if apply_stretch else None,
                effective_tempo=round(tempo if apply_stretch else 1.0, 3),
                nudged_sec=round(nudged, 3),
                overflowed=overflowed,
            )
        )

    # Pass 2: Kiem tra lai voi moc start THUC TE cua cau ke tiep (sau khi da nudge).
    # Neu cau truoc van vuot qua cua so thuc te, cho phep tang toc khan cap len
    # toi EMERGENCY_MAX_TEMPO (1.65x) thay vi de audio_mixer cat mat 1-2 tu cuoi.
    refined: list[ClipPlacement] = []
    overflow_count = 0
    tempos = []
    for i, p in enumerate(placements):
        actual_next_start = placements[i + 1].start_sec if i + 1 < n else total_duration
        actual_window = max(0.15, actual_next_start - p.start_sec - breath_margin)
        cur_dur = p.target_duration_sec if p.target_duration_sec is not None else p.raw_duration_sec

        if p.raw_duration_sec <= 0 or cur_dur <= actual_window + 0.01:
            refined.append(
                ClipPlacement(
                    index=p.index,
                    start_sec=p.start_sec,
                    raw_duration_sec=p.raw_duration_sec,
                    target_duration_sec=p.target_duration_sec,
                    effective_tempo=p.effective_tempo,
                    nudged_sec=p.nudged_sec,
                    overflowed=False,
                )
            )
            tempos.append(p.effective_tempo)
            continue

        emergency_cap = max(max_tempo, EMERGENCY_MAX_TEMPO)
        needed_tempo = p.raw_duration_sec / actual_window
        final_tempo = min(emergency_cap, max(p.effective_tempo, needed_tempo))
        final_dur = p.raw_duration_sec / final_tempo
        still_overflows = final_dur > (actual_next_start - p.start_sec)
        if still_overflows:
            overflow_count += 1
        refined.append(
            ClipPlacement(
                index=p.index,
                start_sec=p.start_sec,
                raw_duration_sec=p.raw_duration_sec,
                target_duration_sec=round(final_dur, 3),
                effective_tempo=round(final_tempo, 3),
                nudged_sec=p.nudged_sec,
                overflowed=still_overflows,
            )
        )
        tempos.append(final_tempo)

    avg_tempo = sum(tempos) / len(tempos) if tempos else 1.0
    max_used = max(tempos) if tempos else 1.0
    return PacingPlan(
        placements=refined,
        stats=PacingStats(
            base_tempo=base_tempo,
            avg_tempo=round(avg_tempo, 3),
            max_tempo_used=round(max_used, 3),
            speech_density_ratio=density,
            nudged_count=nudged_count,
            overflow_count=overflow_count,
        ),
    )
