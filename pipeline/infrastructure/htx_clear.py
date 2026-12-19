"""Match the approved HTX Clear timbre on a finished, isolated speech track."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

from pipeline.domain.voice_profiles import clear_target_hz

CLEAR_PROFILE = "htx-clear-v1"
FORMANT_RATIO = 1.075
SR = 24000
# Praat has process-global command state. Serialize calls from concurrent previews.
_PRAAT_LOCK = threading.Lock()


def _median_pitch(path: Path, check: Callable[[], None]) -> float | None:
    import parselmouth as pm
    from scipy.signal import resample_poly

    voiced = []
    for samples in sf.blocks(path, blocksize=SR * 45):
        check()
        if len(samples) < SR // 20:
            continue
        with _PRAAT_LOCK:
            sound = pm.Sound(resample_poly(samples, 1, 2), sampling_frequency=SR // 2)
            pitch = sound.to_pitch_ac(time_step=0.01, pitch_floor=85, pitch_ceiling=480)
            hz = pitch.selected_array["frequency"]
            voiced.append(hz[hz > 0])
    if not voiced or not any(v.size for v in voiced):
        return None
    return float(np.median(np.concatenate(voiced)))


def _shift(samples: np.ndarray, ratio: float) -> np.ndarray:
    import parselmouth as pm
    from parselmouth.praat import call

    if len(samples) < SR // 20 or not np.any(samples):
        return samples
    with _PRAAT_LOCK:
        sound = pm.Sound(samples, sampling_frequency=SR)
        pitch = sound.to_pitch(time_step=0.01, pitch_floor=85, pitch_ceiling=430)
        hz = pitch.selected_array["frequency"]
        voiced = hz[hz > 0]
        if not voiced.size:
            return samples
        # One ratio throughout the programme preserves relative pitch between sentences.
        target = float(np.median(voiced)) * ratio
        result = call([sound, pitch], "Change gender", FORMANT_RATIO, target, 1.0, 1.0)
        return result.values[0].copy()


def _render(source: Path, dest: Path, ratio: float, check: Callable[[], None]) -> float:
    energy_in = energy_out = peak = 0.0
    with sf.SoundFile(source) as src, sf.SoundFile(dest, "w", SR, 1, subtype="FLOAT") as dst:
        start = 0
        while start < len(src):
            check()
            end = start + SR * 45
            if end > len(src) - SR * 5:
                end = len(src)
            else:
                # Split at a quiet 20 ms frame and give Praat context on both sides.
                src.seek(end)
                frames = src.read(SR * 4).reshape(-1, 480)
                end += int(np.mean(frames**2, axis=1).argmin()) * 480 + 240
            left = max(0, start - SR // 2)
            src.seek(left)
            samples = src.read(end + SR // 2 - left)
            section = slice(start - left, end - left)
            shifted = _shift(samples, ratio)[section]
            if len(shifted) != end - start or not np.isfinite(shifted).all():
                raise RuntimeError("Đoạn âm thanh HTX Clear không hợp lệ.")
            energy_in += float(np.sum(samples[section] ** 2))
            energy_out += float(np.sum(shifted**2))
            peak = max(peak, float(np.max(np.abs(shifted))))
            dst.write(shifted)
            start = end
    return min(0.98 / peak, (energy_in / energy_out) ** 0.5) if peak else 1.0


def apply_clear_voice(
    path: Path, pitch_hz: int = 0, cancel_check: Callable[[], bool] | None = None
) -> float | None:
    """Tune a 24 kHz mono WAV in place, leaving timing, silence and music intact."""

    def check():
        if cancel_check is not None and cancel_check():
            raise RuntimeError("Tác vụ đã bị hủy trong quá trình lồng tiếng.")

    info = sf.info(path)
    if info.samplerate != SR or info.channels != 1:
        raise ValueError("HTX Clear cần giọng mono 24 kHz.")
    original = _median_pitch(path, check)
    if not original:
        return None
    target = clear_target_hz(pitch_hz)
    ratio = target / original
    with TemporaryDirectory(dir=path.parent) as folder:
        temp = Path(folder) / "shifted.wav"
        final = Path(folder) / "final.wav"
        for attempt in range(2):
            gain = _render(path, temp, ratio, check)
            measured = _median_pitch(temp, check)
            if not measured:
                raise RuntimeError("Không đo được cao độ sau khi xử lý HTX Clear.")
            if abs(measured - target) <= 0.75 or attempt == 1:
                break
            # Always reprocess the original, never apply the transformation twice.
            ratio *= target / measured
        with sf.SoundFile(final, "w", SR, 1, subtype="PCM_24") as output:
            for samples in sf.blocks(temp, blocksize=SR * 10):
                check()
                output.write(samples * gain)
        final.replace(path)
    return measured
