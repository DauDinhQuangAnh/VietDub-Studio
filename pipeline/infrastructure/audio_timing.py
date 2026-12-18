"""FFmpeg/ffprobe helper de do do dai va co-gian (time-stretch, giu nguyen cao
do) 1 file audio khop voi 1 khoang thoi gian muc tieu - dung boi
application/dub.py de can chinh do dai cau TTS sinh ra khop voi khung thoi
gian [start, end] cua segment phu de goc. Khong can model AI, chi goi
subprocess ffmpeg/ffprobe (cung style voi infrastructure/audio.py).
"""

import subprocess
from pathlib import Path


def adjust_neutral_voice(path: Path, rate_percent: int, pitch_hz: int) -> None:
    """Apply user controls to a neutral 24 kHz voice after any batch has been split."""
    if not (rate_percent or pitch_hz):
        return
    # The Hz control is approximate for synthesized voices with varying F0.
    pitch = max(0.80, min(1.25, 1.0 + pitch_hz / 160))
    tempo = max(0.5, min(1.5, 1.0 + rate_percent / 100))
    temp = path.with_suffix(".adjusted.wav")
    try:
        filters = [
            f"rubberband=pitch={pitch:.6f}:tempo={tempo:.6f}:formant=preserved",
            f"asetrate={round(24000 * pitch)},aresample=24000,"
            f"atempo={1 / pitch:.6f},atempo={tempo:.6f}",
        ]
        for index, af in enumerate(filters):
            result = subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-i", str(path), "-af", af, str(temp)],
                capture_output=True,
                check=index > 0,
            )
            if result.returncode == 0:
                temp.replace(path)
                return
    finally:
        temp.unlink(missing_ok=True)


def probe_duration_seconds(path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    result = subprocess.run(cmd, check=True, capture_output=True, text=True)
    return float(result.stdout.strip())


def probe_video_dimensions(path: Path) -> tuple[int, int] | None:
    """Tra ve (width, height) hien thi thuc te cua video (co tinh rotation)."""
    import json

    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height:stream_tags=rotate:stream_side_data=rotation",
        "-of",
        "json",
        str(path),
    ]
    try:
        result = subprocess.run(cmd, check=True, capture_output=True, text=True)
        payload = json.loads(result.stdout or "{}")
        streams = payload.get("streams") or []
        if not streams:
            return None
        stream = streams[0]
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
        if width <= 0 or height <= 0:
            return None
        rotation = 0
        tags = stream.get("tags") or {}
        if "rotate" in tags:
            rotation = abs(int(float(tags["rotate"]))) % 360
        for sd in stream.get("side_data_list") or []:
            if isinstance(sd, dict) and "rotation" in sd:
                rotation = abs(int(float(sd["rotation"]))) % 360
        if rotation in (90, 270):
            return (height, width)
        return (width, height)
    except Exception:
        return None


def _clamp_atempo_factors(factor: float) -> list[float]:
    """Ffmpeg atempo chi nhan gia tri trong [0.5, 2.0] moi lan goi - tach 1
    factor bat ky (>0) thanh chuoi factor con trong khoang do, nhan lai voi
    nhau bang dung factor goc. Ham thuan, khong goi ffmpeg - test duoc rieng
    (xem tests/test_audio_timing.py).
    """
    if factor <= 0:
        raise ValueError("Hệ số phải lớn hơn 0.")
    factors: list[float] = []
    remaining = factor
    while remaining > 2.0:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        factors.append(0.5)
        remaining /= 0.5
    factors.append(remaining)
    return factors


def time_stretch_to_duration(input_path: Path, output_path: Path, target_duration: float) -> None:
    if target_duration <= 0:
        raise ValueError("Thời lượng mục tiêu phải lớn hơn 0.")
    current_duration = probe_duration_seconds(input_path)
    factor = current_duration / target_duration
    atempo_chain = ",".join(f"atempo={f:.6f}" for f in _clamp_atempo_factors(factor))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-i", str(input_path), "-filter:a", atempo_chain, str(output_path)]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def trim_clip_silence(
    input_path: Path,
    output_path: Path,
    threshold_db: float = -36.0,
    pad_ms: int = 20,
    compress_internal_pauses: bool = True,
    max_internal_pause_ms: int = 280,
    target_internal_pause_ms: int = 160,
) -> float:
    """Cat khoang lang thua o dau/cuoi clip TTS va chi rut gon nhe cac khoang
    khung qua dai (>280ms -> 160ms), giu nguyen nhip lay hoi tu nhien trong cau.
    Tra ve tong so giay khoang lang da loai bo.
    """
    import numpy as np
    import soundfile as sf

    data, sample_rate = sf.read(str(input_path), dtype="float32")
    if data.size == 0:
        return 0.0

    mono = data.mean(axis=1) if data.ndim > 1 else data
    threshold = 10.0 ** (threshold_db / 20.0)
    active = np.flatnonzero(np.abs(mono) >= threshold)
    if active.size == 0:
        return 0.0

    pad_samples = int(sample_rate * pad_ms / 1000.0)
    start_idx = max(0, int(active[0]) - pad_samples)
    end_idx = min(len(mono), int(active[-1]) + pad_samples + 1)
    trimmed = mono[start_idx:end_idx].copy()

    if compress_internal_pauses and len(trimmed) > int(sample_rate * 0.4):
        win = max(1, int(sample_rate * 0.01))  # 10ms frame
        n_frames = len(trimmed) // win
        if n_frames > 0:
            frames = trimmed[: n_frames * win].reshape(n_frames, win)
            is_silent = np.max(np.abs(frames), axis=1) < threshold
            max_pause_frames = max(1, max_internal_pause_ms // 10)
            keep_pause_frames = max(1, target_internal_pause_ms // 10)

            pieces: list[np.ndarray] = []
            idx = 0
            while idx < n_frames:
                if not is_silent[idx]:
                    run_start = idx
                    while idx < n_frames and not is_silent[idx]:
                        idx += 1
                    pieces.append(trimmed[run_start * win : idx * win])
                else:
                    run_start = idx
                    while idx < n_frames and is_silent[idx]:
                        idx += 1
                    run_len = idx - run_start
                    if run_len > max_pause_frames:
                        half = keep_pause_frames // 2
                        head = trimmed[run_start * win : (run_start + half) * win]
                        tail = trimmed[(idx - (keep_pause_frames - half)) * win : idx * win]
                        pieces.append(head)
                        pieces.append(tail)
                    else:
                        pieces.append(trimmed[run_start * win : idx * win])
            if n_frames * win < len(trimmed):
                pieces.append(trimmed[n_frames * win :])
            if pieces:
                trimmed = np.concatenate(pieces)

    # Fade-in/out 10ms de khong bi tieng "tach" o mep cat
    fade_samples = min(int(sample_rate * 0.01), len(trimmed) // 4)
    if fade_samples > 1:
        ramp = np.linspace(0.0, 1.0, fade_samples, dtype=np.float32)
        trimmed[:fade_samples] *= ramp
        trimmed[-fade_samples:] *= ramp[::-1]

    removed_sec = (len(mono) - len(trimmed)) / sample_rate
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_path), trimmed, sample_rate)
    return max(0.0, float(removed_sec))
