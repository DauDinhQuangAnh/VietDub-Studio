"""Dung 1 track audio day du theo timeline goc tu cac doan TTS raw, roi mux
(ghep) track do vao video goc thay the audio cu - buoc cuoi cua flow long
tieng (application/dub.py).

`build_dub_track` dung numpy de dat tung clip vao dung vi tri offset trong 1
mang zero (khoang lang giua cac cau se la im lang, giong video goc khong co
loi noi lien tuc). numpy da co san qua torch (dependency cua cac adapter
khac), soundfile can khai bao trong requirements.txt.
"""

import subprocess
from pathlib import Path


def _resample_linear(data, src_rate: int, dst_rate: int):
    import numpy as np

    if src_rate == dst_rate or len(data) == 0:
        return data
    duration = len(data) / src_rate
    dst_length = max(1, int(round(duration * dst_rate)))
    src_indices = np.linspace(0, len(data) - 1, num=dst_length)
    return np.interp(src_indices, np.arange(len(data)), data).astype(data.dtype)


def build_dub_track(
    clips: list[tuple[float, Path]],
    total_duration: float,
    sample_rate: int,
    output_path: Path,
    normalize_peak: bool = False,
    prevent_overlap: bool = False,
) -> None:
    import numpy as np
    import soundfile as sf

    total_samples = max(1, int(round(total_duration * sample_rate)))
    track = np.zeros(total_samples, dtype=np.float32)

    sorted_clips = sorted(clips, key=lambda item: item[0]) if prevent_overlap else clips
    guard_samples = int(round(0.03 * sample_rate))  # 30ms ngan cach tuyet doi giua 2 cau

    for idx, (start_seconds, clip_path) in enumerate(sorted_clips):
        data, clip_rate = sf.read(str(clip_path), dtype="float32")
        if data.ndim > 1:
            data = data.mean(axis=1)
        data = _resample_linear(data, clip_rate, sample_rate)

        start_sample = int(round(start_seconds * sample_rate))
        if start_sample >= total_samples:
            continue

        max_end = total_samples
        if prevent_overlap and idx + 1 < len(sorted_clips):
            next_start_sample = int(round(sorted_clips[idx + 1][0] * sample_rate))
            allowed_end = max(start_sample + 1, next_start_sample - guard_samples)
            max_end = min(max_end, allowed_end)

        end_sample = min(start_sample + len(data), max_end)
        seg_slice = data[: end_sample - start_sample].copy()
        if prevent_overlap and end_sample < start_sample + len(data) and len(seg_slice) > 16:
            # Fade-out muot 25ms neu bi chan mep de tuyet doi khong chong chu
            fade_len = min(int(0.025 * sample_rate), len(seg_slice) // 2)
            if fade_len > 1:
                seg_slice[-fade_len:] *= np.linspace(1.0, 0.0, fade_len, dtype=np.float32)

        track[start_sample:end_sample] += seg_slice

    if normalize_peak:
        peak = float(np.max(np.abs(track)))
        if peak > 0.05:
            gain = min(2.0, 0.84 / peak)
            track *= gain
    np.clip(track, -1.0, 1.0, out=track)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_path), track, sample_rate)


# Muc giam am luong tieng goc mac dinh khi giu tieng: 0.3 = giam 70% (kieu
# thuyet minh/voice-over phim tai lieu - giu khong khi nen, de tieng dich len).
KEEP_ORIGINAL_VOLUME = 0.3


# Chuoi mastering chuan phat song cho giong doc: cat um tram 75Hz, am than
# giong 220Hz, ro chi tiet 3.2kHz, nen dong deu + chuan hoa -14 LUFS (YouTube/TikTok).
BROADCAST_VOICE_FILTER = (
    "highpass=f=75,"
    "equalizer=f=220:width_type=o:width=1.2:g=1.5,"
    "equalizer=f=3200:width_type=o:width=1.5:g=1.5,"
    "acompressor=threshold=-20dB:ratio=2.5:attack=15:release=180:makeup=2,"
    "loudnorm=I=-14:TP=-1.5:LRA=11,"
    "aresample=48000"
)


def _build_mux_command(
    video_path: Path,
    audio_path: Path,
    output_path: Path,
    original_volume: float,
    dub_volume: float = 1.0,
    ducking: bool = False,
    broadcast_mastering: bool = False,
) -> list[str]:
    """Ham thuan dung lenh ffmpeg (tach rieng de test khong can ffmpeg that).

    - original_volume=0: thay audio hoan toan bang track long tieng (che do
      "xoa tieng goc" cu - gio la 1 diem tren slider thay vi radio rieng).
    - original_volume>0: tron tieng goc (giam con muc nay) voi track long
      tieng - `amix normalize=0` de amix khong tu chia deu am luong 2 track.
      LUU Y: yeu cau video goc PHAI co audio stream (`0:a:0`).
    - dub_volume: he so am luong track long tieng (1.0 = giu nguyen).
    - ducking: tu dong nen tieng goc XUONG THEM moi khi giong long tieng dang
      noi (ffmpeg sidechaincompress, track dub lam sidechain) - tieng goc chi
      to len o khoang lang giua cac cau, kieu thuyet minh chuyen nghiep.
      Can `asplit` vi track dub dung 2 lan (lam sidechain + tron vao output).
    - broadcast_mastering: ap dung chuoi EQ + Compressor + Loudnorm (-14 LUFS)
      len giong long tieng truoc khi tron/ducking de dat am thanh chuan studio.
    """
    base = ["ffmpeg", "-y", "-i", str(video_path), "-i", str(audio_path)]
    if broadcast_mastering:
        dub_chain = (
            f"{BROADCAST_VOICE_FILTER},volume={dub_volume}"
            if dub_volume != 1.0
            else BROADCAST_VOICE_FILTER
        )
        if original_volume <= 0:
            audio_args = [
                "-filter_complex",
                f"[1:a:0]{dub_chain}[aout]",
                "-map",
                "0:v:0",
                "-map",
                "[aout]",
            ]
        elif ducking:
            filter_complex = (
                f"[1:a:0]{dub_chain},asplit=2[sc][dub];"
                f"[0:a:0]volume={original_volume}[bg];"
                f"[bg][sc]sidechaincompress=threshold=0.02:ratio=12:attack=50:release=400[duck];"
                f"[duck][dub]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95[aout]"
            )
            audio_args = ["-filter_complex", filter_complex, "-map", "0:v:0", "-map", "[aout]"]
        else:
            filter_complex = (
                f"[1:a:0]{dub_chain}[dub];"
                f"[0:a:0]volume={original_volume}[bg];"
                f"[bg][dub]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95[aout]"
            )
            audio_args = ["-filter_complex", filter_complex, "-map", "0:v:0", "-map", "[aout]"]
        return [
            *base,
            *audio_args,
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output_path),
        ]

    if original_volume <= 0:
        if dub_volume == 1.0:
            audio_args = ["-map", "0:v:0", "-map", "1:a:0"]
        else:
            audio_args = [
                "-filter_complex",
                f"[1:a:0]volume={dub_volume}[aout]",
                "-map",
                "0:v:0",
                "-map",
                "[aout]",
            ]
    elif ducking:
        filter_complex = (
            f"[1:a:0]volume={dub_volume},asplit=2[sc][dub];"
            f"[0:a:0]volume={original_volume}[bg];"
            f"[bg][sc]sidechaincompress=threshold=0.02:ratio=12:attack=50:release=400[duck];"
            f"[duck][dub]amix=inputs=2:duration=longest:normalize=0[aout]"
        )
        audio_args = ["-filter_complex", filter_complex, "-map", "0:v:0", "-map", "[aout]"]
    else:
        filter_complex = (
            f"[1:a:0]volume={dub_volume}[dub];"
            f"[0:a:0]volume={original_volume}[bg];"
            f"[bg][dub]amix=inputs=2:duration=longest:normalize=0[aout]"
        )
        audio_args = ["-filter_complex", filter_complex, "-map", "0:v:0", "-map", "[aout]"]
    return [
        *base,
        *audio_args,
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        "-shortest",
        str(output_path),
    ]


def mux_audio_into_video(
    video_path: Path,
    audio_path: Path,
    output_path: Path,
    original_volume: float = 0.0,
    dub_volume: float = 1.0,
    ducking: bool = False,
    broadcast_mastering: bool = False,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = _build_mux_command(
        video_path,
        audio_path,
        output_path,
        original_volume,
        dub_volume,
        ducking,
        broadcast_mastering=broadcast_mastering,
    )
    subprocess.run(cmd, check=True, capture_output=True, text=True)


# Preset chat luong render (chi dung khi phai re-encode video, tuc hardsub -
# khong hardsub thi video stream duoc copy nguyen ven, nhanh hon nhieu).
QUALITY_CRF = {"fast": 26, "balanced": 23, "high": 18}
QUALITY_PRESET = {"fast": "superfast", "balanced": "veryfast", "high": "faster"}


def _build_burn_command(
    video_path: Path,
    ass_filename: str,
    output_path: Path,
    crf: int,
    preset: str = "veryfast",
):
    # Chi truyen TEN file .ass (khong phai duong dan day du) - lenh nay phai
    # chay voi cwd = thu muc chua file .ass, vi filter `ass=` cua ffmpeg parse
    # dau `:` va `\` trong duong dan Windows rat loi (C:\... bi hieu nham la
    # tham so filter). Xem burn_subtitles().
    return [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vf",
        f"ass={ass_filename}",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def burn_subtitles(
    video_path: Path, ass_path: Path, output_path: Path, quality: str = "balanced"
) -> None:
    """Gan cung (hardsub) phu de .ass vao video - re-encode video stream bang
    libx264 voi CRF + preset toi uu toc do va `+faststart` de phat web nhanh.
    """
    crf = QUALITY_CRF.get(quality, QUALITY_CRF["balanced"])
    preset = QUALITY_PRESET.get(quality, QUALITY_PRESET["balanced"])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = _build_burn_command(
        video_path.resolve(), ass_path.name, output_path.resolve(), crf, preset=preset
    )
    subprocess.run(cmd, check=True, capture_output=True, text=True, cwd=str(ass_path.parent))
