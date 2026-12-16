"""FFmpeg cho Hook 3 giay dau.

- Do thong tin luong (thoi luong, FPS, pixel format, sample rate) bang ffprobe.
- Tim doan im lang mo dau bang `silencedetect`.
- Cham diem chuyen dong (scene score) va nang luong am thanh de chon teaser.
- Dung `prepared_source` = [teaser] + [noi dung chinh da cat dau/cuoi] trong 1 lenh,
  giu nguyen do phan giai, FPS, pixel format va sample rate goc.

Moi ham dung lenh tach rieng thanh ham thuan de unit test khong can ffmpeg that.
Teaser va noi dung chinh duoc doc tu 2 input rieng (`-ss` chinh xac khung hinh) thay vi
`split` 1 input: tranh ffmpeg phai dem toan bo khung hinh tu dau video toi diem teaser
trong RAM (teaser nam o nua sau video nhung lai phat truoc).
"""

from __future__ import annotations

import json
import math
import re
import subprocess
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path

LEADING_SILENCE_NOISE_DB = -35
LEADING_SILENCE_MIN_SEC = 0.8
LEADING_SILENCE_SCAN_SEC = 30.0
ANALYSIS_FPS = 4
SCENE_CUT_THRESHOLD = 0.3
ENERGY_SAMPLE_RATE = 8000
ENERGY_WINDOW_SEC = 0.25
PREPARED_CRF = 18
PREPARED_PRESET = "veryfast"
PREPARED_AUDIO_BITRATE = "192k"
END_FADE_SEC = 0.25
EDGE_FADE_SEC = 0.02
X264_PIX_FMTS = {"yuv420p", "yuv422p", "yuv444p", "yuv420p10le", "yuv422p10le", "nv12"}
BADGE_COLOR_BGR = "&H0015CCFA"  # vang #FACC15 (ASS dung thu tu BGR)


@dataclass(frozen=True)
class MediaInfo:
    duration: float
    width: int | None = None
    height: int | None = None
    fps: str | None = None
    pix_fmt: str | None = None
    has_audio: bool = True
    sample_rate: int | None = None
    channels: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> MediaInfo:
        allowed = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in allowed})

    @property
    def fps_value(self) -> float | None:
        return fps_to_float(self.fps)


def fps_to_float(rate: str | None) -> float | None:
    if not rate:
        return None
    try:
        value = float(Fraction(str(rate)))
    except (ValueError, ZeroDivisionError):
        return None
    return value if 1.0 <= value <= 120.0 else None


def parse_media_info(payload: dict) -> MediaInfo:
    """Ham thuan: doi JSON ffprobe (-show_streams -show_format) thanh MediaInfo."""
    streams = payload.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    durations = [payload.get("format", {}).get("duration"), video.get("duration")]
    duration = next((float(d) for d in durations if d not in (None, "", "N/A")), 0.0)
    rate = video.get("r_frame_rate")
    if fps_to_float(rate) is None:
        rate = video.get("avg_frame_rate")
    if fps_to_float(rate) is None:
        rate = None
    return MediaInfo(
        duration=duration,
        width=int(video["width"]) if video.get("width") else None,
        height=int(video["height"]) if video.get("height") else None,
        fps=rate,
        pix_fmt=video.get("pix_fmt"),
        has_audio=audio is not None,
        sample_rate=int(audio["sample_rate"]) if audio and audio.get("sample_rate") else None,
        channels=int(audio["channels"]) if audio and audio.get("channels") else None,
    )


def probe_media_info(path: Path) -> MediaInfo:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_streams",
        "-show_format",
        "-of",
        "json",
        str(path),
    ]
    result = subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf8")
    return parse_media_info(json.loads(result.stdout or "{}"))


def build_silence_command(
    path: Path,
    scan_seconds: float = LEADING_SILENCE_SCAN_SEC,
    noise_db: int = LEADING_SILENCE_NOISE_DB,
    min_silence: float = LEADING_SILENCE_MIN_SEC,
) -> list[str]:
    return [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-t",
        f"{scan_seconds:.3f}",
        "-i",
        str(path),
        "-vn",
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_silence}",
        "-f",
        "null",
        "-",
    ]


def parse_leading_silence(stderr: str, scan_seconds: float, tolerance: float = 0.05) -> float:
    """Tra ve moc ket thuc cua doan im lang bat dau tu 0s (0 neu khong co).

    Neu im lang keo dai het vung quet ma khong co `silence_end`, tra ve `scan_seconds`.
    """
    starts = re.findall(r"silence_start:\s*(-?[\d.]+)", stderr)
    if not starts or float(starts[0]) > tolerance:
        return 0.0
    ends = re.findall(r"silence_end:\s*([\d.]+)", stderr)
    return float(ends[0]) if ends else float(scan_seconds)


def detect_leading_silence(path: Path, scan_seconds: float = LEADING_SILENCE_SCAN_SEC) -> float:
    cmd = build_silence_command(path, scan_seconds)
    result = subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf8")
    return parse_leading_silence(result.stderr, scan_seconds)


def build_scene_command(
    path: Path, start: float, duration: float, fps: int | None = ANALYSIS_FPS
) -> list[str]:
    """`fps` = so mau/giay de cham chuyen dong; None = moi khung hinh (do diem cat chinh xac)."""
    sampler = f"fps={fps}," if fps else ""
    return [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(path),
        "-an",
        "-vf",
        f"{sampler}scale=160:-2,select='gte(scene,0)',metadata=print",
        "-f",
        "null",
        "-",
    ]


_PTS_RE = re.compile(r"pts_time:\s*(-?[\d.]+)")
_SCENE_RE = re.compile(r"lavfi\.scene_score=\s*([\d.]+)")


def parse_scene_scores(stderr: str, offset: float) -> list[tuple[float, float]]:
    """Ham thuan: doc log `metadata=print` -> [(giay tuyet doi, scene score)]."""
    samples: list[tuple[float, float]] = []
    current: float | None = None
    for line in stderr.splitlines():
        pts = _PTS_RE.search(line)
        if pts:
            current = float(pts.group(1))
            continue
        score = _SCENE_RE.search(line)
        if score and current is not None:
            samples.append((round(offset + current, 3), float(score.group(1))))
            current = None
    return samples


def scene_scores(path: Path, start: float, end: float) -> list[tuple[float, float]]:
    cmd = build_scene_command(path, start, max(0.1, end - start))
    result = subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf8")
    return parse_scene_scores(result.stderr, start)


def scene_cut_near(
    path: Path, start: float, end: float, threshold: float = SCENE_CUT_THRESHOLD
) -> float | None:
    """Moc giay chinh xac (theo khung hinh goc) cua diem cat canh dau tien trong [start, end]."""
    start = max(0.0, start)
    cmd = build_scene_command(path, start, max(0.1, end - start), fps=None)
    result = subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf8")
    return first_scene_cut(parse_scene_scores(result.stderr, start), threshold)


def first_scene_cut(
    samples: list[tuple[float, float]], threshold: float = SCENE_CUT_THRESHOLD
) -> float | None:
    """Ham thuan: khung dau tien co scene score >= nguong (bo khung 0, khong co khung truoc)."""
    return next((t for t, v in samples[1:] if v >= threshold), None)


def rms_windows(
    samples, rate: int, window: float = ENERGY_WINDOW_SEC, offset: float = 0.0
) -> list[tuple[float, float]]:
    """Ham thuan: RMS (0..1) cua tung cua so `window` giay tren mang int16."""
    import numpy as np

    data = np.asarray(samples, dtype=np.float32) / 32768.0
    size = max(1, int(rate * window))
    count = len(data) // size
    if not count:
        return []
    frames = data[: count * size].reshape(count, size)
    values = np.sqrt(np.mean(frames * frames, axis=1))
    return [(round(offset + i * window, 3), float(v)) for i, v in enumerate(values)]


def audio_energy(path: Path, start: float, end: float) -> list[tuple[float, float]]:
    import numpy as np

    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{max(0.1, end - start):.3f}",
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(ENERGY_SAMPLE_RATE),
        "-f",
        "s16le",
        "-",
    ]
    result = subprocess.run(cmd, check=True, capture_output=True)
    samples = np.frombuffer(result.stdout, dtype=np.int16)
    return rms_windows(samples, ENERGY_SAMPLE_RATE, offset=start)


def _ass_escape(text: str) -> str:
    cleaned = " ".join(str(text).split())
    return cleaned.replace("\\", "/").replace("{", "(").replace("}", ")")


def build_badge_ass(text: str, width: int, height: int, duration: float) -> str:
    """ASS 1 dong chu noi tren doan teaser: hop vang, chu den dam, canh tren giua."""
    short = min(width, height)
    size = max(24, round(short * 0.068))
    # Khung doc: day chu noi xuong duoi thanh tab tren cung cua app TikTok (vung an toan),
    # khong bi giao dien che mat. Khung ngang giu le cu.
    margin_v = max(24, round(height * (0.14 if height > width else 0.075)))
    margin_h = max(16, round(width * 0.06))
    end = _ass_time(max(0.1, duration))
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Badge,Be Vietnam Pro,{size},&H00101010,&H00101010,{BADGE_COLOR_BGR},"
        f"&H64000000,-1,0,0,0,100,100,0,0,3,{max(6, round(size * 0.28))},0,8,"
        f"{margin_h},{margin_h},{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        f"Dialogue: 0,0:00:00.00,{end},Badge,,0,0,0,,"
        f"{{\\fad(120,0)}}{_ass_escape(text)}\n"
    )


def _ass_time(seconds: float) -> str:
    centis = int(round(seconds * 100))
    hours, rem = divmod(centis, 360000)
    mins, rem = divmod(rem, 6000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{mins:02d}:{secs:02d}.{cs:02d}"


def _num(value: float) -> str:
    """Lam tron XUONG toi micro giay: `-ss` dat dung (hoac ngay truoc) moc khung hinh nen
    ffmpeg khong bo mat khung dau tien cua doan cat (trim giu khung co pts >= moc)."""
    return f"{math.floor(value * 1e6 + 1e-4) / 1e6:.6f}"


def build_prepare_command(
    input_path: Path,
    output_path: Path,
    info: MediaInfo,
    *,
    main_start: float,
    main_end: float,
    teaser_start: float | None = None,
    teaser_duration: float = 0.0,
    badge_ass: str | None = None,
    flash_sec: float = 0.15,
    fade_end: bool = False,
) -> list[str]:
    """Ham thuan: lenh ffmpeg dung prepared_source.

    `badge_ass` la TEN tep .ass tuong doi (lenh chay voi cwd = thu muc chua tep) vi filter
    `ass=` parse sai dau `:` cua duong dan Windows (cung ly do voi burn_subtitles).
    """
    main_len = max(0.1, main_end - main_start)
    has_teaser = teaser_start is not None and teaser_duration > 0
    pix_fmt = info.pix_fmt if info.pix_fmt in X264_PIX_FMTS else "yuv420p"
    cmd = ["ffmpeg", "-y", "-hide_banner", "-nostats"]
    if has_teaser:
        cmd += ["-ss", _num(teaser_start), "-t", _num(teaser_duration), "-i", str(input_path)]
    cmd += ["-ss", _num(main_start), "-t", _num(main_len), "-i", str(input_path)]
    main_idx = 1 if has_teaser else 0
    steps: list[str] = []

    main_video = [f"[{main_idx}:v:0]setpts=PTS-STARTPTS"]
    if has_teaser and flash_sec > 0:
        main_video.append(f"fade=t=in:st=0:d={_num(min(0.1, flash_sec))}:color=white")
    main_video.append(f"format={pix_fmt}[mv]")
    steps.append(",".join(main_video))
    if info.has_audio:
        main_audio = [f"[{main_idx}:a:0]asetpts=PTS-STARTPTS"]
        if has_teaser:
            main_audio.append(f"afade=t=in:st=0:d={_num(EDGE_FADE_SEC)}")
        if fade_end and main_len > END_FADE_SEC * 2:
            main_audio.append(f"afade=t=out:st={_num(main_len - END_FADE_SEC)}:d={END_FADE_SEC}")
        steps.append(",".join(main_audio) + "[ma]")

    if has_teaser:
        teaser_video = ["[0:v:0]setpts=PTS-STARTPTS"]
        if badge_ass:
            teaser_video.append(f"ass={badge_ass}")
        if flash_sec > 0 and teaser_duration > flash_sec * 2:
            teaser_video.append(
                f"fade=t=out:st={_num(teaser_duration - flash_sec)}:d={_num(flash_sec)}:color=white"
            )
        teaser_video.append(f"format={pix_fmt}[tv]")
        steps.append(",".join(teaser_video))
        if info.has_audio:
            steps.append(
                "[0:a:0]asetpts=PTS-STARTPTS,"
                f"afade=t=in:st=0:d={_num(EDGE_FADE_SEC)},"
                f"afade=t=out:st={_num(teaser_duration - 0.06)}:d=0.06[ta]"
            )
            steps.append("[tv][ta][mv][ma]concat=n=2:v=1:a=1[vout][aout]")
        else:
            steps.append("[tv][mv]concat=n=2:v=1:a=0[vout]")
        video_label, audio_label = "[vout]", "[aout]" if info.has_audio else None
    else:
        video_label, audio_label = "[mv]", "[ma]" if info.has_audio else None

    cmd += ["-filter_complex", ";".join(steps), "-map", video_label]
    if audio_label:
        cmd += ["-map", audio_label]
    if info.fps_value:
        cmd += ["-r", str(info.fps)]
    cmd += [
        "-c:v",
        "libx264",
        "-preset",
        PREPARED_PRESET,
        "-crf",
        str(PREPARED_CRF),
        "-pix_fmt",
        pix_fmt,
    ]
    if audio_label:
        cmd += ["-c:a", "aac", "-b:a", PREPARED_AUDIO_BITRATE]
        if info.sample_rate:
            cmd += ["-ar", str(info.sample_rate)]
        if info.channels:
            cmd += ["-ac", str(info.channels)]
    cmd += ["-movflags", "+faststart", str(output_path)]
    return cmd


def render_prepared_source(
    input_path: Path,
    output_path: Path,
    info: MediaInfo,
    *,
    main_start: float,
    main_end: float,
    teaser_start: float | None = None,
    teaser_duration: float = 0.0,
    badge_text: str | None = None,
    flash_sec: float = 0.15,
    fade_end: bool = False,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    badge_name = None
    badge_path = None
    if badge_text and teaser_start is not None and info.width and info.height:
        badge_path = output_path.with_name(output_path.stem + "_badge.ass")
        badge_path.write_text(
            build_badge_ass(badge_text, info.width, info.height, teaser_duration),
            encoding="utf-8",
        )
        badge_name = badge_path.name
    cmd = build_prepare_command(
        input_path.resolve(),
        output_path.resolve(),
        info,
        main_start=main_start,
        main_end=main_end,
        teaser_start=teaser_start,
        teaser_duration=teaser_duration,
        badge_ass=badge_name,
        flash_sec=flash_sec,
        fade_end=fade_end,
    )
    try:
        subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf8",
            errors="replace",
            cwd=str(output_path.parent),
        )
    except subprocess.CalledProcessError as exc:
        tail = " ".join((exc.stderr or "").strip().splitlines()[-3:])
        raise RuntimeError(f"FFmpeg không dựng được video hook: {tail}") from exc
    finally:
        if badge_path is not None:
            badge_path.unlink(missing_ok=True)
    return output_path


def build_stt_audio_command(video_path: Path, output_path: Path, mute_until: float) -> list[str]:
    """Am thanh cho STT: tat tieng doan teaser (doan nay lap lai noi dung phia sau, cau hook
    se doc de len) de nhan dien chi ra loi thoai cua noi dung chinh, dung timeline."""
    return [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vn",
        "-af",
        f"volume=0:enable='lt(t,{_num(mute_until)})'",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]


def build_stt_audio(video_path: Path, output_path: Path, mute_until: float) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_stt_audio_command(video_path, output_path, mute_until)
    subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf8")
    return output_path
