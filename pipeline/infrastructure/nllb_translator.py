"""Offline NLLB-200 translation through the worker's CTranslate2 CPU runtime."""

from dataclasses import replace

from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.nllb_model import prepare_model

# NLLB dung ma ngon ngu rieng (vd. "vie_Latn" cho tieng Viet), khac voi ma ISO
# 639-1 ngan gon dung o cac buoc khac cua pipeline (vd. "vi").
NLLB_LANGUAGE_CODES = {
    "vi": "vie_Latn",
    "en": "eng_Latn",
    "zh": "zho_Hans",
    "ja": "jpn_Jpan",
    "ko": "kor_Hang",
    "fr": "fra_Latn",
    "es": "spa_Latn",
    # Them cac ngon ngu NGUON pho bien ma Faster-Whisper hay auto-detect
    # (xem transcriber_faster_whisper.py + pipeline.py) - video upload co the
    # o bat ky ngon ngu nao trong so nay, KHONG chi 7 ngon ngu o tren (von
    # chi la danh sach ngon ngu DICH/long tieng, xem SUPPORTED_LANGUAGES).
    "de": "deu_Latn",
    "ru": "rus_Cyrl",
    "it": "ita_Latn",
    "pt": "por_Latn",
    "th": "tha_Thai",
    "hi": "hin_Deva",
    "id": "ind_Latn",
    "nl": "nld_Latn",
    "tr": "tur_Latn",
    "pl": "pol_Latn",
    "ar": "arb_Arab",
    "uk": "ukr_Cyrl",
}

# Danh sach ngon ngu DICH/long tieng dung chung cho ca Upload va Editor page -
# CO DINH (khong con derive tu NLLB_LANGUAGE_CODES.keys() nhu truoc, vi dict
# do gio la danh sach ngon ngu NGUON rong hon nhieu). Phai khop dung voi
# VOICE_OPTIONS trong infrastructure/tts_edge.py - day la gioi han thuc su
# (edge-tts chi co giong doc cho tung ay ngon ngu).
SUPPORTED_LANGUAGES = ["vi", "en", "zh", "ja", "ko", "fr", "es"]


class NLLBTranslator:
    """Use int8 CPU weights so offline translation does not occupy the GPU."""

    def __init__(self, source_language: str, target_language: str, device: str = "cpu"):
        for language in (source_language, target_language):
            if language not in NLLB_LANGUAGE_CODES:
                raise ValueError(f"NLLB chưa hỗ trợ ngôn ngữ {language}.")
        self.source = NLLB_LANGUAGE_CODES[source_language]
        self.target = NLLB_LANGUAGE_CODES[target_language]
        self.model = None
        self.tokenizer = None

    def __enter__(self):
        import ctranslate2
        from tokenizers import Tokenizer

        root = prepare_model()
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.model = ctranslate2.Translator(
            str(root), device="cpu", compute_type="int8", intra_threads=4, inter_threads=1
        )
        return self

    def __exit__(self, *args):
        self.model = None
        self.tokenizer = None

    def translate(self, segments: list[SubtitleSegment]) -> list[SubtitleSegment]:
        if not segments or self.source == self.target:
            return list(segments)
        inputs = [
            [self.source, *self.tokenizer.encode(seg.text, add_special_tokens=False).tokens, "</s>"]
            for seg in segments
        ]
        if any(len(tokens) > 1024 for tokens in inputs):
            raise ValueError("Câu quá dài cho NLLB. Hãy tách thành các câu ngắn hơn.")
        outputs = self.model.translate_batch(
            inputs,
            target_prefix=[[self.target] for _ in segments],
            beam_size=3,
            max_batch_size=8,
            max_input_length=1024,
            max_decoding_length=512,
        )
        results = []
        for segment, result in zip(segments, outputs, strict=True):
            tokens = result.hypotheses[0]
            ids = [self.tokenizer.token_to_id(t) for t in tokens if t != self.target]
            text = self.tokenizer.decode(ids, skip_special_tokens=True).strip()
            if not text:
                raise ValueError("NLLB trả về câu trống.")
            results.append(replace(segment, text=text))
        return results
