"""Cloud-based Speech-To-Text adapter using Google Gemini multimodal audio API.

Cho phep nhan dien giong noi (kem timestamp chinh xac + dau cau chuan) chi bang
`GEMINI_API_KEY`, KHONG can GROQ_API_KEY va KHONG can GPU/ctranslate2 local.

Toi uu do chinh xac timestamp cho video dai (1p - 20p):
- Cat audio thanh cac doan ngan ~30 giay tai dung diem nang luong thap nhat
  (khoang lang thuc cua song am bang numpy RMS) -> khong cat giua tu va neo
  lai offset thuc moi 30s (chong troi timestamp tich luy).
- Chay song song toi da 3 chunk (ThreadPoolExecutor) de giam thoi gian STT.
- Can chinh lai do dai cac segment noi tiep (gap=0) theo ty le do dai ky tu
  de tranh tinh trang LLM lam tron 0.5s gay lech/khung khi long tieng.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path

from pipeline.domain.subtitle_types import TranscriptSegment
from pipeline.infrastructure.audio_timing import probe_duration_seconds
from pipeline.infrastructure.gemini_translator import (
    DEFAULT_GEMINI_MODEL,
    GEMINI_API_URL,
    LANGUAGE_NAMES,
    RETRY_BACKOFF_SECONDS,
    iter_gemini_key_model_pairs,
    resolve_gemini_api_keys,
)

CHUNK_DURATION_SECONDS = 60.0  # Neo lai moc thoi gian moi ~60s + snap song am 20ms -> chong 429 RPM
CHUNK_SEARCH_WINDOW_SECONDS = 6.0
MAX_PARALLEL_CHUNKS = 2
TRANSCRIBE_MAX_ATTEMPTS = 5
TRANSCRIBE_TIMEOUT_SECONDS = 60
MIN_SUBCHUNK_SPLIT_SECONDS = 24.0


def _estimate_active_speech_seconds(audio_path: Path, start_sec: float, end_sec: float) -> float:
    """Uoc tinh tong thoi luong (giay) co tieng noi thuc su trong [start_sec, end_sec]
    de phat hien khi Gemini tra ve mang rong `[]` hoac bi cat nua chung tren doan co loi thoai.
    """
    try:
        import numpy as np
        import soundfile as sf

        info = sf.info(str(audio_path))
        sr = info.samplerate
        start_f = max(0, int(start_sec * sr))
        frames = max(1, int((end_sec - start_sec) * sr))
        data, _ = sf.read(str(audio_path), start=start_f, frames=frames, dtype="float32")
        if data.size == 0:
            return 0.0
        mono = data.mean(axis=1) if data.ndim > 1 else data
        win = max(1, int(sr * 0.05))
        n_win = len(mono) // win
        if n_win <= 0:
            return 0.0
        rms = np.sqrt(np.mean(mono[: n_win * win].reshape(n_win, win) ** 2, axis=1))
        peak = float(np.percentile(rms, 95))
        if peak < 0.005:
            return 0.0
        thresh = max(0.006, peak * 0.12)
        return float(np.sum(rms >= thresh) * 0.05)
    except Exception:
        return 0.0


def _find_acoustic_chunk_bounds(
    audio_path: Path,
    total_duration: float,
    target_chunk_sec: float = CHUNK_DURATION_SECONDS,
    search_window_sec: float = CHUNK_SEARCH_WINDOW_SECONDS,
) -> list[tuple[float, float]]:
    """Chia audio thanh cac khoang ~30s, chon diem cat tai vi tri im ang nhat
    trong cua so +/-4s quanh moc 30s bang nang luong RMS cua song am.
    """
    if total_duration <= target_chunk_sec + search_window_sec:
        return [(0.0, total_duration)]

    try:
        import numpy as np
        import soundfile as sf

        data, sr = sf.read(str(audio_path), dtype="float32")
        mono = data.mean(axis=1) if data.ndim > 1 else data
        frame_len = max(1, int(sr * 0.05))  # khung 50ms
        n_frames = len(mono) // frame_len
        if n_frames <= 0:
            raise ValueError("empty audio")
        reshaped = mono[: n_frames * frame_len].reshape(n_frames, frame_len)
        rms = np.sqrt(np.mean(reshaped * reshaped, axis=1))
    except Exception:
        bounds: list[tuple[float, float]] = []
        cur = 0.0
        while cur < total_duration:
            nxt = min(total_duration, cur + target_chunk_sec)
            if nxt - cur >= 0.2:
                bounds.append((cur, nxt))
            cur = nxt
        return bounds

    bounds = []
    cur = 0.0
    while cur + target_chunk_sec + search_window_sec < total_duration:
        ideal = cur + target_chunk_sec
        lo_frame = max(0, int((ideal - search_window_sec) / 0.05))
        hi_frame = min(len(rms) - 1, int((ideal + search_window_sec) / 0.05))
        if hi_frame > lo_frame:
            min_idx = lo_frame + int(rms[lo_frame : hi_frame + 1].argmin())
            cut = min_idx * 0.05
        else:
            cut = ideal
        bounds.append((cur, cut))
        cur = cut

    if total_duration - cur >= 0.2:
        bounds.append((cur, total_duration))
    return bounds


def _rebalance_contiguous_segments(
    segments: list[TranscriptSegment],
) -> list[TranscriptSegment]:
    """Khi LLM tra ve chuoi segment sat nhau (gap=0) voi moc lam tron 0.5s,
    phan bo lai thoi luong ty le theo so ky tu thuc cua tung cau trong nhom
    de cau ngan khong bi cap khung 7-8s gay khung/tre tieng.
    """
    if len(segments) <= 1:
        return segments

    def _weight(text: str) -> float:
        # Loai bo dau cau de dem so am tiet/ky tu doc thuc te
        core = "".join(ch for ch in text if ch.isalnum())
        return float(max(3, len(core)))

    result: list[TranscriptSegment] = []
    group: list[TranscriptSegment] = [segments[0]]

    def flush_group() -> None:
        if len(group) == 1:
            result.append(group[0])
            return
        g_start = group[0].start
        g_end = group[-1].end
        g_span = max(0.2, g_end - g_start)
        weights = [_weight(s.text) for s in group]
        total_w = sum(weights)
        # Pha tron 65% theo ty le ky tu + 35% moc LLM de giu on dinh ma khong lech
        cursor = g_start
        for idx, seg in enumerate(group):
            llm_dur = max(0.2, seg.end - seg.start)
            prop_dur = g_span * (weights[idx] / total_w)
            blended_dur = 0.65 * prop_dur + 0.35 * llm_dur
            seg_end = g_end if idx == len(group) - 1 else min(g_end, cursor + blended_dur)
            result.append(
                TranscriptSegment(
                    start=round(cursor, 3),
                    end=round(max(cursor + 0.15, seg_end), 3),
                    text=seg.text,
                )
            )
            cursor = seg_end

    for seg in segments[1:]:
        gap = seg.start - group[-1].end
        if abs(gap) <= 0.05:
            group.append(seg)
        else:
            flush_group()
            group = [seg]
    flush_group()
    return result


def _snap_segments_to_acoustic_pauses(
    segments: list[TranscriptSegment],
    audio_path: Path,
    min_pause_sec: float = 0.18,
    max_snap_delta_sec: float = 1.2,
) -> list[TranscriptSegment]:
    """Neo moc bat dau/ket thuc cua cac cau vao dung cac khoang lang thuc te
    tren song am goc (do bang RMS tung khung 20ms) de giong long tieng bat
    dung thoi diem nguoi noi goc mo mieng sau moi nhip nghi, triet tieu do tre.
    """
    if not segments:
        return segments

    try:
        import numpy as np
        import soundfile as sf

        data, sr = sf.read(str(audio_path), dtype="float32")
        mono = data.mean(axis=1) if data.ndim > 1 else data
        frame_sec = 0.02
        frame_len = max(1, int(sr * frame_sec))
        n_frames = len(mono) // frame_len
        if n_frames < 10:
            return segments
        reshaped = mono[: n_frames * frame_len].reshape(n_frames, frame_len)
        rms = np.sqrt(np.mean(reshaped * reshaped, axis=1))
    except Exception:
        return segments

    peak_speech = float(np.percentile(rms, 95))
    if peak_speech < 1e-4:
        return segments
    silence_thresh = max(0.004, peak_speech * 0.07)
    is_silent = rms < silence_thresh

    # Tim cac khoang lang thuc >= min_pause_sec
    min_pause_frames = max(2, int(round(min_pause_sec / frame_sec)))
    pauses: list[tuple[float, float]] = []
    idx = 0
    while idx < n_frames:
        if is_silent[idx]:
            start_f = idx
            while idx < n_frames and is_silent[idx]:
                idx += 1
            if idx - start_f >= min_pause_frames:
                pauses.append((start_f * frame_sec, idx * frame_sec))
        else:
            idx += 1

    snapped = [TranscriptSegment(start=s.start, end=s.end, text=s.text) for s in segments]

    # Neo moc mo dau cau 0 vao luc nguoi noi thuc su bat dau phat am
    active_frames = np.flatnonzero(~is_silent)
    if active_frames.size > 0:
        first_speech = float(active_frames[0]) * frame_sec
        last_speech = float(active_frames[-1] + 1) * frame_sec
        if (
            abs(snapped[0].start - first_speech) <= max_snap_delta_sec
            and first_speech < snapped[0].end - 0.3
        ):
            snapped[0] = TranscriptSegment(
                start=round(first_speech, 3), end=snapped[0].end, text=snapped[0].text
            )
        if (
            abs(snapped[-1].end - last_speech) <= max_snap_delta_sec
            and last_speech > snapped[-1].start + 0.3
        ):
            snapped[-1] = TranscriptSegment(
                start=snapped[-1].start, end=round(last_speech, 3), text=snapped[-1].text
            )

    if not pauses:
        return _rebalance_contiguous_segments(snapped)

    used_pause_idx = -1
    for i in range(len(snapped) - 1):
        mid = 0.5 * (snapped[i].end + snapped[i + 1].start)
        lo_bound = snapped[i].start + 0.35
        hi_bound = snapped[i + 1].end - 0.35
        if lo_bound >= hi_bound:
            continue

        best_idx = -1
        best_dist = max_snap_delta_sec
        for p_idx in range(used_pause_idx + 1, len(pauses)):
            ps, pe = pauses[p_idx]
            p_center = 0.5 * (ps + pe)
            if p_center < lo_bound:
                continue
            if p_center > hi_bound:
                break
            dist = abs(p_center - mid)
            if dist < best_dist:
                best_dist = dist
                best_idx = p_idx

        if best_idx != -1:
            ps, pe = pauses[best_idx]
            used_pause_idx = best_idx
            snapped[i] = TranscriptSegment(
                start=snapped[i].start,
                end=round(max(snapped[i].start + 0.2, ps), 3),
                text=snapped[i].text,
            )
            snapped[i + 1] = TranscriptSegment(
                start=round(min(snapped[i + 1].end - 0.2, pe), 3),
                end=snapped[i + 1].end,
                text=snapped[i + 1].text,
            )

    return _rebalance_contiguous_segments(snapped)


def _build_transcribe_prompt(language: str | None, chunk_duration: float) -> str:
    lang_hint = ""
    if language:
        lang_name = LANGUAGE_NAMES.get(language, language)
        lang_hint = f"The audio language is {lang_name} ({language}). "
    if language == "zh":
        lang_hint += "Output Simplified Chinese with proper punctuation (。！？，). "
    elif not language:
        lang_hint += (
            "Auto-detect the spoken language; if Chinese, output Simplified Chinese with "
            "proper punctuation (。！？，). "
        )
    lang_hint += (
        "Preserve English technical terms, acronyms, and product/brand names verbatim in "
        "their original English spelling (e.g., AI, AI Agent, LLM, MCP, Function Calling, "
        "GPU, CPU, API, ASIC, NVIDIA, Claude, Claude Code, Codex, OpenAI, Cursor, Google, "
        "Microsoft, Maia 300, HBM4, 3nm) — never transliterate them into phonetic characters. "
    )
    return (
        "You are a frame-accurate audio transcription engine for video dubbing.\n"
        f"{lang_hint}\n"
        f"This audio clip is {chunk_duration:.2f} seconds long.\n"
        "Transcribe ALL spoken speech from 0.0s to the end of the clip (even if there is "
        "background music or intro effects) into short chronological subtitle segments "
        "(1 short sentence or natural spoken clause per segment, typically 1.5-5.0 seconds each).\n"
        "Use precise decimal timestamps (0.1s precision, e.g. 1.3, 4.7) matching the EXACT "
        "moment speech starts and ends; leave real gaps when the speaker pauses.\n"
        "Return ONLY a JSON object with this exact schema:\n"
        '{"language": "<ISO 639-1 code like zh, en, vi>", '
        '"segments": [{"start": 0.2, "end": 3.4, "text": "..."}]}\n'
        "Rules: start and end must be numbers in seconds within "
        f"[0, {chunk_duration:.2f}], strictly non-decreasing, no overlapping segments, "
        "do not translate, do not skip the opening seconds, "
        "do not hallucinate speech during silence."
    )


def _extract_mp3_chunk(
    audio_path: Path, out_mp3: Path, start_sec: float, duration_sec: float
) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{start_sec:.3f}",
        "-t",
        f"{duration_sec:.3f}",
        "-i",
        str(audio_path),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "48k",
        str(out_mp3),
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


def _parse_transcribe_response(
    raw: str, offset_sec: float, chunk_duration: float, fallback_language: str
) -> tuple[list[TranscriptSegment], str]:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned
        if cleaned.endswith("```"):
            cleaned = cleaned.rsplit("```", 1)[0]
        cleaned = cleaned.strip()

    parsed = json.loads(cleaned)
    if isinstance(parsed, list):
        raw_segments = parsed
        detected = fallback_language
    elif isinstance(parsed, dict):
        raw_segments = parsed.get("segments") or []
        detected = str(parsed.get("language") or fallback_language).strip().lower()
    else:
        raise ValueError("Phản hồi Gemini transcribe không đúng định dạng JSON.")

    result: list[TranscriptSegment] = []
    for item in raw_segments:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        start = max(0.0, min(float(item.get("start", 0.0)), chunk_duration))
        end = max(start + 0.15, min(float(item.get("end", start + 1.0)), chunk_duration))
        result.append(
            TranscriptSegment(
                start=round(offset_sec + start, 3),
                end=round(offset_sec + end, 3),
                text=text,
            )
        )
    return _rebalance_contiguous_segments(result), detected


class GeminiTranscriber:
    def __init__(
        self,
        language: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ):
        self._api_keys = resolve_gemini_api_keys(api_key)
        if not self._api_keys:
            raise ValueError("Chưa cấu hình GEMINI_API_KEY (xem .env.example)")
        self._api_key = self._api_keys[0]
        self._model = model or os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        self._language = language
        self._pair_lock = threading.Lock()
        self._exhausted_pairs: set[tuple[str, str]] = set()

    def __enter__(self) -> GeminiTranscriber:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def _pick_key_model(self, skip: set[tuple[str, str]]) -> tuple[str, str] | None:
        pairs = iter_gemini_key_model_pairs(self._api_keys, self._model)
        with self._pair_lock:
            for pair in pairs:
                if pair not in self._exhausted_pairs and pair not in skip:
                    return pair
            for pair in pairs:
                if pair not in skip:
                    return pair
        return None

    def _mark_exhausted(self, pair: tuple[str, str]) -> None:
        with self._pair_lock:
            self._exhausted_pairs.add(pair)

    def _transcribe_range(
        self,
        audio_path: Path,
        start_sec: float,
        end_sec: float,
        tag: str,
        allow_split: bool = True,
    ) -> tuple[list[TranscriptSegment], str]:
        chunk_dur = end_sec - start_sec
        active_speech = _estimate_active_speech_seconds(audio_path, start_sec, end_sec)
        temp_mp3 = audio_path.parent / f"_gemini_asr_{audio_path.stem}_{tag}.mp3"
        try:
            _extract_mp3_chunk(audio_path, temp_mp3, start_sec, chunk_dur)
            mp3_bytes = temp_mp3.read_bytes()
            segs, lang = self._transcribe_chunk(
                mp3_bytes,
                offset_sec=start_sec,
                chunk_duration=chunk_dur,
                active_speech_sec=active_speech,
            )
        finally:
            with suppress(OSError):
                temp_mp3.unlink()

        # Neu van bi thieu/rong tren doan dai co nhieu giong noi -> chia doi doan va thu lai
        transcribed_dur = sum(max(0.0, s.end - s.start) for s in segs)
        under_covered = active_speech >= 4.0 and (
            not segs or transcribed_dur < active_speech * 0.30
        )
        if under_covered and allow_split and chunk_dur >= MIN_SUBCHUNK_SPLIT_SECONDS:
            mid = round(0.5 * (start_sec + end_sec), 3)
            print(
                f"[stt] Đoạn {start_sec:.1f}s-{end_sec:.1f}s chỉ nhận diện được "
                f"{len(segs)} câu ({transcribed_dur:.1f}s/{active_speech:.1f}s giọng nói) "
                f"-> tự chia đôi để nhận diện lại chính xác..."
            )
            left_segs, left_lang = self._transcribe_range(
                audio_path, start_sec, mid, f"{tag}a", allow_split=False
            )
            right_segs, right_lang = self._transcribe_range(
                audio_path, mid, end_sec, f"{tag}b", allow_split=False
            )
            combined = [*left_segs, *right_segs]
            if len(combined) > len(segs):
                return combined, left_lang or right_lang or lang
        return segs, lang

    def transcribe(self, audio_path: Path) -> tuple[list[TranscriptSegment], str]:
        total_duration = probe_duration_seconds(audio_path)
        bounds = _find_acoustic_chunk_bounds(audio_path, total_duration)

        def _process_one(idx: int, start_sec: float, end_sec: float):
            return self._transcribe_range(audio_path, start_sec, end_sec, f"{idx:03d}")

        all_segments: list[TranscriptSegment] = []
        detected_language = self._language or "zh"

        workers = min(MAX_PARALLEL_CHUNKS, max(1, len(bounds)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_process_one, i, s, e) for i, (s, e) in enumerate(bounds)]
            for idx, fut in enumerate(futures):
                segs, lang = fut.result()
                all_segments.extend(segs)
                if idx == 0 and lang:
                    detected_language = lang

        snapped = _snap_segments_to_acoustic_pauses(all_segments, audio_path)
        return snapped, detected_language

    def _transcribe_chunk(
        self,
        mp3_bytes: bytes,
        offset_sec: float,
        chunk_duration: float,
        active_speech_sec: float = 0.0,
    ) -> tuple[list[TranscriptSegment], str]:
        prompt = _build_transcribe_prompt(self._language, chunk_duration)
        last_error: Exception | None = None
        best_result: tuple[list[TranscriptSegment], str] | None = None
        best_coverage = -1.0
        tried_pairs: set[tuple[str, str]] = set()
        current_pair = self._pick_key_model(tried_pairs) or (self._api_key, self._model)

        for attempt in range(1, TRANSCRIBE_MAX_ATTEMPTS + 1):
            cur_key, cur_model = current_pair
            try:
                raw = self._call_api(prompt, mp3_bytes, api_key=cur_key, model=cur_model)
                segs, lang = _parse_transcribe_response(
                    raw,
                    offset_sec=offset_sec,
                    chunk_duration=chunk_duration,
                    fallback_language=self._language or "zh",
                )
                transcribed_dur = sum(max(0.0, s.end - s.start) for s in segs)
                if transcribed_dur > best_coverage:
                    best_coverage = transcribed_dur
                    best_result = (segs, lang)

                # Kiem tra do phu giong noi: khong chap nhan ket qua rong tren doan co tieng noi
                min_expected = active_speech_sec * 0.35 if active_speech_sec >= 2.5 else 0.0
                if active_speech_sec >= 2.5 and (not segs or transcribed_dur < min_expected):
                    print(
                        f"[stt] {cur_model} trả về quá ít lời thoại ({len(segs)} câu, "
                        f"{transcribed_dur:.1f}s/{active_speech_sec:.1f}s) ở đoạn "
                        f"{offset_sec:.0f}s -> đổi model thử lại..."
                    )
                    all_pairs = iter_gemini_key_model_pairs(self._api_keys, self._model)
                    tried_pairs.update(p for p in all_pairs if p[1] == cur_model)
                    nxt = self._pick_key_model(tried_pairs)
                    if nxt is not None:
                        current_pair = nxt
                        continue
                    # Het cap model khac nhau -> thu lai voi model hien tai them 1 lan
                    if attempt < TRANSCRIBE_MAX_ATTEMPTS:
                        time.sleep(1.5)
                        continue
                    return best_result
                return segs, lang
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code in {401, 403, 404, 429}:
                    tried_pairs.add(current_pair)
                    if exc.code in {401, 403, 404}:
                        self._mark_exhausted(current_pair)
                    nxt = self._pick_key_model(tried_pairs)
                    if nxt is not None:
                        key_tag = "backup" if nxt[0] != self._api_keys[0] else "primary"
                        print(f"[stt] HTTP {exc.code} -> chuyen ({key_tag}, {nxt[1]})")
                        current_pair = nxt
                        continue
                if attempt < TRANSCRIBE_MAX_ATTEMPTS:
                    wait = 15.0 * attempt if exc.code == 429 else RETRY_BACKOFF_SECONDS * attempt
                    time.sleep(wait)
            except Exception as exc:
                last_error = exc
                if attempt < TRANSCRIBE_MAX_ATTEMPTS:
                    time.sleep(RETRY_BACKOFF_SECONDS * attempt)

        if best_result is not None and best_result[0]:
            return best_result
        raise RuntimeError(f"Gemini nhận diện giọng nói thất bại: {last_error}")

    def _call_api(
        self,
        prompt: str,
        mp3_bytes: bytes,
        *,
        api_key: str | None = None,
        model: str | None = None,
    ) -> str:
        use_key = api_key or self._api_key
        use_model = model or self._model
        encoded_audio = base64.b64encode(mp3_bytes).decode("ascii")
        gen_config: dict[str, object] = {
            "response_mime_type": "application/json",
            "temperature": 0.0,
        }
        if "gemini-3" in use_model.lower():
            gen_config["thinkingConfig"] = {"thinkingLevel": "minimal"}
        body = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inlineData": {"mimeType": "audio/mpeg", "data": encoded_audio}},
                    ]
                }
            ],
            "generationConfig": gen_config,
        }
        request = urllib.request.Request(
            GEMINI_API_URL.format(model=use_model),
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": use_key},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=TRANSCRIBE_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return payload["candidates"][0]["content"]["parts"][0]["text"]
