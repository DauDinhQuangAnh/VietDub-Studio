"""Adapter text-to-speech dung `edge-tts` (goi giong Neural TTS that cua
Microsoft qua tinh nang "Doc to" tren trinh duyet Edge - mien phi, khong can
API key, khong can dang ky tai khoan).

**THAY THE `tts_mms.py` (MMS-TTS) sau khi test tren may dev that (2026-07-03):
chat luong giong doc cua MMS-TTS qua te (VITS robot, phat am sai nhieu) - xem
HANDOFF.md Phase 5b, muc "Quyet dinh moi".** edge-tts cho giong tu nhien hon
han vi day chinh la giong Azure Neural TTS thuong mai cua Microsoft, chi la
duoc expose mien phi qua giao thuc noi bo cua Edge.

**DANH DOI QUAN TRONG:** day la adapter DUY NHAT trong toan bo pipeline can
INTERNET (goi API cua Microsoft qua thu vien `edge-tts`, khong chay local nhu
Whisper/WhisperX/pyannote/DeepFilterNet/NLLB). Vi day la giao thuc noi bo
KHONG chinh thuc (reverse-engineered tu Edge browser, khong phai API chinh
thuc duoc Microsoft cong bo/dam bao), Microsoft co the thay doi va lam gian
doan bat ky luc nao - neu gap loi ket noi, kiem tra phien ban `edge-tts` moi
nhat (`pip install -U edge-tts`) truoc. Neu can bo phu thuoc internet hoan
toan sau nay, xem lai VieNeu-TTS (github.com/pnnbao97/VieNeu-TTS) - TTS tieng
Viet local/GPU, co voice cloning, nhung chua duoc thu nghiem trong du an nay.

**Loi `close code 1006` (do that 2026-12-16, edge-tts 7.4.2 = ban moi nhat tren PyPI):**
Microsoft tra `turn.start`, `response` roi dong WebSocket 1006 khong kem audio
(`ConnectionClosedBeforeAudio`) cho CA HAI giong vi-VN (NamMinh, HoaiMy) voi cau moi; cung IP
cung luc `en-US-GuyNeural` doc 5/5. Cau da tung tong hop van tra ngay (cache phia server). Tuc la
backend giong vi-VN qua tai/gian doan phia Microsoft, KHONG phai do phien ban thu vien, chan IP,
batch SSML, dinh dang pitch/rate hay ket noi song song. Adapter vi vay: thu lai tung cau voi ket
noi moi + backoff co jitter, gioi han ket noi dong thoi, va de `speech_synthesis` ket luan
Edge chet sau mot ngan sach tham do ngan de chuyen sang giong nam du phong.
"""

import os
import random
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from pipeline.domain.voice_profiles import HTX_CLEAR_SOURCE_PITCH, HTX_CLEAR_VOICE
from pipeline.infrastructure.audio_mixer import FINAL_LIMITER, preset_voice_filter
from pipeline.infrastructure.audio_timing import adjust_neutral_voice
from pipeline.infrastructure.htx_clear import apply_clear_voice

EDGE_VOICE_PROFILE = "neutral-retry-v2"

# Cac giong "Multilingual" cua Azure Neural TTS - 1 giong doc duoc RAT NHIEU
# ngon ngu (bao gom tieng Viet), tu nhan dien ngon ngu tu text dau vao. Da
# xac nhan co mat trong danh sach cua edge-tts (endpoint mien phi). Dung lam
# lua chon bo sung cho MOI ngon ngu ben canh giong ban dia.
_MULTILINGUAL_VOICES = {
    "Andrew (nam, đa ngôn ngữ)": "en-US-AndrewMultilingualNeural",
    "Brian (nam, đa ngôn ngữ)": "en-US-BrianMultilingualNeural",
    "Remy (nam, đa ngôn ngữ)": "fr-FR-RemyMultilingualNeural",
    "Florian (nam, đa ngôn ngữ)": "de-DE-FlorianMultilingualNeural",
}

# Cac preset phong cach dac biet rieng cho Tieng Viet (giong nam: Podcast,
# Review cong nghe TikTok, Ke chuyen/Tai lieu, Phan tich chuyen gia).
# Luu y: giu rate_offset = 0 de pacing_engine.py dieu phoi toc do duy nhat
# khop voi nguoi noi goc, tranh cong don toc do (+rate_offset x adaptive tempo).
VI_VOICE_PRESETS: dict[str, dict[str, float | int | str]] = {
    "vi-preset:podcast": {
        "base_voice": "vi-VN-NamMinhNeural",
        "rate_offset": 0,
        "pitch_offset": 0,
        "gtts_pitch": 0.93,
        "gtts_speed": 1.06,
    },
    "vi-preset:tiktok_review": {
        "base_voice": "vi-VN-NamMinhNeural",
        "rate_offset": 0,
        "pitch_offset": 0,
        "gtts_pitch": 0.98,
        "gtts_speed": 1.08,
    },
    "vi-preset:storyteller": {
        "base_voice": "vi-VN-NamMinhNeural",
        "rate_offset": 0,
        "pitch_offset": 0,
        "gtts_pitch": 0.94,
        "gtts_speed": 1.04,
    },
    "vi-preset:finance_news": {
        "base_voice": "vi-VN-NamMinhNeural",
        "rate_offset": 0,
        "pitch_offset": 2,
        "gtts_pitch": 0.96,
        "gtts_speed": 1.06,
    },
}

_GEMINI_VI_VOICES = {
    "Charon — Studio Podcast Chuyên Gia (nam)": "gemini:Charon",
    "Fenrir — Studio Review Năng Lượng (nam)": "gemini:Fenrir",
    "Orus — Studio Bản Tin & Phân Tích (nam)": "gemini:Orus",
    "Puck — Studio TikTok Trẻ Trung (nam)": "gemini:Puck",
    "Enceladus — Studio Podcast Đêm Khuya (nam)": "gemini:Enceladus",
    "Iapetus — Studio Thuyết Minh Tài Liệu (nam)": "gemini:Iapetus",
}

# Ma ngon ngu noi bo (khop translator_nllb.SUPPORTED_LANGUAGES) -> danh sach
# giong NAM cho nguoi dung chon: {nhan hien thi: ten giong TTS}. Giong DAU
# TIEN trong moi dict la mac dinh (dict Python giu thu tu chen).
VOICE_OPTIONS: dict[str, dict[str, str]] = {
    "vi": {
        "NamMinh (nam)": "vi-VN-NamMinhNeural",
        "HTX 250 Hz Clear": HTX_CLEAR_VOICE,
        "NamMinh — Podcast Trầm Ấm (nam)": "vi-preset:podcast",
        "NamMinh — Review Công Nghệ TikTok (nam)": "vi-preset:tiktok_review",
        "NamMinh — Kể Chuyện / Tài Liệu (nam)": "vi-preset:storyteller",
        "NamMinh — Phân Tích Chuyên Gia (nam)": "vi-preset:finance_news",
        **_GEMINI_VI_VOICES,
        **_MULTILINGUAL_VOICES,
    },
    "en": {
        "Guy (nam, mặc định)": "en-US-GuyNeural",
        **_MULTILINGUAL_VOICES,
    },
    "zh": {
        "Yunxi (nam, mặc định)": "zh-CN-YunxiNeural",
        **_MULTILINGUAL_VOICES,
    },
    "ja": {
        "Keita (nam, mặc định)": "ja-JP-KeitaNeural",
        **_MULTILINGUAL_VOICES,
    },
    "ko": {
        "InJoon (nam, mặc định)": "ko-KR-InJoonNeural",
        **_MULTILINGUAL_VOICES,
    },
    "fr": {
        "Henri (nam, mặc định)": "fr-FR-HenriNeural",
        **_MULTILINGUAL_VOICES,
    },
    "es": {
        "Alvaro (nam, mặc định)": "es-ES-AlvaroNeural",
        **_MULTILINGUAL_VOICES,
    },
}


def default_voice(language: str) -> str:
    if language not in VOICE_OPTIONS:
        raise ValueError(f"Ngôn ngữ TTS chưa hỗ trợ: {language}")
    return next(iter(VOICE_OPTIONS[language].values()))


def edge_voice_for(voice: str | None, language: str) -> str:
    """Giong Edge cho `voice`. Giong `gemini:*` chi Gemini doc duoc: khi phai roi sang Edge
    (Gemini het quota/loi) dung giong nam mac dinh cua ngon ngu (vi -> NamMinh), khong truyen
    nguyen ten `gemini:Fenrir` cho Edge (truoc day bao `Invalid voice` roi roi thang xuong gTTS)."""
    if not voice or voice.startswith("gemini:"):
        return default_voice(language)
    return voice


# Tag phong cach cho tung giong (hien o UI de nguoi dung chon theo muc dich).
# Giong khong co trong dict nay hien tag chung "Đa dụng".
VOICE_STYLES: dict[str, str] = {
    HTX_CLEAR_VOICE: "Giọng sáng, rõ chữ, giảm âm trầm. Một giọng cho cả video.",
    "vi-VN-NamMinhNeural": "Tin tức, công nghệ, chuẩn",
    "vi-preset:podcast": "Podcast trầm ấm, trò chuyện sâu",
    "vi-preset:tiktok_review": "Review công nghệ TikTok, nhanh & cuốn",
    "vi-preset:storyteller": "Kể chuyện, phim tài liệu, sâu lắng",
    "vi-preset:finance_news": "Phân tích kinh tế, chuyên gia đĩnh đạc",
    "gemini:Charon": "Studio Podcast chuyên gia, trầm nam tính",
    "gemini:Fenrir": "Studio Review công nghệ, mạnh mẽ năng lượng",
    "gemini:Orus": "Studio Bản tin & phân tích chuyên sâu",
    "gemini:Puck": "Studio TikTok trẻ trung, nhanh nhạy",
    "gemini:Enceladus": "Studio Podcast đêm khuya, êm ấm",
    "gemini:Iapetus": "Studio Thuyết minh tài liệu, chắc giọng",
    "en-US-GuyNeural": "Tin tức, quảng cáo",
    "en-US-AndrewMultilingualNeural": "Kể chuyện, ấm",
    "en-US-BrianMultilingualNeural": "Trò chuyện, điềm tĩnh",
}

DEFAULT_VOICE_STYLE = "Đa dụng"


def voice_catalog(language: str) -> list[dict]:
    """Danh sach giong cho UI: moi giong 1 dict {label, id, gender, style,
    recommended}. Giong ban dia cua ngon ngu (id bat dau bang prefix vd.
    `vi-VN`) duoc danh dau recommended=True - phat am chuan hon han giong
    multilingual (von uu tien tieng Anh/Au), UI nen hien nhom nay len dau.
    """
    if language not in VOICE_OPTIONS:
        raise ValueError(f"Ngôn ngữ TTS chưa hỗ trợ: {language}")
    native_prefixes = {
        "vi": "vi-",
        "en": "en-",
        "zh": "zh-",
        "ja": "ja-",
        "ko": "ko-",
        "fr": "fr-",
        "es": "es-",
    }
    prefix = native_prefixes[language]
    catalog = []
    for label, voice_id in VOICE_OPTIONS[language].items():
        is_native = (
            (voice_id.startswith(prefix) and "Multilingual" not in voice_id)
            or voice_id.startswith("vi-preset:")
            or voice_id.startswith("gemini:")
        )
        catalog.append(
            {
                "label": label,
                "id": voice_id,
                "gender": "nam",
                "style": VOICE_STYLES.get(voice_id, DEFAULT_VOICE_STYLE),
                "recommended": is_native,
            }
        )
    # Giong de xuat (ban dia) len dau, giu nguyen thu tu goc trong tung nhom.
    return sorted(catalog, key=lambda v: not v["recommended"])


# Cau mau de "nghe thu" giong ngay trong UI truoc khi chay job that.
SAMPLE_SENTENCES = {
    "vi": "Xin chào, đây là giọng đọc thử của công cụ lồng tiếng.",
    "en": "Hello, this is a voice preview from the dubbing tool.",
    "zh": "你好，这是配音工具的语音试听。",
    "ja": "こんにちは、これは吹き替えツールの音声プレビューです。",
    "ko": "안녕하세요, 더빙 도구의 음성 미리듣기입니다.",
    "fr": "Bonjour, ceci est un aperçu vocal de l'outil de doublage.",
    "es": "Hola, esta es una vista previa de voz de la herramienta de doblaje.",
}


def _format_rate(rate_percent: int) -> str:
    return f"{rate_percent:+d}%"


def _format_pitch(pitch_hz: int) -> str:
    return f"{pitch_hz:+d}Hz"


# Keep headroom for every slider step. This ratio approximates a 1 Hz change
# on the Vietnamese source voice. The exact pitch depends on the utterance.
MALE_GTTS_PITCH = 0.80
MALE_GTTS_PITCH_RANGE = (0.675, 0.965)
MALE_GTTS_PITCH_PER_HZ = 0.0045
_GTTS_PRESET_REFERENCE_PITCH = 0.95
_DEFAULT_GTTS_PITCH = 0.92


def is_male_voice(voice: str | None) -> bool:
    """Moi giong trong catalog (va preset vi / giong Gemini Studio) deu la giong nam."""
    if not voice:
        return True
    if voice.startswith(("vi-preset:", "gemini:")):
        return True
    return any(voice in options.values() for options in VOICE_OPTIONS.values())


def _gtts_pitch(voice: str, base_pitch: float, pitch_hz: int) -> float:
    if is_male_voice(voice):
        low, high = MALE_GTTS_PITCH_RANGE
        flavor = base_pitch / _GTTS_PRESET_REFERENCE_PITCH  # giu sac thai rieng cua tung preset
        value = MALE_GTTS_PITCH * flavor + pitch_hz * MALE_GTTS_PITCH_PER_HZ
        return round(max(low, min(high, value)), 3)
    pitch_mult = max(0.85, min(1.25, 1.0 + pitch_hz * 0.010))
    return round(max(0.85, min(1.18, base_pitch * pitch_mult)), 3)


def resolve_voice_profile(
    voice: str, rate_percent: int = 0, pitch_hz: int = 0
) -> tuple[str, int, int, float, float]:
    """Giai ma preset giong Tieng Viet thanh (edge_voice, rate, pitch, gtts_pitch, gtts_speed).

    `gtts_pitch` cua giong nam luon nam trong MALE_GTTS_PITCH_RANGE: gTTS la giong nu, nen
    phai ha tong ve dai nam du nguoi dung keo pitch_hz duong (truoc day +10Hz day len ~1.08).
    """
    speed_mult = max(0.85, min(1.25, 1.0 + rate_percent * 0.005))
    if voice == HTX_CLEAR_VOICE:
        # Match the approved dry recording. The slider is applied only after pacing.
        speed = round(max(0.90, min(1.25, 1.08 * speed_mult)), 3)
        return "vi-VN-NamMinhNeural", rate_percent, pitch_hz, HTX_CLEAR_SOURCE_PITCH, speed
    preset = VI_VOICE_PRESETS.get(voice)
    if preset:
        gtts_p = _gtts_pitch(voice, float(preset["gtts_pitch"]), pitch_hz)
        gtts_s = round(max(0.90, min(1.25, float(preset["gtts_speed"]) * speed_mult)), 3)
        return (
            str(preset["base_voice"]),
            rate_percent + int(preset["rate_offset"]),
            pitch_hz + int(preset["pitch_offset"]),
            gtts_p,
            gtts_s,
        )
    gtts_p = _gtts_pitch(voice, _DEFAULT_GTTS_PITCH, pitch_hz)
    gtts_s = round(max(0.90, min(1.25, 1.05 * speed_mult)), 3)
    return voice, rate_percent, pitch_hz, gtts_p, gtts_s


def _wav_to_mp3_bytes(wav_path: Path, voice_filter: str | None = None) -> bytes:
    audio_args = ["-af", f"{voice_filter},{FINAL_LIMITER}"] if voice_filter else []
    mp3_path = wav_path.with_suffix(".preview.mp3")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(wav_path), *audio_args, "-b:a", "128k", str(mp3_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        return mp3_path.read_bytes()
    finally:
        mp3_path.unlink(missing_ok=True)


def synthesize_sample(
    language: str, voice: str, rate_percent: int = 0, pitch_hz: int = 0, *, text: str | None = None
) -> bytes:
    audio, _ = synthesize_sample_with_engine(language, voice, rate_percent, pitch_hz, text=text)
    return audio


def synthesize_sample_with_engine(
    language: str,
    voice: str,
    rate_percent: int = 0,
    pitch_hz: int = 0,
    *,
    text: str | None = None,
    engine: str = "auto",
    broadcast_mastering: bool = True,
) -> tuple[bytes, str]:
    """Return MP3 and actual engine. An explicit preview must never silently switch voices."""
    import tempfile

    if voice == HTX_CLEAR_VOICE:
        if language != "vi" or engine == "gemini":
            raise ValueError("HTX Clear dùng gTTS tiếng Việt.")
        engine = "gtts"
    voice_filter = preset_voice_filter(voice) if broadcast_mastering else None
    text = text or SAMPLE_SENTENCES.get(language, SAMPLE_SENTENCES["en"])
    with tempfile.TemporaryDirectory() as folder:
        tmp_wav = Path(folder) / "sample.wav"
        if engine == "gemini" or (engine == "auto" and voice.startswith("gemini:")):
            try:
                from pipeline.infrastructure.gemini_tts import (
                    GeminiTTSSynthesizer,
                    resolve_gemini_voice,
                )

                with GeminiTTSSynthesizer(
                    voice=resolve_gemini_voice(voice),
                    language=language,
                    rate_percent=rate_percent,
                    pitch_hz=pitch_hz,
                ) as ai:
                    ai.synthesize(text, tmp_wav)
                return _wav_to_mp3_bytes(tmp_wav, voice_filter), "gemini"
            except Exception:
                if engine == "gemini":
                    raise

        if engine == "auto":
            try:
                with EdgeTTSSynthesizer(language, voice, rate_percent, pitch_hz) as edge:
                    edge.deadline = _now() + 10
                    edge.synthesize(text, tmp_wav)
                return _wav_to_mp3_bytes(tmp_wav, voice_filter), "edge"
            except Exception:
                tmp_wav.unlink(missing_ok=True)

        from pipeline.infrastructure.gtts_tts import GoogleTranslateTTSSynthesizer

        _, _, _, scale, speed = resolve_voice_profile(voice, rate_percent, pitch_hz)
        with GoogleTranslateTTSSynthesizer(
            language=language, pitch_scale=scale, speed_scale=speed
        ) as fallback:
            fallback.synthesize(text, tmp_wav)
        if voice == HTX_CLEAR_VOICE:
            apply_clear_voice(tmp_wav, pitch_hz)
        return _wav_to_mp3_bytes(tmp_wav, voice_filter), "gtts"


# Chuan hoa 1 sample rate co dinh cho moi clip xuat ra (ep bang ffmpeg khi
# chuyen mp3 -> wav ben duoi) de build_dub_track khong can doan/resample.
OUTPUT_SAMPLE_RATE = 24000
EDGE_BATCH_SIZE = 5
_EDGE_SINGLE_TIMEOUT_SEC = 14.0
_EDGE_BATCH_TIMEOUT_SEC = 18.0
# Cho giua cac lan thu lai 1 cau (moi lan 1 ket noi WebSocket moi), nhan jitter +-20%.
EDGE_RETRY_DELAYS = (1.0, 2.5, 5.0)
EDGE_JITTER = 0.2
# Sau khi ha concurrency (nhieu cau loi lien tiep), giu 1 ket noi trong chung nay giay.
EDGE_THROTTLE_SEC = 120.0

# Dong ho/sleep tach rieng de test gia lap thoi gian ma khong cho that.
_now = time.monotonic
_sleep = time.sleep


def jittered(seconds: float) -> float:
    return seconds * random.uniform(1.0 - EDGE_JITTER, 1.0 + EDGE_JITTER)


def edge_concurrency() -> int:
    """So ket noi Edge TTS dong thoi toi da trong 1 tien trinh (env EDGE_TTS_CONCURRENCY, 1-2)."""
    try:
        value = int(os.environ.get("EDGE_TTS_CONCURRENCY", "1"))
    except ValueError:
        value = 1
    return max(1, min(2, value))


def edge_proxy() -> str | None:
    """Proxy rieng cho Edge TTS (env EDGE_TTS_PROXY, vd. http://host.docker.internal:7890).

    Chi ap dung cho ket noi WebSocket cua Edge TTS, khong anh huong yt-dlp, Gemini hay TikTok.
    """
    raw = os.environ.get("EDGE_TTS_PROXY", "").strip()
    if not raw:
        return None
    if "://" not in raw:
        return f"http://{raw}"
    return raw


def mask_proxy_url(proxy: str) -> str:
    """An user/password trong URL proxy truoc khi ghi log."""
    parsed = urlsplit(proxy)
    if parsed.username is None and parsed.password is None:
        return proxy
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"***@{host}"
    if parsed.port is not None:
        netloc = f"{netloc}:{parsed.port}"
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


class _EdgeGate:
    """Gioi han so ket noi Edge dong thoi (worker + nghe thu o API) va ha ve 1 khi Edge loi."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._active = 0
        self._throttled_until = 0.0

    @property
    def limit(self) -> int:
        return 1 if _now() < self._throttled_until else edge_concurrency()

    @contextmanager
    def slot(self) -> Iterator[None]:
        with self._cond:
            while self._active >= self.limit:
                self._cond.wait(timeout=0.5)
            self._active += 1
        try:
            yield
        finally:
            with self._cond:
                self._active -= 1
                self._cond.notify_all()

    def throttle(self, seconds: float = EDGE_THROTTLE_SEC) -> None:
        with self._cond:
            self._throttled_until = _now() + seconds


EDGE_GATE = _EdgeGate()


def _edge_communicate(edge_tts_mod, text: str, voice: str, *, rate: str, pitch: str, **extra):
    """Tao edge_tts.Communicate voi timeout gon va max_retries=0 (tuong thich ca 7.3 lan 7.4+).

    Thu vien 7.4 tu thu lai 1006 voi delay co dinh 1s/2s; adapter tat no di va tu thu lai bang
    ket noi moi + backoff co jitter, de kiem soat tong thoi gian cho (`deadline`). Neu co bien
    EDGE_TTS_PROXY, chi rieng ket noi Edge di qua proxy nay."""
    import inspect

    params = inspect.signature(edge_tts_mod.Communicate.__init__).parameters
    kwargs = {"rate": rate, "pitch": pitch, **extra}
    proxy = edge_proxy()
    if proxy is not None:
        if proxy.lower().startswith(("socks4://", "socks5://", "socks5h://")):
            if "connector" in params:
                try:
                    from aiohttp_socks import ProxyConnector
                except ImportError as exc:
                    raise ValueError(
                        "EDGE_TTS_PROXY dùng giao thức SOCKS cần cài aiohttp-socks, "
                        "hoặc đổi sang cổng HTTP proxy (http://host:port)."
                    ) from exc
                kwargs["connector"] = ProxyConnector.from_url(proxy)
        elif "proxy" in params:
            kwargs["proxy"] = proxy
    if "connect_timeout" in params:
        kwargs["connect_timeout"] = 5
    if "receive_timeout" in params:
        kwargs["receive_timeout"] = 12
    if "max_retries" in params:
        kwargs["max_retries"] = 0
    return edge_tts_mod.Communicate(text, voice, **kwargs)


def _norm_alnum(text: str) -> str:
    return "".join(ch.lower() for ch in text if ch.isalnum())


def _align_sentence_boundaries(
    texts: list[str],
    bounds: list[tuple[float, float, str]],
) -> list[tuple[float, float]] | None:
    """Anh xa danh sach SentenceBoundary (offset_sec, dur_sec, text) tu Edge TTS
    ve dung tung cau dau vao. Tra ve None neu khong khop sach.
    """
    if not texts or not bounds:
        return None
    if len(bounds) == len(texts):
        return [(off, off + dur) for off, dur, _ in bounds]
    if len(bounds) < len(texts):
        return None

    spans: list[tuple[float, float]] = []
    b_idx = 0
    for txt in texts:
        target = _norm_alnum(txt)
        if b_idx >= len(bounds):
            return None
        start_sec = bounds[b_idx][0]
        end_sec = bounds[b_idx][0] + bounds[b_idx][1]
        acc = _norm_alnum(bounds[b_idx][2])
        b_idx += 1
        while b_idx < len(bounds) and len(acc) + 2 < len(target):
            acc += _norm_alnum(bounds[b_idx][2])
            end_sec = bounds[b_idx][0] + bounds[b_idx][1]
            b_idx += 1
        spans.append((start_sec, end_sec))

    if b_idx != len(bounds):
        # Con du boundary o cuoi -> nhap vao cau cuoi cung neu hop le
        last_start = spans[-1][0]
        last_end = bounds[-1][0] + bounds[-1][1]
        spans[-1] = (last_start, last_end)
    return spans


def _ensure_terminal_punct(text: str) -> str:
    cleaned = " ".join(text.split()).strip()
    if not cleaned:
        return ""
    # Khong ep dau cham (.) len menh de ket bang dau phay/hai cham de giu ngu dieu noi y
    if cleaned[-1] not in ".!?…,:;":
        return f"{cleaned}."
    return cleaned


class EdgeTTSSynthesizer:
    _handles_own_retries = True

    def __init__(
        self,
        language: str,
        voice: str | None = None,
        rate_percent: int = 0,
        pitch_hz: int = 0,
    ):
        raw_voice = edge_voice_for(voice, language)
        resolved_voice, eff_rate, eff_pitch, _, _ = resolve_voice_profile(
            raw_voice, rate_percent, pitch_hz
        )
        self._voice = resolved_voice
        self._eff_pitch_hz = eff_pitch
        self._eff_rate = eff_rate
        self._rate = _format_rate(eff_rate)
        self._pitch = _format_pitch(eff_pitch)
        # Moc thoi gian (`_now()`) ma lan thu lai khong duoc vuot qua; speech_synthesis dat khi
        # dang tham do Edge (chua co cau nao thanh cong) de khong treo job khi Microsoft sap.
        self.deadline: float | None = None

    def _wait_before_retry(self, base_seconds: float) -> bool:
        """Nghi truoc lan thu sau; False neu lan nghi do vuot `deadline` (dung thu lai)."""
        wait = jittered(base_seconds)
        if self.deadline is not None and _now() + wait >= self.deadline:
            return False
        _sleep(wait)
        return True

    def __enter__(self) -> "EdgeTTSSynthesizer":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    @property
    def sample_rate(self) -> int:
        return OUTPUT_SAMPLE_RATE

    def synthesize(self, text: str, output_path: Path) -> None:
        import asyncio

        import edge_tts

        output_path.parent.mkdir(parents=True, exist_ok=True)
        mp3_path = output_path.with_suffix(".mp3")

        # Microsoft dong WebSocket 1006 (ConnectionClosedBeforeAudio) / NoAudioReceived khi
        # backend giong vi-VN qua tai: moi lan thu la 1 ket noi moi, nghi theo EDGE_RETRY_DELAYS
        # (co jitter). Lan cuoi gui +0%/+0Hz roi bu cao do bang ffmpeg. Khong nhan doi retry o
        # tang ngoai (_handles_own_retries).
        attempts = len(EDGE_RETRY_DELAYS) + 1
        last_exc: Exception | None = None
        used_neutral = False
        for attempt in range(1, attempts + 1):
            final = attempt == attempts
            rate = "+0%" if final else self._rate
            pitch = "+0Hz" if final else self._pitch
            try:
                communicate = _edge_communicate(edge_tts, text, self._voice, rate=rate, pitch=pitch)
                with EDGE_GATE.slot():
                    asyncio.run(
                        asyncio.wait_for(
                            communicate.save(str(mp3_path)),
                            timeout=_EDGE_SINGLE_TIMEOUT_SEC,
                        )
                    )
                if not mp3_path.exists() or mp3_path.stat().st_size == 0:
                    raise RuntimeError("Edge TTS không trả về dữ liệu âm thanh.")
                last_exc = None
                used_neutral = final
                break
            except Exception as exc:
                last_exc = exc
                mp3_path.unlink(missing_ok=True)
                if isinstance(exc, ValueError):
                    break
                if final or not self._wait_before_retry(EDGE_RETRY_DELAYS[attempt - 1]):
                    break

        if last_exc is not None or not mp3_path.exists() or mp3_path.stat().st_size == 0:
            raise last_exc or RuntimeError("Edge TTS không trả về dữ liệu âm thanh.")

        try:
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(mp3_path),
                    "-ar",
                    str(OUTPUT_SAMPLE_RATE),
                    "-ac",
                    "1",
                    str(output_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            if used_neutral:
                adjust_neutral_voice(output_path, self._eff_rate, self._eff_pitch_hz)
        finally:
            mp3_path.unlink(missing_ok=True)

    def synthesize_batch(self, items: list[tuple[str, Path]], attempts: int = 2) -> bool:
        """Gop nhieu cau (toi da EDGE_BATCH_SIZE) vao 1 ket noi Edge TTS duy nhat
        kem SentenceBoundary, sau do cat chinh xac tung cau bang numpy.
        Giam so ket noi WebSocket va tang toc do long tieng. Tra ve True neu thanh cong.
        `attempts=1` khi dang tham do Edge: nhom loi thi doc tung cau ngay, khong cho them.
        """
        import asyncio

        import edge_tts
        import soundfile as sf

        if not items:
            return True
        if len(items) == 1:
            self.synthesize(items[0][0], items[0][1])
            return True

        prepared_texts = [_ensure_terminal_punct(t) for t, _ in items]
        joined = "\n".join(prepared_texts)

        async def _stream_once(
            rate: str, pitch: str
        ) -> tuple[bytes, list[tuple[float, float, str]]]:
            communicate = _edge_communicate(
                edge_tts,
                joined,
                self._voice,
                rate=rate,
                pitch=pitch,
                boundary="SentenceBoundary",
            )
            audio_buf = bytearray()
            bounds: list[tuple[float, float, str]] = []
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio_buf.extend(chunk["data"])
                elif chunk["type"] == "SentenceBoundary":
                    bounds.append(
                        (
                            chunk["offset"] / 1e7,
                            chunk["duration"] / 1e7,
                            str(chunk.get("text") or ""),
                        )
                    )
            return bytes(audio_buf), bounds

        audio_bytes = b""
        bounds: list[tuple[float, float, str]] = []
        attempts = max(1, attempts)
        for attempt in range(1, attempts + 1):
            neutral = attempt == attempts and attempts > 1
            rate = "+0%" if neutral else self._rate
            pitch = "+0Hz" if neutral else self._pitch
            try:
                with EDGE_GATE.slot():
                    audio_bytes, bounds = asyncio.run(
                        asyncio.wait_for(
                            _stream_once(rate, pitch),
                            timeout=_EDGE_BATCH_TIMEOUT_SEC,
                        )
                    )
                if audio_bytes and bounds:
                    break
            except Exception:
                audio_bytes = b""
                bounds = []
            if attempt == attempts or not self._wait_before_retry(EDGE_RETRY_DELAYS[0]):
                break

        if not audio_bytes:
            return False

        spans = _align_sentence_boundaries(prepared_texts, bounds)
        if spans is None or len(spans) != len(items):
            return False

        batch_dir = items[0][1].parent
        batch_dir.mkdir(parents=True, exist_ok=True)
        batch_mp3 = batch_dir / f"_edge_batch_{items[0][1].stem}.mp3"
        batch_wav = batch_dir / f"_edge_batch_{items[0][1].stem}.wav"
        try:
            batch_mp3.write_bytes(audio_bytes)
            cmd = [
                "ffmpeg",
                "-y",
                "-i",
                str(batch_mp3),
                "-ar",
                str(OUTPUT_SAMPLE_RATE),
                "-ac",
                "1",
                str(batch_wav),
            ]
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            full_wav, sr = sf.read(str(batch_wav), dtype="float32")
            total_len = len(full_wav)

            for (_, out_path), (start_sec, end_sec) in zip(items, spans, strict=True):
                # Them 35ms dau / 70ms cuoi de khong cat mat am cuoi; trim_clip_silence se cat gon
                s_idx = max(0, int((start_sec - 0.035) * sr))
                e_idx = min(total_len, int((end_sec + 0.070) * sr))
                if e_idx <= s_idx + 16:
                    return False
                out_path.parent.mkdir(parents=True, exist_ok=True)
                sf.write(str(out_path), full_wav[s_idx:e_idx], sr)
                if neutral:
                    adjust_neutral_voice(out_path, self._eff_rate, self._eff_pitch_hz)
            return True
        finally:
            batch_mp3.unlink(missing_ok=True)
            batch_wav.unlink(missing_ok=True)
