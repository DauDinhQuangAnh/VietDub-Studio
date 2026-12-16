"""Hook 3 giay dau: lap ke hoach timeline, dung prepared_source va chen cau hook mo dau.

Kien truc dong bo timeline: thay vi tinh offset cho tung lop (giong, nhac nen AI, BGM,
phu de), video nguon duoc tien xu ly MOT LAN thanh `prepared_source`:

    [teaser L giay] + [noi dung chinh: cat dau tinh .. bo X giay cuoi]

Toan bo pipeline phia sau (STT, dich, TTS, tach nhac UVR, mux, hardsub) chay tren tep nay
nen moi lop tu dong cung 1 timeline. Tep goc trong thu muc job khong bao gio bi ghi de.

Khoa StageCache:
- `audio identity` (thay `StageCache.source`): nguon goc + ke hoach cat/teaser. Doi bat ky
  moc nao -> nhan dien/dich/giong/nhac tach lai dung timeline moi.
- `video identity` (them vao khoa ban phoi sach): audio identity + chu noi tren teaser.
  Doi chu noi chi render lai hinh, giu nguyen nhan dien, ban dich, giong va nhac da tach.
- Khi tat hook, khoa giu y nguyen nhu truoc -> cache cu van dung duoc.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from types import ModuleType

from pipeline.application.stage_cache import StageCache, key
from pipeline.domain.subtitle_types import SubtitleSegment

HOOK_LEAD_BUFFER_SEC = 0.15
HOOK_MIN_SILENCE_SEC = 0.8
MAX_LEAD_TRIM_SEC = 20.0
MAX_LEAD_TRIM_RATIO = 0.25
MIN_MAIN_SEC = 1.0
MIN_MAIN_AFTER_TEASER_SEC = 2.0
TEASER_WINDOW = (0.55, 0.85)
TEASER_STEP_SEC = 0.25
TEASER_FLASH_SEC = 0.15
TEASER_MOTION_WEIGHT = 0.6
SCENE_CUT_SCORE = 0.3
VI_WORDS_PER_SEC = 4.2
HOOK_MIN_WORDS = 6
HOOK_MAX_WORDS = 16
NO_TEASER_HOOK_WINDOW_SEC = 3.0
# Cau bat dau truoc moc het teaser nhung ket thuc qua moc nay la loi that cua noi dung chinh
# (VAD dem som), khong phai cau hook cu: giu lai va keo moc bat dau len het teaser.
HOOK_SPILL_SEC = 0.35
DURATION_TOLERANCE_SEC = 0.35
# Tep tro trong thu muc output cua tung run: duong dan (tuong doi thu muc job) toi video
# da dung trong stage_cache, de trinh sua phu de xem dung timeline cua phien ban do.
HOOK_SOURCE_POINTER = "hook_source.txt"


def prep_inputs(options: dict) -> dict | None:
    """Cac tuy chon lam thay doi TIMELINE video nguon. None = khong can tien xu ly."""
    hook = options.get("hook") or {}
    source = options.get("source") or {}
    trim_end = float(source.get("trim_end_seconds") or 0)
    teaser = hook.get("teaser_mode") or "off"
    trim_lead = bool(hook.get("trim_leading_silence"))
    if not (trim_lead or teaser != "off" or trim_end > 0):
        return None
    data: dict = {
        "trim_leading_silence": trim_lead,
        "trim_end_seconds": round(trim_end, 3),
        "teaser_mode": teaser,
    }
    if teaser != "off":
        data["teaser_duration_sec"] = round(float(hook.get("teaser_duration_sec") or 2.2), 3)
    if teaser == "manual":
        data["teaser_start_sec"] = round(float(hook.get("teaser_start_sec") or 0), 3)
    return data


def verbal_inputs(options: dict) -> dict | None:
    """Tuy chon cau hook mo dau (chi anh huong ban dich, khong doi timeline)."""
    hook = options.get("hook") or {}
    mode = hook.get("verbal_hook_mode") or "off"
    if mode == "off":
        return None
    return {"mode": mode, "text": hook.get("verbal_hook_text") if mode == "custom" else None}


def badge_text(options: dict) -> str | None:
    hook = options.get("hook") or {}
    if (hook.get("teaser_mode") or "off") == "off":
        return None
    return hook.get("teaser_badge_text") or None


def hook_word_budget(window_sec: float, rate_percent: int = 8) -> int:
    """So tu toi da de cau hook doc tron trong `window_sec` o toc do `rate_percent`."""
    rate = max(-30, min(50, int(rate_percent)))
    words = round(max(0.0, window_sec) * VI_WORDS_PER_SEC * (1 + rate / 100))
    return max(HOOK_MIN_WORDS, min(HOOK_MAX_WORDS, words))


def count_words(text: str | None) -> int:
    return len(str(text or "").split())


@dataclass(frozen=True)
class HookPlan:
    """Ke hoach timeline (giay, theo video GOC tru teaser_duration)."""

    source_duration: float
    main_start: float
    main_end: float
    teaser_start: float | None = None
    teaser_duration: float = 0.0
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def main_duration(self) -> float:
        return self.main_end - self.main_start

    @property
    def main_offset(self) -> float:
        """Moc bat dau noi dung chinh trong prepared_source."""
        return self.teaser_duration

    @property
    def prepared_duration(self) -> float:
        return self.teaser_duration + self.main_duration

    @property
    def has_teaser(self) -> bool:
        return self.teaser_start is not None and self.teaser_duration > 0

    def to_prepared(self, original_sec: float) -> float:
        """Doi moc giay tren video goc sang moc tren prepared_source."""
        return self.main_offset + (original_sec - self.main_start)

    def identity(self) -> dict:
        return {
            "main_start": round(self.main_start, 3),
            "main_end": round(self.main_end, 3),
            "teaser_start": None if self.teaser_start is None else round(self.teaser_start, 3),
            "teaser_duration": round(self.teaser_duration, 3),
        }

    def to_dict(self) -> dict:
        data = asdict(self)
        data["notes"] = list(self.notes)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> HookPlan:
        return cls(
            source_duration=float(data["source_duration"]),
            main_start=float(data["main_start"]),
            main_end=float(data["main_end"]),
            teaser_start=None if data.get("teaser_start") is None else float(data["teaser_start"]),
            teaser_duration=float(data.get("teaser_duration") or 0.0),
            notes=tuple(data.get("notes") or ()),
        )


def snap_to_frames(seconds: float, fps: float | None) -> float:
    if not fps:
        return round(seconds, 3)
    return round(max(1, round(seconds * fps)) / fps, 6)


def _on_grid(seconds: float, fps: float | None) -> float:
    """Dua moc giay ve khung hinh gan nhat: video va audio cua moi doan cat dai bang nhau,
    tranh lech duoi video khi mux `-shortest` va lech 1 khung giua hinh va tieng."""
    return round(seconds * fps) / fps if fps else seconds


def teaser_search_window(main_start: float, main_end: float, length: float) -> tuple[float, float]:
    """Vung tim teaser: 55%-85% noi dung chinh (tranh 15% cuoi thuong la sponsor)."""
    span = main_end - main_start
    lo = main_start + TEASER_WINDOW[0] * span
    hi = main_start + TEASER_WINDOW[1] * span
    if hi - lo < length:
        hi = min(main_end, lo + length)
        lo = max(main_start, hi - length)
    return lo, hi


def _mean_between(samples: Sequence[tuple[float, float]], lo: float, hi: float) -> float:
    values = [v for t, v in samples if lo <= t < hi]
    return sum(values) / len(values) if values else 0.0


def pick_teaser_start(
    motion: Sequence[tuple[float, float]],
    energy: Sequence[tuple[float, float]],
    window_start: float,
    window_end: float,
    length: float,
    step: float = TEASER_STEP_SEC,
) -> float:
    """Chon diem bat dau teaser co chuyen dong + nang luong am thanh cao nhat.

    Diem = 0.6 * chuyen dong (chuan hoa) + 0.4 * nang luong (chuan hoa). Hoa thi lay diem
    som hon. Khong co du lieu -> lay giua vung tim.
    """
    last = max(window_start, window_end - length)
    candidates: list[float] = []
    current = window_start
    while current <= last + 1e-6:
        candidates.append(round(current, 3))
        current += step
    if not candidates:
        candidates = [round(window_start, 3)]
    motion_max = max((v for _, v in motion), default=0.0)
    energy_max = max((v for _, v in energy), default=0.0)
    if motion_max <= 0 and energy_max <= 0:
        return round((window_start + last) / 2, 3)

    def score(start: float) -> float:
        m = _mean_between(motion, start, start + length) / motion_max if motion_max > 0 else 0
        e = _mean_between(energy, start, start + length) / energy_max if energy_max > 0 else 0
        return TEASER_MOTION_WEIGHT * m + (1 - TEASER_MOTION_WEIGHT) * e

    best = max(candidates, key=lambda start: (round(score(start), 6), -start))
    # Bam vao diem cat canh ngay sau (neu co) de teaser mo bang 1 khung hinh dut khoat thay
    # vi vai khung hinh thua cua canh truoc. Neu chinh mau tai `best` da la diem cat/chuyen
    # dong manh thi giu nguyen.
    at_best = max((v for t, v in motion if best - 1e-6 <= t < best + step - 1e-6), default=0.0)
    if at_best >= SCENE_CUT_SCORE:
        return best
    cut = next(
        (
            t
            for t, v in sorted(motion)
            if best < t <= min(last, best + 2 * step) and v >= SCENE_CUT_SCORE
        ),
        None,
    )
    return round(cut, 3) if cut is not None else best


def plan_hook(
    prep: dict,
    *,
    duration: float,
    trim_seconds: float | None = None,
    leading_silence_end: float = 0.0,
    fps: float | None = None,
    pick_auto: Callable[[float, float, float], float] | None = None,
) -> HookPlan:
    """Ham thuan tinh moc cat dau/cuoi va vi tri teaser tren video goc."""
    if duration <= 0:
        raise ValueError("Không đọc được thời lượng video nguồn.")
    notes: list[str] = []
    main_end = duration
    trim_end = float(prep.get("trim_end_seconds") or 0)
    if trim_end > 0:
        main_end = duration - trim_end
    if trim_seconds:
        main_end = min(main_end, float(trim_seconds))
    main_start = 0.0
    if prep.get("trim_leading_silence") and leading_silence_end >= HOOK_MIN_SILENCE_SEC:
        cap = min(MAX_LEAD_TRIM_SEC, duration * MAX_LEAD_TRIM_RATIO)
        main_start = min(max(0.0, leading_silence_end - HOOK_LEAD_BUFFER_SEC), cap)
    if fps:
        main_start = _on_grid(main_start, fps)
        main_end = main_start + math.floor((main_end - main_start) * fps + 1e-6) / fps
    if main_end - main_start < MIN_MAIN_SEC:
        raise ValueError(
            "Video còn lại quá ngắn sau khi cắt đầu/cuối. Hãy giảm số giây bỏ đoạn cuối."
        )

    teaser_start = None
    teaser_duration = 0.0
    mode = prep.get("teaser_mode") or "off"
    if mode != "off":
        length = snap_to_frames(float(prep.get("teaser_duration_sec") or 2.2), fps)
        if main_end - main_start < length + MIN_MAIN_AFTER_TEASER_SEC:
            notes.append("Video quá ngắn để ghép teaser, bỏ qua teaser.")
        else:
            latest = main_end - length
            if mode == "manual":
                wanted = float(prep.get("teaser_start_sec") or 0)
                teaser_start = min(max(wanted, main_start), latest)
                if abs(teaser_start - wanted) > 0.01:
                    notes.append("Mốc teaser nằm ngoài đoạn giữ lại, đã tự căn vào trong.")
            else:
                lo, hi = teaser_search_window(main_start, main_end, length)
                chosen = pick_auto(lo, hi, length) if pick_auto else (lo + hi - length) / 2
                teaser_start = min(max(float(chosen), main_start), latest)
            teaser_start = round(_on_grid(teaser_start, fps), 6)
            teaser_duration = length
    return HookPlan(
        source_duration=round(duration, 3),
        main_start=round(main_start, 6),
        main_end=round(main_end, 6),
        teaser_start=teaser_start,
        teaser_duration=teaser_duration,
        notes=tuple(notes),
    )


def hook_audio_key(base_source_key: str, plan: HookPlan) -> str:
    return key("hook-audio-v1", base_source_key, plan.identity())


def hook_video_key(audio_key: str, badge: str | None) -> str:
    return key("hook-media-v1", audio_key, badge, TEASER_FLASH_SEC)


def _clock(seconds: float) -> str:
    mins, secs = divmod(max(0.0, seconds), 60)
    return f"{int(mins)}:{secs:04.1f}"


def describe_plan(plan: HookPlan) -> str:
    parts = []
    if plan.main_start > 0:
        parts.append(f"cắt {plan.main_start:.2f}s mở đầu tĩnh")
    if plan.has_teaser:
        parts.append(f"teaser {plan.teaser_duration:.2f}s từ {_clock(plan.teaser_start or 0)}")
    cut_end = plan.source_duration - plan.main_end
    if cut_end > 0.01:
        parts.append(f"bỏ {cut_end:.1f}s cuối")
    summary = ", ".join(parts) or "giữ nguyên timeline"
    return f"{summary} → thời lượng mới {_clock(plan.prepared_duration)}"


@dataclass
class PreparedSource:
    plan: HookPlan
    video: Path
    source_key: str
    video_key: str
    stt_path: Path
    temp_files: list[Path] = field(default_factory=list)
    media: ModuleType | None = None

    def stt_audio(self) -> Path:
        """Dau vao STT: video da dung, rieng doan teaser bi tat tieng (tao khi can)."""
        if not self.plan.has_teaser:
            return self.video
        if not (self.stt_path.is_file() and self.stt_path.stat().st_size):
            self.media.build_stt_audio(self.video, self.stt_path, self.plan.teaser_duration)
            self.temp_files.append(self.stt_path)
        return self.stt_path

    def cleanup(self) -> None:
        for path in self.temp_files:
            path.unlink(missing_ok=True)

    def save_pointer(self, out_dir: Path, root: Path) -> bool:
        """Ghi tep tro toi video da dung. Bo qua khi video chi la tep tam (cache tat)."""
        if self.video in self.temp_files:
            return False
        try:
            rel = self.video.resolve().relative_to(root.resolve())
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / HOOK_SOURCE_POINTER).write_text(rel.as_posix(), encoding="utf-8")
        except (OSError, ValueError):
            return False
        return True


def hook_source_path(out_dir: Path, root: Path) -> Path | None:
    """Video da dung hook cua 1 phien ban; None neu phien ban khong dung hook hoac tep da mat."""
    try:
        rel = (out_dir / HOOK_SOURCE_POINTER).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    base = root.resolve()
    path = (base / rel).resolve()
    if not rel or not path.is_relative_to(base) or not path.is_file():
        return None
    return path


def _default_media() -> ModuleType:
    from pipeline.infrastructure import media_hook

    return media_hook


def prepare_hook_source(
    input_path: Path,
    options: dict,
    cache: StageCache,
    temp_prefix: Path,
    *,
    media: ModuleType | None = None,
    log: Callable[[str], None] = print,
) -> PreparedSource | None:
    """Tao (hoac lay tu cache) prepared_source cho run hien tai. None neu khong bat hook."""
    prep = prep_inputs(options)
    if prep is None:
        return None
    media = media or _default_media()
    trim_seconds = (options.get("source") or {}).get("trim_seconds")
    plan_key = key("hook-plan-v1", cache.source, prep, trim_seconds)
    saved = cache.load("hook_plan.json", plan_key)
    plan = info = None
    if isinstance(saved, dict):
        try:
            plan = HookPlan.from_dict(saved["plan"])
            info = media.MediaInfo.from_dict(saved["info"])
        except (TypeError, KeyError, ValueError):
            plan = info = None
    if plan is None or info is None:
        info = media.probe_media_info(input_path)
        lead = 0.0
        if prep["trim_leading_silence"] and info.has_audio:
            lead = media.detect_leading_silence(input_path)

        def pick_auto(lo: float, hi: float, length: float) -> float:
            try:
                motion = media.scene_scores(input_path, lo, hi)
            except Exception as exc:
                log(f"[hook] Không đo được chuyển động ({type(exc).__name__}).")
                motion = []
            energy: list = []
            if info.has_audio:
                try:
                    energy = media.audio_energy(input_path, lo, hi)
                except Exception as exc:
                    log(f"[hook] Không đo được năng lượng âm thanh ({type(exc).__name__}).")
            start = pick_teaser_start(motion, energy, lo, hi, length)
            # Mau 4 khung/giay chi cho biet diem cat canh xap xi (+-0.125s): do lai o FPS
            # goc quanh diem da chon de teaser mo dung khung hinh dau cua canh moi.
            try:
                cut = media.scene_cut_near(
                    input_path, start - TEASER_STEP_SEC, start + TEASER_STEP_SEC
                )
            except Exception as exc:
                log(f"[hook] Không dò được điểm cắt cảnh ({type(exc).__name__}).")
                cut = None
            return round(cut, 6) if cut is not None else start

        plan = plan_hook(
            prep,
            duration=info.duration,
            trim_seconds=trim_seconds,
            leading_silence_end=lead,
            fps=info.fps_value,
            pick_auto=pick_auto,
        )
        cache.save("hook_plan.json", plan_key, {"plan": plan.to_dict(), "info": info.to_dict()})
    for note in plan.notes:
        log(f"[hook] {note}")

    audio_key = hook_audio_key(cache.source, plan)
    badge = badge_text(options) if plan.has_teaser else None
    video_key = hook_video_key(audio_key, badge)
    media_name = "prepared.mp4"
    temp_video = temp_prefix.with_name(temp_prefix.name + ".mp4")
    temp_files: list[Path] = []
    if cache.load("prepared.json", video_key, media_name):
        video = cache.path(media_name, video_key)
    else:
        log(f"[hook] Đang dựng video nguồn mới: {describe_plan(plan)}.")
        media.render_prepared_source(
            input_path,
            temp_video,
            info,
            main_start=plan.main_start,
            main_end=plan.main_end,
            teaser_start=plan.teaser_start,
            teaser_duration=plan.teaser_duration,
            badge_text=badge,
            flash_sec=TEASER_FLASH_SEC,
            fade_end=plan.main_end < plan.source_duration - 0.01,
        )
        actual = media.probe_media_info(temp_video).duration
        if abs(actual - plan.prepared_duration) > DURATION_TOLERANCE_SEC:
            temp_video.unlink(missing_ok=True)
            raise RuntimeError(
                f"Video hook lệch thời lượng ({actual:.2f}s, cần {plan.prepared_duration:.2f}s)."
            )
        cache.save("prepared.json", video_key, plan.to_dict(), media_name, temp_video)
        cached = cache.path(media_name, video_key)
        if cache.enabled and cached.is_file() and cached.stat().st_size:
            temp_video.unlink(missing_ok=True)
            video = cached
        else:
            video = temp_video
            temp_files.append(temp_video)
    stt_path = temp_prefix.with_name(temp_prefix.name + "_stt.wav")
    return PreparedSource(
        plan=plan,
        video=video,
        source_key=audio_key,
        video_key=video_key,
        stt_path=stt_path,
        temp_files=temp_files,
        media=media,
    )


def insert_verbal_hook(
    segments: list[SubtitleSegment], text: str, teaser_duration: float
) -> list[SubtitleSegment]:
    """Dat cau hook vao timeline (idempotent, an toan khi ap lai len ban nhap da duyet).

    - Co teaser: cau hook chiem dung khung [0, L) cua teaser. Bo cau nam gon trong khung
      (cau hook cu khi ap lai). Cau bat dau som hon L do VAD cua Whisper dem truoc tieng
      noi (~0.3s) nhung ket thuc ro rang trong noi dung chinh duoc giu lai va keo moc bat
      dau len L -> cau 1 khong bi mat, khong bi de.
    - Khong teaser: thay noi dung cau dau tien, giu nguyen moc thoi gian.
    """
    text = " ".join(str(text).split())
    if not text:
        return segments
    if teaser_duration > 0:
        start_at = round(teaser_duration, 3)
        rest = []
        for s in segments:
            if s.start < teaser_duration - 0.01 and s.end <= teaser_duration + HOOK_SPILL_SEC:
                continue  # nam gon trong khung teaser
            if s.start < teaser_duration:
                if s.end <= start_at:
                    continue
                s = replace(s, start=start_at)
            rest.append(s)
        end = teaser_duration
        if rest:
            end = max(0.3, min(end, rest[0].start))
        speaker = rest[0].speaker if rest else None
        return [SubtitleSegment(0.0, round(end, 3), text, speaker), *rest]
    if not segments:
        return segments
    return [replace(segments[0], text=text), *segments[1:]]


HookWriter = Callable[..., str | None]


@dataclass
class VerbalHook:
    """Cau hook mo dau: AI viet (auto_viral) hoac nguoi dung tu nhap (custom)."""

    mode: str
    text: str | None
    teaser_duration: float
    max_words: int
    target_language: str = "vi"
    focus: tuple[float, float] | None = None
    writer: HookWriter | None = None
    log: Callable[[str], None] = print

    @property
    def window(self) -> float:
        return self.teaser_duration or NO_TEASER_HOOK_WINDOW_SEC

    @property
    def identity(self) -> dict:
        return {
            "v": "verbal-hook-v1",
            "mode": self.mode,
            "text": self.text if self.mode == "custom" else None,
            "teaser": round(self.teaser_duration, 3),
            "max_words": self.max_words,
        }

    def apply(self, segments: list[SubtitleSegment]) -> tuple[list[SubtitleSegment], bool]:
        """Tra ve (phu de da chen hook, co nen luu cache hay khong)."""
        if self.mode == "custom":
            text = self.text or ""
            words = count_words(text)
            if words > self.max_words:
                self.log(
                    f"[hook] Câu hook dài {words} từ, vượt {self.max_words} từ cho khung "
                    f"{self.window:.1f}s; hệ thống sẽ tăng tốc nhẹ để không đè câu sau."
                )
            return insert_verbal_hook(segments, text, self.teaser_duration), True
        text = None
        if self.writer is not None and segments:
            lines = [s.text for s in segments]
            focus_lines = None
            if self.focus:
                lo, hi = self.focus
                focus_lines = [s.text for s in segments if s.end > lo and s.start < hi] or None
            try:
                text = self.writer(
                    script_lines=lines,
                    target_language=self.target_language,
                    max_words=self.max_words,
                    window_sec=self.window,
                    replace_line=None if self.teaser_duration else lines[0],
                    teaser_lines=focus_lines,
                )
            except Exception as exc:
                self.log(f"[hook] AI chưa viết được câu hook ({type(exc).__name__}).")
        if not text:
            self.log("[hook] Không tạo được câu hook tự động, giữ nguyên câu mở đầu.")
            return segments, False
        self.log(f"[hook] Câu hook mở đầu: {text}")
        return insert_verbal_hook(segments, text, self.teaser_duration), True


def build_verbal_hook(
    options: dict,
    plan: HookPlan | None,
    *,
    writer: HookWriter | None = None,
    log: Callable[[str], None] = print,
) -> VerbalHook | None:
    verbal = verbal_inputs(options)
    if verbal is None:
        return None
    dubbing = options.get("dubbing") or {}
    teaser = plan.teaser_duration if plan and plan.has_teaser else 0.0
    window = teaser or NO_TEASER_HOOK_WINDOW_SEC
    focus = None
    if plan and plan.has_teaser:
        start = plan.to_prepared(plan.teaser_start or 0.0)
        focus = (max(teaser, start - 1.5), start + plan.teaser_duration + 1.5)
    return VerbalHook(
        mode=verbal["mode"],
        text=verbal["text"],
        teaser_duration=teaser,
        max_words=hook_word_budget(window, int(dubbing.get("rate_percent") or 0)),
        target_language=str(dubbing.get("target_language") or "vi"),
        focus=focus,
        writer=writer,
        log=log,
    )
