"""Dung 1 track audio day du theo timeline goc tu cac doan TTS raw, roi mux
(ghep) track do vao video goc thay the audio cu - buoc cuoi cua flow long
tieng (application/dub.py).

`build_dub_track` dung numpy de dat tung clip vao dung vi tri offset trong 1
mang zero (khoang lang giua cac cau se la im lang, giong video goc khong co
loi noi lien tuc). numpy da co san qua torch (dependency cua cac adapter
khac), soundfile can khai bao trong requirements.txt.
"""

import subprocess
from dataclasses import dataclass
from pathlib import Path

from pipeline.domain.voice_profiles import HTX_CLEAR_VOICE

BGM_DUCKING_PRESETS: dict[str, str] = {
    # Nhac nen goc tach tu video von da duoc master o muc nen vua tai -> chi ha
    # rat nhe (~4-5 dB) khi co giong noi de giu tron khong khi & hieu ung goc.
    "subtle": "threshold=0.06:ratio=1.8:attack=60:release=350:knee=6",
    "light": "threshold=0.05:ratio=2.4:attack=50:release=380:knee=6",
    "medium": "threshold=0.03:ratio=4.5:attack=45:release=420:knee=4",
    "strong": "threshold=0.018:ratio=9:attack=30:release=480:knee=3",
}


@dataclass(frozen=True)
class BackgroundMusicOptions:
    """Cau hinh chen nhac nen tuy chon: cat doan, tu dong lap, fade in/out va
    smart sidechain ducking (nho lai khi co giong noi, noi len khi im lang).
    """

    path: Path
    volume: float = 0.22
    ducking: bool = True
    ducking_strength: str = "medium"  # light | medium | strong
    trim_start_sec: float = 0.0
    trim_end_sec: float | None = None
    loop: bool = True
    insert_at_sec: float = 0.0
    fade_in_sec: float = 1.5
    fade_out_sec: float = 2.5


def prepare_bgm_track(
    bgm: BackgroundMusicOptions,
    total_duration: float,
    output_wav: Path,
) -> Path:
    """Cat doan nhac nguoi dung chon, tu dong lap cho du thoi luong video (khong
    tieng tach o diem noi), them fade in/out va can dung vi tri `insert_at_sec`.
    """
    import soundfile as sf

    if not bgm.path.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp nhạc nền: {bgm.path}")

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    trim_start = max(0.0, float(bgm.trim_start_sec))
    trim_end = (
        float(bgm.trim_end_sec)
        if bgm.trim_end_sec is not None and float(bgm.trim_end_sec) > trim_start + 0.1
        else None
    )
    insert_at = max(0.0, min(float(bgm.insert_at_sec), max(0.0, total_duration - 0.2)))
    remaining = max(0.2, total_duration - insert_at)

    clip_wav = output_wav.with_name(f"{output_wav.stem}_clip.wav")
    try:
        extract_cmd = ["ffmpeg", "-y"]
        if trim_start > 0:
            extract_cmd.extend(["-ss", f"{trim_start:.3f}"])
        extract_cmd.extend(["-i", str(bgm.path)])
        if trim_end is not None:
            extract_cmd.extend(["-t", f"{trim_end - trim_start:.3f}"])
        extract_cmd.extend(["-ar", "48000", "-ac", "2", str(clip_wav)])
        subprocess.run(extract_cmd, check=True, capture_output=True, text=True)

        info = sf.info(str(clip_wav))
        clip_dur = info.frames / max(1, info.samplerate)
        if clip_dur <= 0.05:
            raise RuntimeError("Đoạn nhạc nền đã cắt quá ngắn hoặc không có âm thanh.")

        # Them 40ms fade o mep doan cat neu se lap nhieu lan de khong co tieng tach (click)
        loop_source = clip_wav
        if bgm.loop and clip_dur < remaining and clip_dur > 0.25:
            seam_wav = output_wav.with_name(f"{output_wav.stem}_seam.wav")
            seam_fade = min(0.04, clip_dur * 0.1)
            seam_af = (
                f"afade=t=in:st=0:d={seam_fade:.3f},"
                f"afade=t=out:st={max(0.0, clip_dur - seam_fade):.3f}:d={seam_fade:.3f}"
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(clip_wav),
                    "-af",
                    seam_af,
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    str(seam_wav),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            loop_source = seam_wav

        play_dur = remaining if bgm.loop else min(remaining, clip_dur)
        filters: list[str] = []
        fade_in = max(0.0, min(float(bgm.fade_in_sec), play_dur * 0.4))
        fade_out = max(0.0, min(float(bgm.fade_out_sec), play_dur * 0.4))
        if fade_in > 0.05:
            filters.append(f"afade=t=in:st=0:d={fade_in:.3f}")
        if fade_out > 0.05:
            filters.append(f"afade=t=out:st={max(0.0, play_dur - fade_out):.3f}:d={fade_out:.3f}")
        if insert_at > 0.01:
            delay_ms = int(round(insert_at * 1000))
            filters.append(f"adelay={delay_ms}|{delay_ms}")
        filters.append(f"apad=whole_dur={total_duration:.3f}")

        build_cmd = ["ffmpeg", "-y"]
        if bgm.loop and clip_dur < remaining:
            build_cmd.extend(["-stream_loop", "-1"])
        build_cmd.extend(
            [
                "-i",
                str(loop_source),
                "-t",
                f"{play_dur:.3f}",
                "-af",
                ",".join(filters),
                "-ar",
                "48000",
                "-ac",
                "2",
                str(output_wav),
            ]
        )
        subprocess.run(build_cmd, check=True, capture_output=True, text=True)
        return output_wav
    finally:
        clip_wav.unlink(missing_ok=True)
        output_wav.with_name(f"{output_wav.stem}_seam.wav").unlink(missing_ok=True)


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
# Tran limiter cuoi truoc khi ma hoa AAC: 0.88 (~-1.1 dBFS) chua du khoang cho AAC vot dinh.
# `level=disabled` BAT BUOC: mac dinh alimiter tu khuech dai dau ra ve 0 dBFS (auto level, nhan
# 1/limit), nen chi ha `limit` thi peak sau AAC van cham 0.0 dB (do that bang ffmpeg 8.1).
FINAL_LIMITER = "alimiter=limit=0.80:attack=5:release=50:level=disabled"

_BROADCAST_DYNAMICS = (
    "equalizer=f=3200:width_type=o:width=1.5:g=1.5,"
    "acompressor=threshold=-20dB:ratio=2.5:attack=15:release=180:makeup=2,"
    "loudnorm=I=-14:TP=-1.5:LRA=11,"
    "aresample=48000"
)


BROADCAST_VOICE_FILTER = (
    "highpass=f=75,equalizer=f=220:width_type=o:width=1.2:g=1.5," + _BROADCAST_DYNAMICS
)

# The HTX voice already has a strong fundamental. Cut low mids before compression
# so that vowels do not mask consonants. Never apply this EQ to the music bus.
HTX_VOICE_FILTER = (
    "highpass=f=115,"
    "equalizer=f=250:t=q:w=0.85:g=-6,"
    "equalizer=f=520:t=q:w=1.1:g=-2.5,"
    "equalizer=f=1850:t=q:w=1.0:g=1.5," + _BROADCAST_DYNAMICS
)


def preset_voice_filter(voice: str | None) -> str | None:
    return HTX_VOICE_FILTER if voice in ("vi-preset:tiktok_review", HTX_CLEAR_VOICE) else None


def _build_mux_command(
    video_path: Path,
    audio_path: Path,
    output_path: Path,
    original_volume: float,
    dub_volume: float = 1.0,
    ducking: bool = False,
    broadcast_mastering: bool = False,
    bgm_path: Path | None = None,
    bgm_volume: float = 0.22,
    bgm_ducking: bool = True,
    bgm_ducking_strength: str = "medium",
    mastering_voice: str | None = None,
) -> list[str]:
    """Ham thuan dung lenh ffmpeg (tach rieng de test khong can ffmpeg that).

    - original_volume=0: thay audio hoan toan bang track long tieng.
    - original_volume>0: tron tieng goc (giam con muc nay) voi track long tieng.
    - dub_volume: he so am luong track long tieng (1.0 = giu nguyen).
    - ducking: nen tieng goc khi giong long tieng dang noi (sidechaincompress).
    - broadcast_mastering: ap dung chuoi EQ + Compressor + Loudnorm (-14 LUFS).
    - bgm_path: neu co, tron them track nhac nen da cat/lap (input 2) kem
      smart auto-ducking theo giong long tieng (nho lai khi noi, noi len khi im lang).
    """
    voice_filter = preset_voice_filter(mastering_voice) or BROADCAST_VOICE_FILTER
    if bgm_path is not None:
        base = [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-i",
            str(audio_path),
            "-i",
            str(bgm_path),
        ]
        dub_parts: list[str] = []
        if broadcast_mastering:
            dub_parts.append(voice_filter)
        if dub_volume != 1.0:
            dub_parts.append(f"volume={dub_volume}")
        dub_parts.append("aformat=sample_rates=48000:channel_layouts=stereo")
        dub_chain = ",".join(dub_parts)

        need_orig = original_volume > 0
        need_orig_sc = need_orig and ducking
        need_bgm_sc = bgm_ducking
        split_labels = ["[dub]"]
        if need_orig_sc:
            split_labels.append("[sc_orig]")
        if need_bgm_sc:
            split_labels.append("[sc_bgm]")

        filter_steps: list[str] = []
        if len(split_labels) > 1:
            filter_steps.append(
                f"[1:a:0]{dub_chain},asplit={len(split_labels)}{''.join(split_labels)}"
            )
        else:
            filter_steps.append(f"[1:a:0]{dub_chain}[dub]")

        bgm_vol = max(0.0, min(1.25, float(bgm_volume)))
        if need_bgm_sc:
            duck_params = BGM_DUCKING_PRESETS.get(
                bgm_ducking_strength, BGM_DUCKING_PRESETS["medium"]
            )
            filter_steps.append(
                f"[2:a:0]aformat=sample_rates=48000:channel_layouts=stereo,volume={bgm_vol}[bgm_raw]"
            )
            filter_steps.append(f"[bgm_raw][sc_bgm]sidechaincompress={duck_params}[bgm_out]")
        else:
            filter_steps.append(
                f"[2:a:0]aformat=sample_rates=48000:channel_layouts=stereo,volume={bgm_vol}[bgm_out]"
            )

        mix_inputs = ["[dub]", "[bgm_out]"]
        if need_orig:
            if need_orig_sc:
                filter_steps.append(
                    f"[0:a:0]aformat=sample_rates=48000:channel_layouts=stereo,"
                    f"volume={original_volume}[bg_raw]"
                )
                filter_steps.append(
                    "[bg_raw][sc_orig]sidechaincompress=threshold=0.05:ratio=3:"
                    "attack=50:release=380:knee=5[bg_out]"
                )
            else:
                filter_steps.append(
                    f"[0:a:0]aformat=sample_rates=48000:channel_layouts=stereo,"
                    f"volume={original_volume}[bg_out]"
                )
            mix_inputs.append("[bg_out]")

        filter_steps.append(
            f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:"
            f"normalize=0,{FINAL_LIMITER}[aout]"
        )
        return [
            *base,
            "-filter_complex",
            ";".join(filter_steps),
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output_path),
        ]

    base = ["ffmpeg", "-y", "-i", str(video_path), "-i", str(audio_path)]
    if broadcast_mastering:
        dub_chain = f"{voice_filter},volume={dub_volume}" if dub_volume != 1.0 else voice_filter
        if original_volume <= 0:
            audio_args = [
                "-filter_complex",
                f"[1:a:0]{dub_chain},{FINAL_LIMITER}[aout]",
                "-map",
                "0:v:0",
                "-map",
                "[aout]",
            ]
        elif ducking:
            filter_complex = (
                f"[1:a:0]{dub_chain},asplit=2[sc][dub];"
                f"[0:a:0]volume={original_volume}[bg];"
                f"[bg][sc]sidechaincompress=threshold=0.05:ratio=3:attack=50:release=380:knee=5[duck];"
                f"[duck][dub]amix=inputs=2:duration=longest:normalize=0,{FINAL_LIMITER}[aout]"
            )
            audio_args = ["-filter_complex", filter_complex, "-map", "0:v:0", "-map", "[aout]"]
        else:
            filter_complex = (
                f"[1:a:0]{dub_chain}[dub];"
                f"[0:a:0]volume={original_volume}[bg];"
                f"[bg][dub]amix=inputs=2:duration=longest:normalize=0,{FINAL_LIMITER}[aout]"
            )
            audio_args = ["-filter_complex", filter_complex, "-map", "0:v:0", "-map", "[aout]"]
        return [
            *base,
            *audio_args,
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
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
            f"[bg][sc]sidechaincompress=threshold=0.05:ratio=3:attack=50:release=380:knee=5[duck];"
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
    bgm_path: Path | None = None,
    bgm_volume: float = 0.22,
    bgm_ducking: bool = True,
    bgm_ducking_strength: str = "medium",
    mastering_voice: str | None = None,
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
        bgm_path=bgm_path,
        bgm_volume=bgm_volume,
        bgm_ducking=bgm_ducking,
        bgm_ducking_strength=bgm_ducking_strength,
        mastering_voice=mastering_voice,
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
    vertical_9x16: bool = False,
):
    # Chi truyen TEN file .ass (khong phai duong dan day du) - lenh nay phai
    # chay voi cwd = thu muc chua file .ass, vi filter `ass=` cua ffmpeg parse
    # dau `:` va `\` trong duong dan Windows rat loi (C:\... bi hieu nham la
    # tham so filter). Xem burn_subtitles().
    if vertical_9x16:
        filter_complex = (
            "[0:v]scale=180:320:force_original_aspect_ratio=increase,"
            "crop=180:320,boxblur=4:2,scale=1080:1920:flags=bilinear[bg];"
            "[0:v]scale=1080:-2:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,ass={ass_filename}[vout]"
        )
        return [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "0:a:0?",
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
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
    video_path: Path,
    ass_path: Path,
    output_path: Path,
    quality: str = "balanced",
    vertical_9x16: bool = False,
) -> None:
    """Gan cung (hardsub) phu de .ass vao video - re-encode video stream bang
    libx264 voi CRF + preset toi uu toc do va `+faststart` de phat web nhanh.
    Khi `vertical_9x16=True`, gop chuyen khung doc 1080x1920 + gan phu de trong 1 luot encode.
    """
    crf = QUALITY_CRF.get(quality, QUALITY_CRF["balanced"])
    preset = QUALITY_PRESET.get(quality, QUALITY_PRESET["balanced"])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = _build_burn_command(
        video_path.resolve(),
        ass_path.name,
        output_path.resolve(),
        crf,
        preset=preset,
        vertical_9x16=vertical_9x16,
    )
    subprocess.run(cmd, check=True, capture_output=True, text=True, cwd=str(ass_path.parent))
