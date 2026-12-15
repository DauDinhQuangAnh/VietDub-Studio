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

import json
import os
import re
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
# So cau moi request: du lon de giu ngu canh + du nho de khong bi cat/loi JSON
BATCH_SIZE = 20
MAX_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 2.0
REQUEST_TIMEOUT_SECONDS = 25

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


def iter_gemini_key_model_pairs(
    keys: list[str], primary_model: str, fallback_models: tuple[str, ...] = FALLBACK_GEMINI_MODELS
) -> list[tuple[str, str]]:
    """Uu tien giu model chinh tren key du phong truoc khi ha sang model lite."""
    models = [primary_model, *[m for m in fallback_models if m != primary_model]]
    return [(k, m) for m in models for k in keys]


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
    lines_json = json.dumps(texts, ensure_ascii=False)
    context_block = ""
    if prev_context:
        prev_lines = "\n".join(f"  - {line}" for line in prev_context)
        context_block += (
            "\nPreviously translated lines (READ-ONLY context for seamless flow, "
            f"DO NOT include in output):\n{prev_lines}\n"
        )
    if next_context:
        next_lines = "\n".join(f"  - {line}" for line in next_context)
        context_block += (
            "\nUpcoming source lines (READ-ONLY context for continuity, "
            f"DO NOT include in output):\n{next_lines}\n"
        )
    timing_block = ""
    if segment_durations and target_language == "vi":
        budgets = [
            f"#{i + 1}:~{max(4, round(max(0.8, dur) * 4.2))}w ({max(0.8, dur):.1f}s)"
            for i, dur in enumerate(segment_durations)
        ]
        timing_block = (
            "\nIsochronous Dubbing Pacing Rule:\n"
            "- Use the spoken word budgets (~4.2 Vietnamese words/sec) as a soft pacing guide "
            "so the dub matches the original speaker's rhythm naturally without rushing or "
            "over-compressing.\n"
            "- NEVER drop key facts, numbers, or proper nouns (e.g. 'Đài Loan', 'Mỹ', 'NVIDIA', "
            "'TSMC') to hit a word count, and ALWAYS include natural Vietnamese punctuation "
            "('.', '?', '!', ',') in every line for expressive TTS phrasing.\n"
            f"- Soft word targets: {', '.join(budgets)}\n"
        )
    return (
        "You are an elite Vietnamese tech/finance video scriptwriter and dubbing translator. "
        f"Translate the following subtitle lines from {_language_name(source_language)} to "
        f"{_language_name(target_language)}.\n"
        "Storytelling & Continuity Rules:\n"
        "- The lines form ONE continuous spoken script. Keep narrative momentum, smooth "
        "transitions, consistent pronouns, and engaging YouTube/TikTok tech-reviewer tone.\n"
        "- Make every line punchy, natural spoken Vietnamese (cut stiff filler words like "
        "'thực sự mà nói', 'về cơ bản mà nói', 'có thể nói rằng') and AVOID stiff Chinese "
        "word-for-word calques (e.g., use 'mô hình ngôn ngữ lớn' or 'LLM' instead of "
        "'mô hình lớn', 'tệp tin' or 'file' naturally, 'buổi công bố kết quả kinh doanh' instead "
        "of 'họp pháp nhân', 'cổ phiếu nhóm ngành' instead of 'cổ phiếu khái niệm', 'nút thắt cổ "
        "chai' instead of 'cuộc đua nghẽn xe', 'chao đảo mạnh' instead of 'chao đảo động đất', "
        "'kỷ nguyên AI' instead of 'kỷ đại AI').\n"
        "- Preserve Chinese currency/number scale accurately (e.g., '两万' in Chinese = '20 nghìn "
        "tệ' or '2 vạn tệ', NEVER mistranslate as '20 triệu').\n"
        "- Repair obvious ASR homophone/transcription errors from context (e.g. 'AI以御' -> "
        "'AI Agent', 'CodaX' -> 'Codex', '揮達/英偉達' -> 'NVIDIA', '集體電路/機體電路' -> "
        "'mạch tích hợp', '六成' -> '60%', '好了/總之' -> 'Tóm lại', 'Maya 300' -> 'Maia 300', "
        "fix stray commas in numbers like '73, tỷ' -> '73 tỷ').\n"
        "- End each complete spoken sentence with proper terminal punctuation ('.', '?', '!'); "
        "do NOT leave unnecessary trailing commas or dangling words at the end of a segment.\n"
        "- For AI & semiconductor terms, use crisp domain terminology ('tính toán đa dụng', "
        "'đế chip tính toán', 'mạch tích hợp chuyên dụng', 'tiến trình 3nm'). NEVER add bilingual "
        "parentheticals like 'X (English Term)' because the text will be read aloud by TTS. Keep "
        "universally used acronyms & brand names (AI, ASIC, GPU, CPU, TPU, API, LLM, HBM4, TSMC, "
        "NVIDIA, Broadcom, Marvell, MediaTek, NRE, Turnkey, Silicon IP) clean and intact.\n"
        "- Do not merge, split, add or drop lines.\n"
        f"{context_block}"
        f"{timing_block}"
        "Return ONLY a JSON array of translated strings with exactly "
        f"{len(texts)} elements, in the same order as the input.\n"
        f"Input lines (JSON array):\n{lines_json}"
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
        self._source_language = source_language
        self._target_language = target_language

    def __enter__(self) -> "GeminiTranslator":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def translate(
        self, segments: list[SubtitleSegment], *, previous=None, upcoming=None
    ) -> list[SubtitleSegment]:
        translated: list[SubtitleSegment] = []
        for offset in range(0, len(segments), BATCH_SIZE):
            batch = segments[offset : offset + BATCH_SIZE]
            prev_ctx = [seg.text for seg in translated[-2:]] if translated else previous
            next_slice = segments[offset + BATCH_SIZE : offset + BATCH_SIZE + 2]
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
        # Budget applies to all keys and models together, including HTTP errors.
        keys = [self._api_key, *[k for k in self._api_keys if k != self._api_key]]
        pairs = iter_gemini_key_model_pairs(keys, self._model)
        reason = "Phản hồi không hợp lệ"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._api_key, self._model = pairs.pop(0)
            prefer_other_model = True
            try:
                raw = self._call_api(prompt)
                return _parse_batch_response(raw, expected_count=len(texts))
            except urllib.error.HTTPError as exc:
                reason = f"HTTP {exc.code}"
                if exc.code in (401, 403, 429):
                    prefer_other_model = False
                    if exc.code in (401, 403):
                        pairs = [pair for pair in pairs if pair[0] != self._api_key]
                elif exc.code == 404:
                    pairs = [pair for pair in pairs if pair[1] != self._model]
                elif exc.code < 500 and exc.code != 408:
                    break
            except (TimeoutError, urllib.error.URLError, OSError) as exc:
                reason = (
                    "Quá thời gian chờ"
                    if isinstance(getattr(exc, "reason", exc), TimeoutError)
                    else "Lỗi kết nối"
                )
            except (KeyError, IndexError, ValueError, TypeError):
                reason = "Phản hồi sai định dạng"
            if prefer_other_model:
                pairs.sort(key=lambda pair: pair[1] == self._model)
            if not pairs:
                break
            if attempt < MAX_ATTEMPTS:
                tag = "dự phòng" if pairs[0][0] != self._api_keys[0] else "chính"
                print(
                    f"[translate] {reason}. Thử {attempt + 1}/{MAX_ATTEMPTS} "
                    f"với {pairs[0][1]} (khóa {tag})."
                )
                time.sleep(RETRY_BACKOFF_SECONDS)
        raise RuntimeError(f"Gemini không dịch được sau {attempt} lần thử ({reason}).")

    def _call_api(self, prompt: str) -> str:
        gen_config: dict[str, object] = {
            "response_mime_type": "application/json",
            "response_schema": {"type": "ARRAY", "items": {"type": "STRING"}},
            "temperature": 0.2,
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
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return payload["candidates"][0]["content"]["parts"][0]["text"]


def _parse_batch_response(raw: str, expected_count: int) -> list[str]:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned
        if cleaned.endswith("```"):
            cleaned = cleaned.rsplit("```", 1)[0]
        cleaned = cleaned.strip()
    parsed = json.loads(cleaned)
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
        except Exception:
            continue
    return {}
