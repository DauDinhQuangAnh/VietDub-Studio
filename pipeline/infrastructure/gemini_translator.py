"""Adapter dich theo NGU CANH bang Google Gemini (LLM) - nang cap chat luong
so voi NLLB (translator_nllb.py) von dich tung cau roi rac, khong nhan duoc
chi dan giong dieu. Gemini nhan ca loat cau cua cung 1 video trong 1 request
nen giu duoc ngu canh xuyen suot + giong van noi tu nhien (yeu cau "dich theo
ngu canh kieu VietDub" ghi nhan tu HANDOFF.md muc 6j, truoc do chua lam duoc
vi can LLM).

Goi REST API `generateContent` truc tiep qua urllib (stdlib) thay vi SDK
`google-genai` - tranh them dependency chi de POST 1 endpoint JSON (cung ly
do api/email_sender.py dung smtplib thay vi thu vien email ngoai).

CAN INTERNET + GEMINI_API_KEY (tao mien phi tai https://aistudio.google.com).
Neu thieu key hoac API loi, application/translate.py TU DONG fallback ve NLLB
local - tinh nang dich khong bao gio phu thuoc cung vao Gemini.
"""

import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from pipeline.domain.subtitle_types import SubtitleSegment

GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_GEMINI_MODEL = "gemini-3-flash-preview"
FALLBACK_GEMINI_MODELS = (
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
    "gemini-3.1-flash-lite-preview",
    "gemini-2.5-flash-lite",
)
# Dot dich lon: phan lon video TikTok/Shorts (<= ~100 cau, 6-7 phut) chi ton 1 request va giu
# tron ngu canh ca video. Gioi han ky tu dau vao giu dau ra JSON khong bi cat. Doi qua env
# GEMINI_BATCH_SIZE / GEMINI_BATCH_CHARS.
BATCH_SIZE = 100
BATCH_CHARS = 12000
# Dot lon hon nguong nay bi Gemini tra sai dinh dang/thieu dong thi chia doi ngay thay vi
# goi lai ca dot (xem translation_workflow).
SPLIT_MIN_LINES = 25
MAX_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 2.0
REQUEST_TIMEOUT_SECONDS = 25
# Dot 100 cau can sinh ~5-6 nghin token: noi rong thoi gian cho theo so cau.
TIMEOUT_PER_LINE_SECONDS = 0.5
ERROR_DETAIL_CHARS = 160
VI_WORDS_PER_SEC = 4.2
TRANSLATION_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {"id": {"type": "INTEGER"}, "text": {"type": "STRING"}},
        "required": ["id", "text"],
    },
}

# Ten ngon ngu day du cho prompt - LLM hieu ten tieng Anh chinh xac hon ma
# ISO 2 chu cai tran (vd. "vi" de nham voi ten bien). Ngon ngu nguon la ket
# qua auto-detect cua Whisper nen co the la BAT KY ma nao - ma la se dung
# nguyen ma trong prompt, Gemini van hieu duoc phan lon.
LANGUAGE_NAMES = {
    "vi": "Vietnamese",
    "en": "English",
    "zh": "Chinese (Simplified)",
    "ja": "Japanese",
    "ko": "Korean",
    "fr": "French",
    "es": "Spanish",
    "de": "German",
    "ru": "Russian",
    "it": "Italian",
    "pt": "Portuguese",
    "th": "Thai",
    "hi": "Hindi",
    "id": "Indonesian",
    "nl": "Dutch",
    "tr": "Turkish",
    "pl": "Polish",
    "ar": "Arabic",
    "uk": "Ukrainian",
}


def resolve_gemini_api_keys(primary_key: str | None = None) -> list[str]:
    """Tra ve danh sach Gemini API key theo thu tu uu tien (chinh -> du phong)
    de tu dong chuyen sang key backup khi key chinh cham quota 429/403/401.
    """
    candidates: list[str] = []
    if primary_key:
        candidates.append(primary_key.strip())
    for env_name in ("GEMINI_API_KEY", "GEMINI_BACKUP_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            candidates.append(val)
    extra = os.environ.get("GEMINI_API_KEYS", "").strip()
    if extra:
        for item in extra.split(","):
            if item.strip():
                candidates.append(item.strip())
    seen: set[str] = set()
    unique: list[str] = []
    for k in candidates:
        if k not in seen:
            seen.add(k)
            unique.append(k)
    return unique


class GeminiError(RuntimeError):
    """Gemini khong tra ket qua sau khi da thu het luot cua 1 yeu cau.

    `fatal=True`: moi khoa deu bi tu choi xac thuc hoac khong con model nao dung duoc ->
    goi tiep cung vo ich. Con lai la loi tam thoi/rieng le cua yeu cau nay.
    """

    def __init__(self, message: str, *, fatal: bool = False):
        super().__init__(message)
        self.fatal = fatal


class GeminiFormatError(GeminiError):
    """Dot lon bi tra sai dinh dang/lech so dong/bi cat: nen chia nho roi dich lai."""


def _env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.environ.get(name, "").strip() or default)
    except ValueError:
        value = default
    return min(high, max(low, value))


def batch_limits() -> tuple[int, int]:
    """(so cau toi da, so ky tu dau vao toi da) cua 1 dot dich Gemini."""
    return (
        _env_int("GEMINI_BATCH_SIZE", BATCH_SIZE, 1, 400),
        _env_int("GEMINI_BATCH_CHARS", BATCH_CHARS, 500, 60000),
    )


def _greedy_batches(texts: list[str], max_lines: int, max_chars: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = chars = 0
    for i, text in enumerate(texts):
        if i > start and (i - start >= max_lines or chars + len(text) > max_chars):
            spans.append((start, i))
            start, chars = i, 0
        chars += len(text)
    if start < len(texts):
        spans.append((start, len(texts)))
    return spans


def plan_batches(
    texts: list[str], max_lines: int | None = None, max_chars: int | None = None
) -> list[tuple[int, int]]:
    """Chia cac cau thanh dot lien tiep (start, end): moi dot <= max_lines cau va <= max_chars
    ky tu (1 cau dai hon gioi han van thanh 1 dot rieng). So dot la toi thieu, so cau giua
    cac dot duoc can bang de dot cuoi khong con lai vai cau thieu ngu canh."""
    default_lines, default_chars = batch_limits()
    max_lines = max_lines or default_lines
    max_chars = max_chars or default_chars
    spans = _greedy_batches(texts, max_lines, max_chars)
    if len(spans) > 1:
        even = _greedy_batches(texts, min(max_lines, -(-len(texts) // len(spans))), max_chars)
        if len(even) == len(spans):
            spans = even
    return spans


def request_timeout(lines: int) -> float:
    return REQUEST_TIMEOUT_SECONDS + TIMEOUT_PER_LINE_SECONDS * max(0, lines)


def _short(text: object, limit: int = ERROR_DETAIL_CHARS) -> str:
    cleaned = " ".join(str(text).split())
    if not cleaned and isinstance(text, BaseException):
        cleaned = type(text).__name__
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 3] + "..."


def _http_detail(exc: urllib.error.HTTPError) -> str:
    """Message rut gon tu than loi JSON cua Gemini (khong bao gio chua khoa API)."""
    try:
        body = exc.read().decode("utf-8", "replace")
    except Exception:
        return ""
    try:
        message = json.loads(body)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        message = body
    return _short(message) if str(message).strip() else ""


# Cap (khoa, model) vua tra HTTP 429 (het quota) duoc cho nghi trong tien trinh nay: dot dich
# sau, cau hook va phien am di thang sang cap con quota thay vi ton them 429 o model chinh.
# Chi cap bi 429 moi nghi: khoa khac chua 429 van dung model do binh thuong.
QUOTA_COOLDOWN_SECONDS = 600.0
_quota_until: dict[tuple[str, str], float] = {}
_quota_lock = threading.Lock()


def _key_id(key: str) -> str:
    # Khong giu khoa that lam khoa dict (tranh lo khi debug/in trang thai).
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def mark_quota_exhausted(key: str, model: str, seconds: float | None = None) -> None:
    """Ghi nhan cap (khoa, model) vua bi 429; nghi QUOTA_COOLDOWN_SECONDS."""
    until = time.monotonic() + (QUOTA_COOLDOWN_SECONDS if seconds is None else seconds)
    with _quota_lock:
        _quota_until[(_key_id(key), model)] = until


def quota_cooling(key: str, model: str) -> bool:
    with _quota_lock:
        until = _quota_until.get((_key_id(key), model))
        if until is None:
            return False
        if time.monotonic() >= until:
            del _quota_until[(_key_id(key), model)]
            return False
        return True


def reset_quota_cooldowns() -> None:
    with _quota_lock:
        _quota_until.clear()


def iter_gemini_key_model_pairs(
    keys: list[str], primary_model: str, fallback_models: tuple[str, ...] = FALLBACK_GEMINI_MODELS
) -> list[tuple[str, str]]:
    """Uu tien giu model chinh tren key du phong truoc khi ha sang model lite.

    Cap dang nghi vi 429 xuong cuoi danh sach (van giu thu tu con lai); neu moi cap deu dang
    nghi thi thu tu khong doi - van thu con hon bo Gemini."""
    models = [primary_model, *[m for m in fallback_models if m != primary_model]]
    pairs = [(k, m) for m in models for k in keys]
    return sorted(pairs, key=lambda pair: quota_cooling(*pair))


def _language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, code)


def _build_prompt(
    texts: list[str],
    source_language: str,
    target_language: str,
    prev_context: list[str] | None = None,
    next_context: list[str] | None = None,
    segment_durations: list[float] | None = None,
) -> str:
    vietnamese = target_language == "vi"
    items: list[dict] = []
    for i, text in enumerate(texts):
        item: dict = {"id": i, "text": text}
        if vietnamese and segment_durations and i < len(segment_durations):
            item["words"] = max(4, round(max(0.8, segment_durations[i]) * VI_WORDS_PER_SEC))
        items.append(item)
    context_block = ""
    if prev_context:
        prev_lines = "\n".join(f"  - {line}" for line in prev_context)
        context_block += (
            "\nPreviously translated lines (read-only context for a seamless flow, "
            f"do not include in the output):\n{prev_lines}\n"
        )
    if next_context:
        next_lines = "\n".join(f"  - {line}" for line in next_context)
        context_block += (
            "\nUpcoming source lines (read-only context for continuity, "
            f"do not include in the output):\n{next_lines}\n"
        )
    style_block = ""
    if vietnamese:
        style_block = (
            "- Sound like a real Vietnamese reviewer telling the story on camera: natural, "
            "engaging, short and punchy spoken Vietnamese. Avoid translationese and stiff "
            "word-for-word structures such as 'bởi vì việc...', 'tôi cảm thấy như tôi đang...', "
            "'đưa chúng ra', 'những cái mới hoàn toàn', and empty fillers such as 'thực sự mà "
            "nói', 'về cơ bản mà nói'.\n"
        )
        if segment_durations:
            style_block += (
                "- Pacing: each input item has a soft 'words' target (about 4.2 Vietnamese words "
                "per second of the original line). Stay close to it so the dub keeps the "
                "speaker's rhythm, but never drop facts, numbers or names to hit it.\n"
            )
    return (
        "You are a professional dubbing scriptwriter. Translate the subtitle lines of ONE "
        f"video from {_language_name(source_language)} to "
        f"{_language_name(target_language)}.\n"
        "The lines form ONE continuous spoken script (for example a tech review, an "
        "experiment, a DIY build or everyday life). Understand each line in the context of the "
        "whole script, then write it the way a native speaker would say it out loud.\n"
        "Style:\n"
        f"{style_block}"
        "- Keep the same forms of address and pronouns for each person throughout the video "
        "(for Vietnamese: tôi / chúng tôi / bạn / anh ấy...).\n"
        "- End every line with natural punctuation ('.', '?', '!', ','); no dangling words.\n"
        "Accuracy:\n"
        "- Keep every fact, number, unit, brand, product and meme name exactly as in the "
        "source. Convert number scales exactly (for example Chinese 万 = 10,000, 亿 = "
        "100,000,000).\n"
        "- Never invent technical terms, product names or claims that are not in the source. "
        "Only fix a word when it is an obvious speech-recognition error AND the correct word is "
        "clear from this script itself; otherwise translate what is there.\n"
        "- Keep well-known acronyms and brand names as written. Never add bilingual notes or "
        "parentheses: the text is read aloud by text-to-speech.\n"
        "Format:\n"
        "- One output item per input item, with the same 'id'. Never merge, split, add or "
        "drop lines.\n"
        f"{context_block}"
        f"Return ONLY a JSON array of exactly {len(texts)} objects "
        '{"id": <input id>, "text": "<translation>"} in the same order as the input.\n'
        f"Input lines (JSON array):\n{json.dumps(items, ensure_ascii=False)}"
    )


class GeminiTranslator:
    """Cung interface context-manager + `translate(segments)` voi
    NLLBTranslator de application/translate.py hoan doi 2 engine khong can
    biet khac biet ben trong. Khong co model local nao phai load/giai phong
    nen __enter__/__exit__ khong lam gi (giu de dung chung cau truc `with`).
    """

    def __init__(
        self,
        source_language: str,
        target_language: str,
        api_key: str | None = None,
        model: str | None = None,
    ):
        self._api_keys = resolve_gemini_api_keys(api_key)
        if not self._api_keys:
            raise ValueError("Chưa cấu hình GEMINI_API_KEY (xem .env.example)")
        self._api_key = self._api_keys[0]
        self._model = model or os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        self._primary_model = self._model
        # Chi loai vinh vien khoa bi tu choi xac thuc va model khong ton tai (404); loi tam
        # thoi cua 1 yeu cau khong anh huong diem bat dau cua yeu cau sau.
        self._dead_keys: set[str] = set()
        self._dead_models: set[str] = set()
        self._quota_notice = False
        self._source_language = source_language
        self._target_language = target_language
        self._timeout: float = REQUEST_TIMEOUT_SECONDS

    def __enter__(self) -> "GeminiTranslator":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def translate(
        self, segments: list[SubtitleSegment], *, previous=None, upcoming=None
    ) -> list[SubtitleSegment]:
        """Dich theo dot lon (`plan_batches`): video ngan chi ton 1 request. Dot lon hon
        SPLIT_MIN_LINES bi tra sai dinh dang thi nem GeminiFormatError ngay (khong goi lai ca
        dot) de nguoi goi chia doi."""
        translated: list[SubtitleSegment] = []
        for start, end in plan_batches([seg.text for seg in segments]):
            batch = segments[start:end]
            prev_ctx = [seg.text for seg in translated[-2:]] if translated else previous
            next_slice = segments[end : end + 2]
            next_ctx = [seg.text for seg in next_slice] if next_slice else upcoming
            batch_durs = [max(0.8, seg.end - seg.start) for seg in batch]
            texts = self._translate_batch(
                [seg.text for seg in batch],
                prev_context=prev_ctx,
                next_context=next_ctx,
                segment_durations=batch_durs,
            )
            translated.extend(
                SubtitleSegment(start=seg.start, end=seg.end, text=text, speaker=seg.speaker)
                for seg, text in zip(batch, texts, strict=True)
            )
        return translated

    def _translate_batch(
        self,
        texts: list[str],
        prev_context: list[str] | None = None,
        next_context: list[str] | None = None,
        segment_durations: list[float] | None = None,
    ) -> list[str]:
        prompt = _build_prompt(
            texts,
            self._source_language,
            self._target_language,
            prev_context=prev_context,
            next_context=next_context,
            segment_durations=segment_durations,
        )
        return self._generate(
            prompt,
            lambda raw: _parse_batch_response(raw, expected_count=len(texts)),
            timeout=request_timeout(len(texts)),
            split_on_format_error=len(texts) > SPLIT_MIN_LINES,
        )

    def write_hook(
        self,
        script_lines: list[str],
        max_words: int,
        *,
        window_sec: float,
        replace_line: str | None = None,
        teaser_lines: list[str] | None = None,
    ) -> str:
        """Viet 1 cau hook mo dau (0:00-0:03) trung thuc voi noi dung video."""
        prompt = _build_hook_prompt(
            script_lines,
            self._target_language,
            max_words,
            window_sec=window_sec,
            replace_line=replace_line,
            teaser_lines=teaser_lines,
        )
        return self._generate(
            prompt,
            lambda raw: _parse_hook_response(raw, max_words),
            response_schema={"type": "STRING"},
            temperature=HOOK_TEMPERATURE,
            action="viết câu hook",
        )

    def _generate(
        self,
        prompt: str,
        parse,
        *,
        response_schema: dict | None = None,
        temperature: float | None = None,
        action: str = "dịch",
        timeout: float | None = None,
        split_on_format_error: bool = False,
    ):
        # Budget applies to all keys and models together, including HTTP errors. Moi yeu cau
        # bat dau lai tu model chinh (khoa dang dung truoc), bo khoa/model da hong vinh vien.
        self._timeout = timeout or REQUEST_TIMEOUT_SECONDS
        keys = [self._api_key, *[k for k in self._api_keys if k != self._api_key]]
        pairs = [
            (k, m)
            for k, m in iter_gemini_key_model_pairs(keys, self._primary_model)
            if k not in self._dead_keys and m not in self._dead_models
        ]
        if (
            pairs
            and pairs[0][1] != self._primary_model
            and self._primary_model not in self._dead_models
            and not self._quota_notice
        ):
            self._quota_notice = True
            print(
                f"[translate] {self._primary_model} vừa hết quota (HTTP 429) trên mọi khóa, "
                f"dùng {pairs[0][1]} trong {QUOTA_COOLDOWN_SECONDS / 60:.0f} phút tới."
            )
        reason = "Không còn khóa hoặc model Gemini dùng được"
        attempt = 0
        extra = {}
        if response_schema is not None:
            extra["response_schema"] = response_schema
        if temperature is not None:
            extra["temperature"] = temperature
        while pairs and attempt < MAX_ATTEMPTS:
            attempt += 1
            self._api_key, self._model = pairs.pop(0)
            prefer_other_model = True
            try:
                raw = self._call_api(prompt, **extra)
                return parse(raw)
            except urllib.error.HTTPError as exc:
                detail = _http_detail(exc)
                reason = f"HTTP {exc.code}" + (f": {detail}" if detail else "")
                auth_rejected = exc.code in (401, 403) or (
                    exc.code == 400 and "api key" in detail.lower()
                )
                if auth_rejected or exc.code == 429:
                    prefer_other_model = False
                    if exc.code == 429:
                        mark_quota_exhausted(self._api_key, self._model)
                    if auth_rejected:
                        self._dead_keys.add(self._api_key)
                        pairs = [pair for pair in pairs if pair[0] != self._api_key]
                elif exc.code == 404:
                    self._dead_models.add(self._model)
                    pairs = [pair for pair in pairs if pair[1] != self._model]
                elif exc.code < 500 and exc.code != 408:
                    break
            except (TimeoutError, urllib.error.URLError, OSError) as exc:
                cause = getattr(exc, "reason", exc)
                reason = (
                    "Quá thời gian chờ"
                    if isinstance(cause, TimeoutError)
                    else f"Lỗi kết nối ({_short(cause)})"
                )
            except (KeyError, IndexError, ValueError, TypeError) as exc:
                reason = f"Phản hồi sai định dạng ({_short(exc)})"
                if split_on_format_error:
                    # Dot lon tra sai/thieu dong/bi cat: goi lai nguyen dot ton them request
                    # ma de sai tiep; chia doi de moi nua ngan va de khop hon.
                    raise GeminiFormatError(
                        f"Gemini {action} sai định dạng ({_short(exc)})."
                    ) from exc
            if prefer_other_model:
                pairs.sort(key=lambda pair: pair[1] == self._model)
            if pairs and attempt < MAX_ATTEMPTS:
                tag = "dự phòng" if pairs[0][0] != self._api_keys[0] else "chính"
                print(
                    f"[translate] {reason}. Thử {attempt + 1}/{MAX_ATTEMPTS} "
                    f"với {pairs[0][1]} (khóa {tag})."
                )
                time.sleep(RETRY_BACKOFF_SECONDS)
        usable_keys = [k for k in self._api_keys if k not in self._dead_keys]
        fatal = not usable_keys or all(
            m in self._dead_models
            for _, m in iter_gemini_key_model_pairs(usable_keys, self._primary_model)
        )
        raise GeminiError(
            f"Gemini không {action} được sau {attempt} lần thử ({reason}).", fatal=fatal
        )

    def _call_api(
        self, prompt: str, response_schema: dict | None = None, temperature: float = 0.2
    ) -> str:
        gen_config: dict[str, object] = {
            "response_mime_type": "application/json",
            "response_schema": response_schema or TRANSLATION_SCHEMA,
            "temperature": temperature,
        }
        if "gemini-3" in self._model.lower():
            gen_config["thinkingConfig"] = {"thinkingLevel": "minimal"}
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            # response_mime_type ep Gemini tra JSON thuan (khong boc ```json),
            # temperature thap de ban dich on dinh giua cac lan chay.
            "generationConfig": gen_config,
        }
        request = urllib.request.Request(
            GEMINI_API_URL.format(model=self._model),
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self._api_key},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self._timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return payload["candidates"][0]["content"]["parts"][0]["text"]


HOOK_TEMPERATURE = 0.7
HOOK_CONTEXT_LINES = 40
HOOK_CONTEXT_CHARS = 3500
HOOK_WORD_TOLERANCE = 2
# Tinh than cac hook thang lon cua kenh - chi la khuon, KHONG duoc chep nguyen van.
HOOK_PATTERNS_VI = (
    "Vì quá lười [làm việc gì đó]... [giải pháp có thật trong video]",
    "Đừng [làm việc quen thuộc] kiểu này nữa...",
    "Tưởng [điều ai cũng nghĩ], ai ngờ [điều video chứng minh]...",
)


def _build_hook_prompt(
    script_lines: list[str],
    target_language: str,
    max_words: int,
    *,
    window_sec: float,
    replace_line: str | None = None,
    teaser_lines: list[str] | None = None,
) -> str:
    lines: list[str] = []
    used = 0
    for line in script_lines[:HOOK_CONTEXT_LINES]:
        text = " ".join(str(line).split())
        if not text:
            continue
        used += len(text)
        if used > HOOK_CONTEXT_CHARS:
            break
        lines.append(f"  - {text}")
    script_block = "\n".join(lines) or "  - (không có lời thoại)"
    patterns = "\n".join(f"  * {p}" for p in HOOK_PATTERNS_VI)
    situation = ""
    if teaser_lines:
        focus = "\n".join(f"  - {' '.join(str(t).split())}" for t in teaser_lines[:6])
        situation += (
            "\nThe hook is read over a teaser clip that shows the finished result in action. "
            "What is said around that moment (READ-ONLY):\n"
            f"{focus}\n"
            "Make viewers want to keep watching to see how this result is achieved.\n"
        )
    if replace_line:
        situation += (
            "\nThe hook REPLACES the current first line of the dub (keep its core meaning, "
            f"but turn it into a hook): {' '.join(replace_line.split())}\n"
        )
    return (
        "You are a top TikTok hook copywriter for a Vietnamese tech/product review channel. "
        f"Write ONE opening hook line in {_language_name(target_language)} that a male voice "
        f"reads aloud in the first {window_sec:.1f} seconds (0:00-0:0{int(round(window_sec))}) "
        "of the video.\n"
        "Rules:\n"
        f"- At most {max_words} words (each Vietnamese syllable counts as one word), one short "
        "spoken sentence, so it is read completely inside that window at +8% speed.\n"
        "- Hit the viewer's pain point or curiosity in the very first words. Spirit of the "
        "channel's best hooks (templates only, NEVER copy them literally, and skip any template "
        f"that does not truthfully fit this video):\n{patterns}\n"
        "- 100% truthful to the transcript: only mention products, results, numbers and claims "
        "that the transcript explicitly contains. Never invent numbers, durations, prices, "
        "brands or outcomes. No fake urgency, no exaggerated superlatives.\n"
        "- Natural spoken Vietnamese, end with '...', '!' or '?'. No emojis, hashtags, quotes "
        "or bilingual parentheses because the line is read by TTS.\n"
        f"{situation}"
        f"\nVideo transcript, already translated (READ-ONLY context):\n{script_block}\n"
        "Return ONLY the hook line as a JSON string."
    )


def _parse_hook_response(raw: str, max_words: int) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned
        cleaned = cleaned.rsplit("```", 1)[0].strip()
    try:
        parsed = json.loads(cleaned)
    except ValueError:
        parsed = cleaned
    if isinstance(parsed, list):
        parsed = next((item for item in parsed if isinstance(item, str)), "")
    if not isinstance(parsed, str):
        raise ValueError("Câu hook sai định dạng.")
    text = " ".join(parsed.split()).strip(" \"'“”‘’")
    if not text:
        raise ValueError("Câu hook trống.")
    words = len(text.split())
    if words > max_words + HOOK_WORD_TOLERANCE:
        raise ValueError(f"Câu hook dài {words} từ, vượt giới hạn {max_words} từ.")
    return text


def generate_verbal_hook(
    script_lines: list[str],
    target_language: str,
    max_words: int,
    *,
    window_sec: float,
    replace_line: str | None = None,
    teaser_lines: list[str] | None = None,
) -> str | None:
    """Viet cau hook bang Gemini; None neu chua cau hinh khoa (nguoi goi giu cau goc)."""
    if not resolve_gemini_api_keys():
        print("[hook] Chưa có GEMINI_API_KEY, bỏ qua câu hook tự động.")
        return None
    with GeminiTranslator("auto", target_language) as translator:
        return translator.write_hook(
            script_lines,
            max_words,
            window_sec=window_sec,
            replace_line=replace_line,
            teaser_lines=teaser_lines,
        )


def _parse_batch_response(raw: str, expected_count: int) -> list[str]:
    """Doc ket qua dich. Dang chuan: [{"id": i, "text": "..."}], ghep theo id (du dung
    expected_count id khac nhau trong [0, n)). Van nhan {"items": [...]} va mang chuoi cu."""
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned
        if cleaned.endswith("```"):
            cleaned = cleaned.rsplit("```", 1)[0]
        cleaned = cleaned.strip()
    parsed = json.loads(cleaned)
    if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
        parsed = parsed["items"]
    if isinstance(parsed, list) and parsed and all(isinstance(item, dict) for item in parsed):
        by_id: dict[int, object] = {}
        for item in parsed:
            idx = item.get("id")
            if isinstance(idx, str) and idx.strip().isdigit():
                idx = int(idx)
            if type(idx) is not int or not 0 <= idx < expected_count or idx in by_id:
                raise ValueError(f"Gemini trả id câu sai hoặc trùng ({_short(idx)}).")
            by_id[idx] = item.get("text")
        if len(by_id) != expected_count:
            raise ValueError(f"Gemini trả về {len(by_id)} câu, cần đúng {expected_count}")
        parsed = [by_id[i] for i in range(expected_count)]
    if not isinstance(parsed, list) or len(parsed) != expected_count:
        raise ValueError(
            f"Gemini trả về {len(parsed) if isinstance(parsed, list) else 'không phải mảng'} "
            f"phần tử, cần đúng {expected_count}"
        )
    if not all(isinstance(item, str) and item.strip() for item in parsed):
        raise ValueError("Có câu dịch trống hoặc sai định dạng.")
    return parsed


# Danh sach tu tieng Viet pho bien khong dau/viet hoa dau cau can bo qua khi
# tim thuat ngu nuoc ngoai la de phien am dong.
_COMMON_VI_ASCII = frozenset(
    {
        "ai",
        "an",
        "anh",
        "ba",
        "bac",
        "ban",
        "bao",
        "bay",
        "ben",
        "bi",
        "binh",
        "bo",
        "cac",
        "cai",
        "can",
        "cao",
        "chi",
        "cho",
        "chu",
        "chung",
        "co",
        "con",
        "cong",
        "cua",
        "cung",
        "cuoi",
        "da",
        "dai",
        "dan",
        "dang",
        "dau",
        "day",
        "de",
        "dem",
        "den",
        "di",
        "do",
        "dong",
        "du",
        "dung",
        "gia",
        "giai",
        "gio",
        "giup",
        "gon",
        "ha",
        "hai",
        "han",
        "hang",
        "hay",
        "het",
        "hien",
        "ho",
        "hoa",
        "hom",
        "hon",
        "hung",
        "huy",
        "khanh",
        "khi",
        "kho",
        "khoa",
        "khong",
        "khu",
        "kim",
        "la",
        "lai",
        "lam",
        "lan",
        "len",
        "lien",
        "linh",
        "lo",
        "loan",
        "lon",
        "long",
        "luc",
        "ma",
        "mai",
        "man",
        "mang",
        "mat",
        "may",
        "minh",
        "mo",
        "moi",
        "mot",
        "mua",
        "muon",
        "my",
        "nam",
        "nay",
        "nen",
        "neu",
        "nga",
        "ngay",
        "nghe",
        "ngoc",
        "nguoi",
        "nha",
        "nhanh",
        "nhat",
        "nhieu",
        "nhu",
        "nhung",
        "noi",
        "nuoc",
        "ong",
        "phai",
        "phan",
        "phat",
        "phuc",
        "qua",
        "quan",
        "quang",
        "quoc",
        "ra",
        "rat",
        "roi",
        "sa",
        "sai",
        "san",
        "sang",
        "sau",
        "se",
        "so",
        "son",
        "su",
        "ta",
        "tai",
        "tam",
        "tang",
        "tat",
        "tay",
        "ten",
        "tham",
        "thanh",
        "thao",
        "thay",
        "the",
        "them",
        "theo",
        "thi",
        "thoi",
        "thu",
        "thuc",
        "tien",
        "tim",
        "tin",
        "tinh",
        "to",
        "toi",
        "tong",
        "tra",
        "tren",
        "trong",
        "truc",
        "trung",
        "tu",
        "tuan",
        "tung",
        "tuy",
        "va",
        "vai",
        "van",
        "vao",
        "ve",
        "vi",
        "viec",
        "viet",
        "voi",
        "vua",
        "xa",
        "xe",
        "xem",
        "xu",
    }
)

_PREV_WORD_RE = re.compile(r"([^\s.,;:!?()\[\]\"'—-]+)\s+$")

_FOREIGN_CANDIDATE_RE = re.compile(
    r"\b(?:[A-Z]{2,}[A-Z0-9-]*|[A-Z][a-z]+[A-Z][A-Za-z0-9-]*|[A-Za-z]{3,}(?:[A-Z0-9][A-Za-z0-9]*))\b"
    r"|\b[A-Z][a-z]{3,}\b"
)


def _find_unknown_foreign_terms(
    texts: list[str],
    existing_glossary: dict[str, str],
) -> list[str]:
    """Quet nhanh cac ten rieng/thuat ngu nuoc ngoai (ASCII) chua co trong
    tu dien phat am tinh de chi nho LLM phien am dung nhung tu con thieu.
    """
    known = {k.lower() for k in existing_glossary}
    found: list[str] = []
    seen: set[str] = set()
    for text in texts:
        for match in _FOREIGN_CANDIDATE_RE.finditer(text):
            tok = match.group(0)
            low = tok.lower()
            if low in known or low in _COMMON_VI_ASCII or low in seen:
                continue
            # Bo qua tu bat dau cau tieng Viet binh thuong (chi 1 chu hoa dau + chi ASCII thuong
            # nhung khong co chu hoa giua tu va khong co so/ky tu dac biet ngoai lai nhu w, f, j, z)
            has_foreign_letter = any(ch in "wfjz" for ch in low)
            is_acronym_or_camel = (
                tok.isupper() or any(c.isupper() for c in tok[1:]) or any(c.isdigit() for c in tok)
            )
            at_sentence_start = match.start() == 0 or text[
                max(0, match.start() - 2) : match.start()
            ].strip().endswith((".", "!", "?", ":"))
            prev_match = _PREV_WORD_RE.search(text[: match.start()])
            prev_word = prev_match.group(1) if prev_match else ""
            after_vi_proper_word = (
                bool(prev_word)
                and prev_word[0].isupper()
                and any(ord(ch) > 127 for ch in prev_word)
            )
            if (
                not is_acronym_or_camel
                and not has_foreign_letter
                and (at_sentence_start or after_vi_proper_word)
            ):
                continue
            seen.add(low)
            found.append(tok)
            if len(found) >= 30:
                return found
    return found


def extract_dynamic_pronunciations(
    texts: list[str],
    existing_glossary: dict[str, str],
    target_language: str = "vi",
) -> dict[str, str]:
    """Tu dong trích xuat phien am tieng Viet cho cac ten rieng / hang cong nghe
    / ma chip moi chua co trong tu dien tinh (chi dung cho TTS, khong doi phu de).
    Tra ve {} an toan neu khong co tu moi hoac API ban.
    """
    if target_language != "vi" or not texts:
        return {}
    api_keys = resolve_gemini_api_keys()
    if not api_keys:
        return {}

    candidates = _find_unknown_foreign_terms(texts, existing_glossary)
    if not candidates:
        return {}

    prompt = (
        "You are a Vietnamese TTS pronunciation specialist.\n"
        "Given the following list of foreign brand names, technical acronyms, or chip names "
        "from a Vietnamese tech/finance video, return ONLY a JSON object mapping each foreign "
        "term that needs phonetic guidance to its natural Vietnamese spoken pronunciation "
        "(lowercase Vietnamese syllables separated by spaces, e.g. "
        '{"Cerebras": "xe rê brát", "Jensen": "gen xen", "Groq": "gróc"}).\n'
        "Skip any item that is actually a normal Vietnamese word or already pronounced naturally "
        "by Vietnamese TTS.\n"
        f"Terms: {json.dumps(candidates, ensure_ascii=False)}"
    )
    primary_model = os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"response_mime_type": "application/json", "temperature": 0.1},
    }
    encoded = json.dumps(body).encode("utf-8")

    for key, cand_model in iter_gemini_key_model_pairs(api_keys, primary_model)[:2]:
        req = urllib.request.Request(
            GEMINI_API_URL.format(model=cand_model),
            data=encoded,
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            raw = payload["candidates"][0]["content"]["parts"][0]["text"].strip()
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return {
                    str(k).strip().lower(): str(v).strip()
                    for k, v in parsed.items()
                    if str(k).strip() and str(v).strip()
                }
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                mark_quota_exhausted(key, cand_model)
            continue
        except Exception:
            continue
    return {}
