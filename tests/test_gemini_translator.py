"""Test GeminiTranslator (mock _call_api, khong goi mang) + logic chon
engine/fallback trong application/translate.py."""

import json

import pytest

import pipeline.application.translation_workflow as translate_module
import pipeline.infrastructure.gemini_translator as gemini_module
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.gemini_translator import (
    BATCH_SIZE,
    GeminiTranslator,
    _build_prompt,
    _parse_batch_response,
)


def _make_translator(monkeypatch) -> GeminiTranslator:
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    return GeminiTranslator("en", "vi")


def test_init_without_api_key_raises(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_BACKUP_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)

    with pytest.raises(ValueError):
        GeminiTranslator("en", "vi")


def test_prompt_contains_language_names_and_lines():
    prompt = _build_prompt(["hello", "goodbye"], "en", "vi")

    assert "English" in prompt
    assert "Vietnamese" in prompt
    assert '"hello"' in prompt
    assert "exactly 2 elements" in prompt


def test_prompt_falls_back_to_raw_code_for_unknown_language():
    prompt = _build_prompt(["hej"], "sv", "vi")

    assert "from sv to Vietnamese" in prompt


def test_prompt_includes_isochronous_word_budgets_for_vietnamese_only():
    vi_prompt = _build_prompt(["line one", "line two"], "zh", "vi", segment_durations=[2.0, 4.0])
    en_prompt = _build_prompt(["line one", "line two"], "zh", "en", segment_durations=[2.0, 4.0])

    assert "Isochronous Dubbing Pacing Rule" in vi_prompt
    assert "#1:~8w (2.0s)" in vi_prompt
    assert "#2:~17w (4.0s)" in vi_prompt
    assert "natural Vietnamese punctuation" in vi_prompt
    assert "Isochronous Dubbing Pacing Rule" not in en_prompt


def test_parse_batch_response_rejects_wrong_length():
    with pytest.raises(ValueError):
        _parse_batch_response(json.dumps(["mot"]), expected_count=2)


def test_parse_batch_response_rejects_non_array():
    with pytest.raises(ValueError):
        _parse_batch_response(json.dumps({"a": 1}), expected_count=1)


def test_translate_maps_texts_and_keeps_timing(monkeypatch):
    translator = _make_translator(monkeypatch)
    monkeypatch.setattr(
        translator, "_call_api", lambda prompt: json.dumps(["xin chào", "tạm biệt"])
    )

    segments = [
        SubtitleSegment(start=0.0, end=1.0, text="hello", speaker="SPEAKER_00"),
        SubtitleSegment(start=1.0, end=2.0, text="goodbye", speaker=None),
    ]
    result = translator.translate(segments)

    assert [seg.text for seg in result] == ["xin chào", "tạm biệt"]
    assert (result[0].start, result[0].end, result[0].speaker) == (0.0, 1.0, "SPEAKER_00")


def test_translate_splits_into_batches(monkeypatch):
    translator = _make_translator(monkeypatch)
    call_sizes: list[int] = []

    def fake_call(prompt: str) -> str:
        lines = json.loads(prompt[prompt.index("\n[") + 1 :])
        call_sizes.append(len(lines))
        return json.dumps([f"vi:{line}" for line in lines])

    monkeypatch.setattr(translator, "_call_api", fake_call)

    segments = [
        SubtitleSegment(start=float(i), end=float(i + 1), text=f"line {i}")
        for i in range(BATCH_SIZE + 5)
    ]
    result = translator.translate(segments)

    assert call_sizes == [BATCH_SIZE, 5]
    assert len(result) == BATCH_SIZE + 5
    assert result[-1].text == f"vi:line {BATCH_SIZE + 4}"


def test_translate_retries_then_raises(monkeypatch):
    translator = _make_translator(monkeypatch)
    monkeypatch.setattr(gemini_module, "RETRY_BACKOFF_SECONDS", 0.0)
    attempts = {"count": 0}

    def failing_call(prompt: str) -> str:
        attempts["count"] += 1
        raise OSError("mat mang gia lap")

    monkeypatch.setattr(translator, "_call_api", failing_call)

    with pytest.raises(RuntimeError):
        translator.translate([SubtitleSegment(start=0.0, end=1.0, text="hello")])
    assert attempts["count"] == gemini_module.MAX_ATTEMPTS


def test_translate_rotates_to_backup_key_on_429(monkeypatch):
    import urllib.error

    monkeypatch.setenv("GEMINI_API_KEY", "primary-key")
    monkeypatch.setenv("GEMINI_BACKUP_API_KEY", "backup-key")
    monkeypatch.setattr(gemini_module, "RETRY_BACKOFF_SECONDS", 0.0)
    translator = GeminiTranslator("en", "vi")

    seen_keys: list[str] = []

    def fake_call(prompt: str) -> str:
        seen_keys.append(translator._api_key)
        if translator._api_key == "primary-key":
            raise urllib.error.HTTPError(
                url="https://example.test",
                code=429,
                msg="Too Many Requests",
                hdrs={},
                fp=None,
            )
        return json.dumps(["xin chào"])

    monkeypatch.setattr(translator, "_call_api", fake_call)
    result = translator.translate([SubtitleSegment(start=0.0, end=1.0, text="hello")])
    assert result[0].text == "xin chào"
    assert seen_keys == ["primary-key", "backup-key"]


def test_sliding_context_passes_previous_and_next_lines(monkeypatch):
    translator = _make_translator(monkeypatch)
    seen_prompts: list[str] = []

    def fake_call(prompt: str) -> str:
        seen_prompts.append(prompt)
        marker = "Input lines (JSON array):\n"
        lines = json.loads(prompt.split(marker, 1)[1])
        return json.dumps([f"vi:{line}" for line in lines])

    monkeypatch.setattr(translator, "_call_api", fake_call)
    segments = [
        SubtitleSegment(start=float(i), end=float(i + 1), text=f"cau {i}")
        for i in range(BATCH_SIZE + 3)
    ]
    translator.translate(segments)

    assert len(seen_prompts) == 2
    assert "Upcoming source lines" in seen_prompts[0]
    assert f"cau {BATCH_SIZE}" in seen_prompts[0]
    assert "Previously translated lines" in seen_prompts[1]
    assert f"vi:cau {BATCH_SIZE - 1}" in seen_prompts[1]


def test_find_unknown_foreign_terms_filters_vietnamese_and_known_terms():
    from pipeline.infrastructure.gemini_translator import _find_unknown_foreign_terms

    terms = _find_unknown_foreign_terms(
        ["Hôm nay chúng ta bàn về Cerebras, Tenstorrent và chip NVIDIA mới."],
        {"nvidia": "en vi đi a"},
    )
    assert "Cerebras" in terms
    assert "Tenstorrent" in terms
    assert "NVIDIA" not in terms
    assert "Hôm" not in terms


def test_find_unknown_foreign_terms_skips_vietnamese_proper_nouns_like_dai_loan():
    from pipeline.infrastructure.gemini_translator import _find_unknown_foreign_terms

    terms = _find_unknown_foreign_terms(
        [
            "Cổ phiếu Đài Loan, Việt Nam, Quảng Ninh, Cerebras và Broadcom đều tăng mạnh.",
        ],
        {},
    )
    assert "Loan" not in terms
    assert "Nam" not in terms
    assert "Ninh" not in terms
    assert "Cerebras" in terms
    assert "Broadcom" in terms


class _FakeNLLB:
    """Thay NLLBTranslator that (khong tai model) de test logic chon engine."""

    created = 0

    def __init__(self, source_language, target_language, device):
        _FakeNLLB.created += 1

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return None

    def translate(self, segments):
        return [
            SubtitleSegment(start=s.start, end=s.end, text=f"nllb:{s.text}", speaker=s.speaker)
            for s in segments
        ]


def test_translate_segments_uses_nllb_when_no_gemini_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(translate_module, "NLLBTranslator", _FakeNLLB)

    result = translate_module._translate_segments(
        [SubtitleSegment(start=0.0, end=1.0, text="hello")], "en", "vi", "cpu"
    )

    assert result[0].text == "nllb:hello"


def test_translate_segments_falls_back_to_nllb_when_gemini_fails(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(translate_module, "NLLBTranslator", _FakeNLLB)

    class BrokenGemini:
        def __init__(self, source_language, target_language):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def translate(self, segments):
            raise RuntimeError("quota het gia lap")

    monkeypatch.setattr(translate_module, "GeminiTranslator", BrokenGemini)

    result = translate_module._translate_segments(
        [SubtitleSegment(start=0.0, end=1.0, text="hello")], "en", "vi", "cpu"
    )

    assert result[0].text == "nllb:hello"


def test_translate_segments_uses_gemini_when_key_present(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(translate_module, "NLLBTranslator", _FakeNLLB)

    class WorkingGemini:
        def __init__(self, source_language, target_language):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def translate(self, segments):
            return [
                SubtitleSegment(start=s.start, end=s.end, text=f"gemini:{s.text}") for s in segments
            ]

    monkeypatch.setattr(translate_module, "GeminiTranslator", WorkingGemini)
    _FakeNLLB.created = 0

    result = translate_module._translate_segments(
        [SubtitleSegment(start=0.0, end=1.0, text="hello")], "en", "vi", "cpu"
    )

    assert result[0].text == "gemini:hello"
    assert _FakeNLLB.created == 0  # khong dung toi NLLB khi Gemini chay ngon


def test_timeout_chooses_different_model_and_caps_total_calls(monkeypatch):
    monkeypatch.setenv("GEMINI_BACKUP_API_KEY", "backup")
    monkeypatch.setattr(gemini_module, "RETRY_BACKOFF_SECONDS", 0)
    translator = _make_translator(monkeypatch)
    models = []

    def fail(prompt):
        models.append(translator._model)
        raise TimeoutError()

    monkeypatch.setattr(translator, "_call_api", fail)
    with pytest.raises(RuntimeError):
        translator.translate([SubtitleSegment(0, 1, "hello")])
    assert len(models) == gemini_module.MAX_ATTEMPTS
    assert models[0] != models[1]


def test_resume_after_partial_translation(tmp_path, monkeypatch):
    from pipeline.application.stage_cache import StageCache

    cache = StageCache(tmp_path, "job")
    monkeypatch.setattr(translate_module, "resolve_gemini_api_keys", lambda: [])
    calls = []

    class Local(_FakeNLLB):
        def translate(self, batch):
            calls.append(len(batch))
            if len(calls) == 2:
                raise RuntimeError("interrupt")
            return super().translate(batch)

    monkeypatch.setattr(translate_module, "NLLBTranslator", Local)
    segments = [SubtitleSegment(i, i + 1, f"Line {i}", "A") for i in range(43)]
    events = []

    def run(identity="vi"):
        return translate_module._translate_segments(
            segments,
            "en",
            "vi",
            "cpu",
            cache=cache,
            identity=identity,
            on_progress=lambda done, total, engine, complete=False: events.append(
                (done, total, engine, complete)
            ),
        )

    with pytest.raises(RuntimeError, match="interrupt"):
        run()
    assert calls == [20, 20]
    assert len(run()) == 43 and calls == [20, 20, 20, 3]
    assert (20, 43, "bộ nhớ đệm", True) in events and events[-1][:2] == (43, 43)
    assert len(run()) == 43 and len(calls) == 4
    next(tmp_path.rglob("translated-002.json")).write_bytes(b"truncated")
    run()
    assert calls[4:] == [20]
    run("changed")
    assert calls[5:] == [20, 20, 3]


def test_switch_to_offline_keeps_completed_cloud_batches(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    calls = []

    def translate(self, batch, **context):
        calls.append(len(batch))
        if len(calls) > 1:
            raise TimeoutError()
        return batch

    monkeypatch.setattr(GeminiTranslator, "translate", translate)
    monkeypatch.setattr(translate_module, "NLLBTranslator", _FakeNLLB)
    segments = [SubtitleSegment(i, i + 1, f"Line {i}") for i in range(65)]
    result = translate_module._translate_segments(segments, "en", "vi", "cpu")
    assert calls == [20, 20]
    assert result[:20] == segments[:20] and result[-1].text == "nllb:Line 64"
