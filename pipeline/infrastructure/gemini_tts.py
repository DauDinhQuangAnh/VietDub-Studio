"""Adapter text-to-speech dung Google Gemini TTS (`gemini-3.1-flash-tts-preview`).

Tra ve PCM 16-bit mono 24kHz (`audio/l16; rate=24000; channels=1`), khop truc
tiep voi `OUTPUT_SAMPLE_RATE = 24000` cua pipeline nen ghi thang ra WAV bang
stdlib `wave`. Dung lam fallback tu dong khi `edge-tts` bi Microsoft chan hoac khi
nguoi dung chon giong `gemini:*`.

**Giu 1 chat giong cho ca video** (loi "moi doan 1 giong" do that tren clip CrunchLabs):
- Moi request kem chi dan phong cach (STYLE_PROMPT) + `temperature`/`seed` co dinh; thu that
  2026-12-16: ca 2 model TTS nhan 2 truong nay va chi doc phan TRANSCRIPT (chep loi lai khong
  lot chu nao cua chi dan).
- Khoa 1 model sau cau dau tien thanh cong; 429 chi xoay khoa / cho ngan, khong doi model.
- `synthesize_batch` doc lien 5 cau trong 1 lan goi roi tach theo khoang lang (silencedetect).
"""

from __future__ import annotations

import base64
import itertools
import json
import os
import re
import statistics
import subprocess
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

from pipeline.infrastructure.audio_timing import adjust_neutral_voice
from pipeline.infrastructure.gemini_translator import (
    GEMINI_API_URL,
    LANGUAGE_NAMES,
    QUOTA_COOLDOWN_SECONDS,
    iter_gemini_key_model_pairs,
    mark_quota_exhausted,
    quota_cooling,
    resolve_gemini_api_keys,
)

DEFAULT_GEMINI_TTS_MODEL = "gemini-3.1-flash-tts-preview"
FALLBACK_GEMINI_TTS_MODEL = "gemini-2.5-flash-preview-tts"
GEMINI_TTS_MODELS = (DEFAULT_GEMINI_TTS_MODEL, FALLBACK_GEMINI_TTS_MODEL)
OUTPUT_SAMPLE_RATE = 24000
MAX_TTS_ATTEMPTS = 4
TTS_TIMEOUT_SECONDS = 60
TTS_TIMEOUT_PER_EXTRA_LINE = 20
# Mo hinh sinh giong ngau nhien: temperature thap + seed co dinh giu cao do/nang luong on dinh.
GEMINI_TTS_TEMPERATURE = 0.25
GEMINI_TTS_SEED = 7
# Gop toi da 5 cau / 450 ky tu moi lan goi: cung 1 hoi doc -> cung 1 chat giong.
GEMINI_TTS_BATCH_SIZE = 5
GEMINI_TTS_BATCH_CHARS = 450
# Chi model da kiem chung doc gop nhom on dinh (3.1: tach dung 11/11 cau qua 4 lan thu that).
# 2.5-flash-preview-tts doc cau dau roi tra ~97s im lang / finishReason=OTHER -> doc tung cau.
# synthesize_batch chi goi cac model nay; ca nhom het quota thi tat gop nhom ca phien ngay.
BATCH_CAPABLE_MODELS = frozenset({DEFAULT_GEMINI_TTS_MODEL})
# Doi khi doi chi dan/cach goi: clip cu trong tts_cache va dub track da luu khong bi dung lai.
GEMINI_TTS_PROFILE = "style-v4"
# 429 co retryDelay dai hon nguong nay (het quota trong ngay) thi khong cho.
MAX_RATE_LIMIT_WAIT_SECONDS = 45.0
# Tach nhom theo khoang lang (-40 dB, >= 0.3s); moi cau >= MIN_LINE_SEC va toc do doc
# (giay/ky tu) tung cau phai gan trung vi, neu khong la tach sai -> doc tung cau.
SILENCE_NOISE_DB = -40
SILENCE_MIN_SEC = 0.3
MIN_LINE_SEC = 0.25
LINE_RATE_TOLERANCE = (0.55, 1.8)
MIN_RATE_CHARS = 6
MAX_CUT_CANDIDATES = 12

# Giong nam tre 25-30 tuoi, tong trung-sang theo yeu cau nguoi dung (ban truoc qua tram/gia).
# Giu cac rang buoc da kiem chung that: chi doc TRANSCRIPT, 1 cao do / nhip / do to moi cau,
# cau cam than va cau hoi khong "dien" (truoc do bi het, to hon ~5 dB).
STYLE_PROMPT = (
    "Read the TRANSCRIPT below aloud in {language}. Speak ONLY the transcript lines; never read "
    "these notes or the word TRANSCRIPT.\n"
    "Voice: a young {language} man aged 25 to 30 with a clear mid-to-bright pitch, crisp "
    "articulation and a healthy, energetic tone; clear standard {language} pronunciation. Not "
    "deep, not husky, not old-sounding.\n"
    "Style: a confident TikTok tech reviewer talking to one viewer at a tight, lively "
    "conversational pace, never slow or drawn out; upbeat but controlled. Keep one voice for the "
    "whole reading: the same pitch, pace, loudness and timbre on every line. Exclamations, names "
    "and short questions use that same voice: no acting, no character voices, no shouting, no "
    "sudden pitch or tone changes.\n"
)
BATCH_PAUSE_PROMPT = (
    "Pauses: leave a clear silent pause of about 0.7 seconds between transcript lines.\n"
)
# Model tra 200 nhung khong co audio (finishReason OTHER...) 2 lan lien voi chi dan -> loi tran.
MAX_NO_AUDIO_WITH_STYLE = 2
_CONFIG_FIELD_ERROR = re.compile(r"seed|temperature|unknown name|invalid json payload", re.I)

# Dong ho/sleep tach rieng de test khong cho that.
_sleep = time.sleep
_now = time.monotonic


def build_tts_prompt(texts: list[str], language: str = "vi", styled: bool = True) -> str:
    """Chi dan phong cach + TRANSCRIPT; nhieu cau thi cach nhau 1 dong trong va dan ngat nghi.
    `styled=False`: chi loi thoai tran (cach goi cu) cho model khong tra audio khi co chi dan."""
    name = LANGUAGE_NAMES.get(language, language)
    lines = [" ".join(text.split()) for text in texts]
    if not styled:
        return "\n\n".join(lines)
    head = STYLE_PROMPT.format(language=name)
    if len(lines) > 1:
        head += BATCH_PAUSE_PROMPT
    return head + "TRANSCRIPT:\n" + "\n\n".join(lines)


def plan_tts_batches(texts: list[str]) -> list[tuple[int, int]]:
    """Chia cac cau thanh nhom lien tiep <= GEMINI_TTS_BATCH_SIZE cau va <= BATCH_CHARS ky tu."""
    spans: list[tuple[int, int]] = []
    start, chars = 0, 0
    for index, text in enumerate(texts):
        size = len(text)
        if index > start and (
            index - start >= GEMINI_TTS_BATCH_SIZE or chars + size > GEMINI_TTS_BATCH_CHARS
        ):
            spans.append((start, index))
            start, chars = index, 0
        chars += size
    if start < len(texts):
        spans.append((start, len(texts)))
    return spans


def detect_silences(wav_path: Path) -> list[tuple[float, float]]:
    """Khoang lang (bat dau, ket thuc) theo ffmpeg silencedetect."""
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(wav_path),
            "-af",
            f"silencedetect=noise={SILENCE_NOISE_DB}dB:d={SILENCE_MIN_SEC}",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    starts = [float(v) for v in re.findall(r"silence_start: (-?[\d.]+)", proc.stderr)]
    ends = [float(v) for v in re.findall(r"silence_end: ([\d.]+)", proc.stderr)]
    ends += [float("inf")] * (len(starts) - len(ends))  # khoang lang keo toi het file
    return [(max(0.0, start), end) for start, end in zip(starts, ends, strict=False)]


def _line_durations(cuts: list[float], total_sec: float) -> list[float]:
    bounds = [0.0, *cuts, total_sec]
    return [end - start for start, end in zip(bounds, bounds[1:], strict=False)]


def _plausible_split(durations: list[float], texts: list[str]) -> bool:
    """Moi doan du dai va toc do doc (giay/ky tu) gan trung vi: khong dinh 2 cau, khong cat
    giua cau. Cau rat ngan tinh toi thieu MIN_RATE_CHARS ky tu de khong bi loai oan."""
    if min(durations) < MIN_LINE_SEC:
        return False
    weights = [max(MIN_RATE_CHARS, sum(ch.isalnum() for ch in text)) for text in texts]
    rates = [d / w for d, w in zip(durations, weights, strict=True)]
    middle = statistics.median(rates)
    low, high = LINE_RATE_TOLERANCE
    return all(low * middle <= rate <= high * middle for rate in rates)


def plan_batch_cuts(
    silences: list[tuple[float, float]], total_sec: float, texts: list[str]
) -> list[float] | None:
    """Diem cat giua cac cau (giua khoang lang), hoac None neu tach khong chac chan.

    Trong cac to hop len(texts)-1 khoang lang ben trong (khong cham dau/cuoi file) cho ra doan
    hop ly (_plausible_split), chon to hop co tong do dai khoang lang lon nhat: ngat giua cau
    (~0.7s theo chi dan) dai hon ngat o dau phay.
    """
    need = len(texts) - 1
    if need <= 0:
        return []
    inner = [(a, min(b, total_sec)) for a, b in silences if a > 0.05 and b < total_sec - 0.05]
    inner = sorted(inner, key=lambda gap: gap[1] - gap[0], reverse=True)[:MAX_CUT_CANDIDATES]
    if len(inner) < need:
        return None
    best: tuple[float, list[float]] | None = None
    for combo in itertools.combinations(sorted(inner), need):
        cuts = [round((a + b) / 2, 3) for a, b in combo]
        if not _plausible_split(_line_durations(cuts, total_sec), texts):
            continue
        score = sum(b - a for a, b in combo)
        if best is None or score > best[0]:
            best = (score, cuts)
    return best[1] if best else None


class GeminiNoAudioError(ValueError):
    """Gemini tra ve 200 nhung khong co du lieu audio."""


class GeminiModelsUnavailableError(RuntimeError):
    """Moi cap (khoa, model) duoc phep dang het quota hoac khong dung duoc."""


def _fmt_wait(seconds: float | None) -> str:
    if seconds is None:
        return "không rõ"
    if seconds < 120:
        return f"{seconds:.0f} giây"
    if seconds < 7200:
        return f"{seconds / 60:.0f} phút"
    return f"{seconds / 3600:.1f} giờ"


def _write_wav(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # 16-bit PCM
        wf.setframerate(OUTPUT_SAMPLE_RATE)
        wf.writeframes(pcm)


def _error_info(exc: urllib.error.HTTPError) -> tuple[str, float | None]:
    """(thong bao ngan, retryDelay giay neu co) tu than loi JSON cua Gemini."""
    try:
        body = exc.read().decode("utf-8", "replace")
    except Exception:
        body = ""
    message, delay = body, None
    try:
        error = json.loads(body)["error"]
        message = str(error.get("message", ""))
        for detail in error.get("details", []) or []:
            raw = str(detail.get("retryDelay", ""))
            if raw.endswith("s"):
                delay = float(raw[:-1])
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return " ".join(message.split())[:160], delay


# Chi dung giong nam Studio (uu tien giong nam tu nhien toan he thong)
_VOICE_MAP = {
    "vi-VN-NamMinhNeural": "Fenrir",
    "vi-preset:podcast": "Charon",
    "vi-preset:tiktok_review": "Puck",
    "vi-preset:storyteller": "Enceladus",
    "vi-preset:finance_news": "Orus",
    "en-US-AndrewMultilingualNeural": "Fenrir",
    "en-US-BrianMultilingualNeural": "Orus",
}


def resolve_gemini_voice(edge_voice: str | None) -> str:
    if edge_voice and edge_voice.startswith("gemini:"):
        return edge_voice.split(":", 1)[1]
    if edge_voice and edge_voice in _VOICE_MAP:
        return _VOICE_MAP[edge_voice]
    return "Charon"


class GeminiTTSSynthesizer:
    # Tu thu lai + xoay khoa ben trong; tang ngoai khong nhan doi so lan thu.
    _handles_own_retries = True

    def __init__(
        self,
        voice: str = "Charon",
        api_key: str | None = None,
        model: str | None = None,
        language: str = "vi",
        *,
        rate_percent: int = 0,
        pitch_hz: int = 0,
    ):
        self._rate_percent = rate_percent
        self._pitch_hz = pitch_hz
        self._api_keys = resolve_gemini_api_keys(api_key)
        if not self._api_keys:
            raise ValueError("Chưa cấu hình GEMINI_API_KEY.")
        self._api_key = self._api_keys[0]
        # Nhan hien thi trong log thay cho khoa that.
        self._key_labels = {
            key: "khóa chính" if i == 0 else "khóa dự phòng" if i == 1 else f"khóa dự phòng {i}"
            for i, key in enumerate(self._api_keys)
        }
        self._voice = voice
        self._language = language
        self._preferred_model = model or os.environ.get(
            "GEMINI_TTS_MODEL", DEFAULT_GEMINI_TTS_MODEL
        )
        self._model = self._preferred_model
        # Khoa sau cau dau tien thanh cong: ca video doc bang 1 model (doi model = doi mau giong).
        self._locked_model: str | None = None
        self._dead_models: set[str] = set()
        self._batch_notice = False
        self._batch_disabled = False
        self._plain_models: set[str] = set()
        self._generation_extra: dict[str, float | int] = {
            "temperature": GEMINI_TTS_TEMPERATURE,
            "seed": GEMINI_TTS_SEED,
        }

    def __enter__(self) -> GeminiTTSSynthesizer:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    @property
    def sample_rate(self) -> int:
        return OUTPUT_SAMPLE_RATE

    @property
    def locked_model(self) -> str | None:
        return self._locked_model

    def synthesize(self, text: str, output_path: Path) -> None:
        pcm = self._request_audio([text], TTS_TIMEOUT_SECONDS)
        _write_wav(output_path, pcm)
        adjust_neutral_voice(output_path, self._rate_percent, self._pitch_hz)

    def can_batch(self) -> bool:
        """Co nen doc gop nhom khong: model se dung phai thuoc BATCH_CAPABLE_MODELS va con cap
        (khoa, model) gop nhom chua dinh 429 trong tien trinh nay."""
        if self._batch_disabled:
            return False
        pairs = self._pairs()
        model = self._locked_model or (pairs[0][1] if pairs else None)
        if model not in BATCH_CAPABLE_MODELS or model in self._plain_models:
            if not self._batch_notice:
                self._batch_notice = True
                print(
                    f"[tts] Gemini TTS: model {model} không đọc gộp nhóm ổn định -> đọc từng câu."
                )
            return False
        if all(quota_cooling(*pair) for pair in self._pairs(BATCH_CAPABLE_MODELS)):
            self._disable_batch("đang hết quota (HTTP 429) trên mọi khóa")
            return False
        return True

    def _disable_batch(self, reason: str) -> None:
        if not self._batch_disabled:
            self._batch_disabled = True
            models = ", ".join(sorted(BATCH_CAPABLE_MODELS))
            print(
                f"[tts] Gemini TTS: model đọc gộp nhóm ({models}) {reason} -> tắt gộp nhóm, "
                "đọc từng câu ngay."
            )

    def synthesize_batch(self, items: list[tuple[str, Path]]) -> bool:
        """Doc lien nhieu cau trong 1 lan goi (cung 1 chat giong) roi tach theo khoang lang.

        Chi goi model trong BATCH_CAPABLE_MODELS, khong cho retryDelay: ca nhom model nay het
        quota thi tat gop nhom ca phien va tra False ngay. False con khi request loi hoac tach
        khong chac chan; nguoi goi doc tung cau (van cung chi dan phong cach, temperature/seed
        va model da khoa nen giong van dong nhat)."""
        if not items:
            return True
        if len(items) == 1:
            self.synthesize(items[0][0], items[0][1])
            return True
        if not self.can_batch():
            return False
        texts = [text for text, _ in items]
        timeout = TTS_TIMEOUT_SECONDS + TTS_TIMEOUT_PER_EXTRA_LINE * (len(items) - 1)
        try:
            pcm = self._request_audio(
                texts, timeout, models=BATCH_CAPABLE_MODELS, wait_on_429=False
            )
        except GeminiModelsUnavailableError as exc:
            self._disable_batch(f"không dùng được ({_short(exc)})")
            return False
        except Exception as exc:
            print(f"[tts] Gemini TTS lỗi khi đọc nhóm {len(items)} câu ({_short(exc)}).")
            return False
        first = items[0][1]
        batch_wav = first.parent / f"_gemini_batch_{first.stem}.wav"
        try:
            _write_wav(batch_wav, pcm)
            total = len(pcm) / 2 / OUTPUT_SAMPLE_RATE
            cuts = plan_batch_cuts(detect_silences(batch_wav), total, texts)
            if cuts is None:
                print(
                    f"[tts] Gemini TTS: không tách chắc chắn được nhóm {len(items)} câu theo "
                    "khoảng lặng -> đọc từng câu."
                )
                return False
            bounds = [0.0, *cuts, total]
            for (_, out_path), start, end in zip(items, bounds, bounds[1:], strict=False):
                frame_start = int(start * OUTPUT_SAMPLE_RATE) * 2
                frame_end = int(end * OUTPUT_SAMPLE_RATE) * 2
                _write_wav(out_path, pcm[frame_start:frame_end])
                adjust_neutral_voice(out_path, self._rate_percent, self._pitch_hz)
            return True
        finally:
            batch_wav.unlink(missing_ok=True)

    def _pairs(self, models: frozenset[str] | None = None) -> list[tuple[str, str]]:
        """Cap (khoa, model) theo thu tu thu: model da khoa dung truoc (doi model = doi mau
        giong), trong cung model thi cap dang nghi 429 xuong cuoi. `models`: chi cac model nay."""
        pairs = [
            pair
            for pair in iter_gemini_key_model_pairs(
                self._api_keys, self._preferred_model, GEMINI_TTS_MODELS
            )
            if pair[1] not in self._dead_models and (models is None or pair[1] in models)
        ]
        if self._locked_model:
            pairs.sort(key=lambda pair: (pair[1] != self._locked_model, quota_cooling(*pair)))
        return pairs

    def _next_pair(
        self, tried: set[tuple[str, str]], models: frozenset[str] | None = None
    ) -> tuple[str, str] | None:
        candidates = [pair for pair in self._pairs(models) if pair not in tried]
        same_model = [pair for pair in candidates if pair[1] == self._model]
        return (same_model or candidates or [None])[0]

    def _label(self, key: str) -> str:
        return self._key_labels.get(key, "khóa")

    def _request_audio(
        self,
        texts: list[str],
        timeout: float,
        models: frozenset[str] | None = None,
        wait_on_429: bool = True,
    ) -> bytes:
        """Goi Gemini TTS giu nguyen 1 model: 429 -> khoa du phong cung model -> cho ngan
        (retryDelay) roi thu lai cung model -> chi khi van het quota moi doi model.

        `models`: chi goi cac model nay (doc gop nhom); het cap dung duoc thi bao
        GeminiModelsUnavailableError. `wait_on_429=False`: khong cho retryDelay.
        Moi lan xoay khoa / cho / doi model / thu lai deu in 1 dong log (khong lo khoa)."""
        last_error: Exception | str = "Không còn khóa hoặc model Gemini TTS dùng được"
        tried: set[tuple[str, str]] = set()
        waited_models: set[str] = set()
        no_audio: dict[str, int] = {}
        pairs = self._pairs(models)
        if not pairs:
            raise GeminiModelsUnavailableError(last_error)
        if self._locked_model is None or self._locked_model not in {p[1] for p in pairs}:
            self._model = pairs[0][1]  # cap con quota truoc (cap dang nghi 429 xuong cuoi)
        else:
            self._model = self._locked_model
        budget = MAX_TTS_ATTEMPTS + len(pairs)
        attempt = 0
        while attempt < budget:
            attempt += 1
            pair = self._next_pair(tried, models)
            if pair is None:
                if models is not None:
                    raise GeminiModelsUnavailableError(_short(last_error))
                break
            if pair[1] != self._model:
                print(f"[tts] Gemini TTS chuyển sang model {pair[1]}.")
            self._api_key, self._model = pair
            styled = pair[1] not in self._plain_models
            prompt = build_tts_prompt(texts, self._language, styled=styled)
            label, started = self._label(pair[0]), _now()
            try:
                pcm = self._call_api(prompt, timeout)
            except urllib.error.HTTPError as exc:
                message, delay = _error_info(exc)
                last_error = f"HTTP {exc.code}: {message}" if message else f"HTTP {exc.code}"
                if exc.code == 429:
                    tried.add(pair)
                    cooldown = min(QUOTA_COOLDOWN_SECONDS, max(60.0, delay or 0.0))
                    mark_quota_exhausted(pair[0], pair[1], seconds=cooldown)
                    others = [p for p in self._pairs(models) if p[1] == pair[1] and p not in tried]
                    if others:
                        print(
                            f"[tts] Gemini TTS gặp 429 trên {pair[1]} ({label}) -> chuyển sang "
                            f"{self._label(others[0][0])}."
                        )
                        continue
                    short = delay is None or delay <= MAX_RATE_LIMIT_WAIT_SECONDS
                    if wait_on_429 and short and pair[1] not in waited_models and attempt < budget:
                        waited_models.add(pair[1])
                        wait = min(MAX_RATE_LIMIT_WAIT_SECONDS, max(delay or 0.0, 6.0))
                        print(
                            f"[tts] Gemini TTS gặp 429 trên {pair[1]} ở mọi khóa, chờ {wait:.0f} "
                            "giây rồi thử lại cùng model..."
                        )
                        _sleep(wait)
                        tried = {p for p in tried if p[1] != pair[1]}
                        continue
                    print(
                        f"[tts] Gemini TTS: {pair[1]} hết quota trên mọi khóa (Gemini hẹn thử lại "
                        f"sau {_fmt_wait(delay)})."
                    )
                    continue  # het cach giu model: _next_pair chuyen sang model con lai
                if (
                    exc.code == 400
                    and self._generation_extra
                    and _CONFIG_FIELD_ERROR.search(message)
                ):
                    print("[tts] Gemini TTS không nhận temperature/seed -> gửi lại không kèm.")
                    self._generation_extra = {}
                    continue
                if exc.code in (401, 403):
                    print(f"[tts] Gemini TTS: {label} bị từ chối (HTTP {exc.code}) -> bỏ khóa này.")
                    self._api_keys = [k for k in self._api_keys if k != pair[0]]
                    continue
                if exc.code == 404:
                    print(f"[tts] Gemini TTS: model {pair[1]} không khả dụng (HTTP 404) -> bỏ.")
                    self._dead_models.add(pair[1])
                    if self._locked_model == pair[1]:
                        self._locked_model = None
                    continue
                if exc.code >= 500 or exc.code == 408:
                    self._retry_pause(f"HTTP {exc.code} trên {pair[1]}", attempt, budget)
                    continue
                break
            except GeminiNoAudioError as exc:
                last_error = exc
                no_audio[pair[1]] = no_audio.get(pair[1], 0) + 1
                elapsed = _now() - started
                if styled and no_audio[pair[1]] >= MAX_NO_AUDIO_WITH_STYLE:
                    self._plain_models.add(pair[1])
                    print(
                        f"[tts] Cảnh báo: {pair[1]} không trả audio khi kèm chỉ dẫn giọng ({exc}) "
                        "-> gửi lời thoại trần cho model này (vẫn khóa temperature/seed)."
                    )
                else:
                    print(
                        f"[tts] Gemini TTS: {pair[1]} không trả audio sau {elapsed:.0f} giây "
                        f"({exc}) -> thử lại."
                    )
                if attempt < budget:
                    _sleep(1.0)
                continue
            except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                last_error = exc  # mat mang / qua thoi gian / phan hoi sai dinh dang
                detail = f"{type(exc).__name__} sau {_now() - started:.0f} giây trên {pair[1]}"
                self._retry_pause(detail, attempt, budget)
                continue
            self._lock(self._model)
            return pcm
        raise RuntimeError(f"Gemini TTS thất bại sau {attempt} lần thử: {_short(last_error)}")

    def _retry_pause(self, detail: str, attempt: int, budget: int) -> None:
        if attempt >= budget:
            return
        wait = 3.0 * min(attempt, 3)
        print(
            f"[tts] Gemini TTS lỗi ({detail}), thử lại sau {wait:.0f} giây ({attempt}/{budget})..."
        )
        _sleep(wait)

    def _lock(self, model: str) -> None:
        if self._locked_model == model:
            return
        if self._locked_model is None:
            print(
                f"[tts] Gemini TTS giữ cố định model {model} cho cả video "
                "để đồng nhất 1 chất giọng."
            )
        else:
            print(
                f"[tts] Cảnh báo: {self._locked_model} hết quota trên mọi khóa, buộc đổi sang "
                f"{model}; màu giọng có thể lệch nhẹ từ câu này."
            )
        self._locked_model = model

    def _call_api(self, prompt: str, timeout: float = TTS_TIMEOUT_SECONDS) -> bytes:
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self._voice}}
                },
                **self._generation_extra,
            },
        }
        request = urllib.request.Request(
            GEMINI_API_URL.format(model=self._model),
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self._api_key},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        candidate = (payload.get("candidates") or [{}])[0]
        for part in (candidate.get("content") or {}).get("parts") or []:
            data = (part.get("inlineData") or {}).get("data")
            if data:
                return base64.b64decode(data)
        reason = candidate.get("finishReason") or (payload.get("promptFeedback") or {}).get(
            "blockReason", "không rõ"
        )
        raise GeminiNoAudioError(f"Gemini TTS không trả audio (finishReason={reason})")


def _short(exc: object) -> str:
    return " ".join(str(exc).split())[:160]
