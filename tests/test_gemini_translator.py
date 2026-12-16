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
    assert '{"id": 0, "text": "hello"}' in prompt
    assert "exactly 2 objects" in prompt


def test_prompt_falls_back_to_raw_code_for_unknown_language():
    prompt = _build_prompt(["hej"], "sv", "vi")

    assert "from sv to Vietnamese" in prompt


def test_prompt_includes_isochronous_word_budgets_for_vietnamese_only():
    vi_prompt = _build_prompt(["line one", "line two"], "zh", "vi", segment_durations=[2.0, 4.0])
    en_prompt = _build_prompt(["line one", "line two"], "zh", "en", segment_durations=[2.0, 4.0])

    assert "Pacing:" in vi_prompt
    assert '{"id": 0, "text": "line one", "words": 8}' in vi_prompt
    assert '{"id": 1, "text": "line two", "words": 17}' in vi_prompt
    assert "natural punctuation" in vi_prompt
    assert "Pacing:" not in en_prompt and '"words"' not in en_prompt


def test_prompt_has_no_domain_examples_that_caused_hallucinations():
    prompt = _build_prompt(["meme line"], "zh", "vi", segment_durations=[2.0])
    for old in ("AI Agent", "AI以御", "họp pháp nhân", "cổ phiếu khái niệm", "Maya 300", "TSMC"):
        assert old not in prompt
    for old in ("HBM4", "Broadcom", "đế chip", "tech/finance"):
        assert old not in prompt
    # Nguyen tac cot loi van con: kich ban noi lien mach, khong bia thuat ngu, khong ngoac kep.
    assert "ONE continuous spoken script" in prompt
    assert "Never invent technical terms" in prompt
    assert "Never add bilingual notes" in prompt
    assert "tôi / chúng tôi / bạn / anh ấy" in prompt
    assert "bởi vì việc..." in prompt


def test_parse_batch_response_rejects_wrong_length():
    with pytest.raises(ValueError):
        _parse_batch_response(json.dumps(["mot"]), expected_count=2)


def test_parse_batch_response_rejects_non_array():
    with pytest.raises(ValueError):
        _parse_batch_response(json.dumps({"a": 1}), expected_count=1)


def test_parse_batch_response_matches_by_id():
    rows = [{"id": 1, "text": "hai"}, {"id": 0, "text": "một"}, {"id": 2, "text": "ba"}]
    assert _parse_batch_response(json.dumps(rows), 3) == ["một", "hai", "ba"]
    assert _parse_batch_response(json.dumps({"items": rows}), 3) == ["một", "hai", "ba"]
    duplicate = [{"id": 0, "text": "a"}, {"id": 0, "text": "b"}]
    with pytest.raises(ValueError):
        _parse_batch_response(json.dumps(duplicate), 2)  # gop/trung dong
    with pytest.raises(ValueError):
        _parse_batch_response(json.dumps(rows[:2]), 3)  # bo sot dong
    with pytest.raises(ValueError):
        _parse_batch_response(json.dumps([{"id": 5, "text": "x"}]), 1)  # id ngoai pham vi
    with pytest.raises(ValueError):
        _parse_batch_response('[{"id": 0, "text": "cắt ngang', 1)  # dau ra bi cat


def _items(prompt: str) -> list[dict]:
    return json.loads(prompt.split("Input lines (JSON array):\n", 1)[1])


def _echo(prompt: str) -> str:
    return json.dumps([{"id": it["id"], "text": f"vi:{it['text']}"} for it in _items(prompt)])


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
        call_sizes.append(len(_items(prompt)))
        return _echo(prompt)

    monkeypatch.setattr(translator, "_call_api", fake_call)

    segments = [
        SubtitleSegment(start=float(i), end=float(i + 1), text=f"line {i}")
        for i in range(BATCH_SIZE + 5)
    ]
    result = translator.translate(segments)

    assert call_sizes == [53, 52]  # 2 dot lon can bang, khong con 100 + 5
    assert len(result) == BATCH_SIZE + 5
    assert result[-1].text == f"vi:line {BATCH_SIZE + 4}"


def test_plan_batches_by_lines_and_characters(monkeypatch):
    monkeypatch.delenv("GEMINI_BATCH_SIZE", raising=False)
    monkeypatch.delenv("GEMINI_BATCH_CHARS", raising=False)
    sizes = lambda spans: [end - start for start, end in spans]  # noqa: E731
    assert sizes(gemini_module.plan_batches(["cau ngan"] * 95)) == [95]
    # Video 15-30 phut: vai dot lon can bang, khong chia nho 20 cau.
    assert sizes(gemini_module.plan_batches(["cau ngan"] * 250)) == [84, 84, 82]
    # Cau rat dai: gioi han 12000 ky tu/dot quyet dinh.
    assert sizes(gemini_module.plan_batches(["x" * 1000] * 30)) == [10, 10, 10]
    assert sizes(gemini_module.plan_batches(["x" * 20000, "ngan"])) == [1, 1]
    assert gemini_module.plan_batches([]) == []
    monkeypatch.setenv("GEMINI_BATCH_SIZE", "40")
    assert sizes(gemini_module.plan_batches(["cau ngan"] * 95)) == [32, 32, 31]
    monkeypatch.setenv("GEMINI_BATCH_SIZE", "khong-phai-so")
    assert sizes(gemini_module.plan_batches(["cau ngan"] * 95)) == [95]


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
        return _echo(prompt)

    monkeypatch.setattr(translator, "_call_api", fake_call)
    segments = [
        SubtitleSegment(start=float(i), end=float(i + 1), text=f"cau {i}")
        for i in range(BATCH_SIZE + 3)
    ]
    translator.translate(segments)

    assert len(seen_prompts) == 2  # 52 + 51 cau
    assert "Upcoming source lines" in seen_prompts[0]
    assert "  - cau 52" in seen_prompts[0]
    assert "Previously translated lines" in seen_prompts[1]
    assert "  - vi:cau 51" in seen_prompts[1]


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
    monkeypatch.delenv("GEMINI_BACKUP_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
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
    monkeypatch.setenv("GEMINI_BATCH_SIZE", "20")  # 43 cau -> 3 dot can bang 15/15/13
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
            on_progress=lambda done, total, engine, complete=False, **kw: events.append(
                (done, total, engine, complete, kw["batch"], kw["batches"])
            ),
        )

    with pytest.raises(RuntimeError, match="interrupt"):
        run()
    assert calls == [15, 15]
    assert len(run()) == 43 and calls == [15, 15, 15, 13]
    assert (15, 43, "bộ nhớ đệm", True, 1, 3) in events
    assert events[-1] == (43, 43, "NLLB offline", True, 3, 3)
    assert len(run()) == 43 and len(calls) == 4
    next(tmp_path.rglob("translated-002.json")).write_bytes(b"truncated")
    run()
    assert calls[4:] == [15]
    run("changed")
    assert calls[5:] == [15, 15, 13]


def test_switch_to_offline_keeps_completed_cloud_batches(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("GEMINI_BATCH_SIZE", "20")  # 65 cau -> 4 dot 17/17/17/14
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
    # Gemini loi lien tiep MAX_CONSECUTIVE_CLOUD_FAILURES dot (mat mang) moi bo han.
    assert translate_module.MAX_CONSECUTIVE_CLOUD_FAILURES == 2
    assert calls == [17, 17, 17]
    assert result[:17] == segments[:17] and result[-1].text == "nllb:Line 64"


def _gemini_failing_on(monkeypatch, bad_batches, error):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("GEMINI_BATCH_SIZE", "20")  # 65 cau -> 17/17/17/14, 45 cau -> 15 x 3
    monkeypatch.setattr(translate_module, "NLLBTranslator", _FakeNLLB)
    calls = []

    def translate(self, batch, **context):
        calls.append(batch[0].text)
        if len(calls) in bad_batches:
            raise error
        return [SubtitleSegment(s.start, s.end, f"gemini:{s.text}") for s in batch]

    monkeypatch.setattr(GeminiTranslator, "translate", translate)
    return calls


def test_one_failed_gemini_batch_falls_back_alone(monkeypatch, capsys):
    calls = _gemini_failing_on(
        monkeypatch,
        {2},
        gemini_module.GeminiError(
            "Gemini không dịch được sau 3 lần thử (HTTP 503: The model is overloaded)."
        ),
    )
    segments = [SubtitleSegment(i, i + 1, f"Line {i}") for i in range(65)]
    result = translate_module._translate_segments(segments, "en", "vi", "cpu")
    assert calls == ["Line 0", "Line 17", "Line 34", "Line 51"]  # dot sau van goi Gemini
    engines = [r.text.split(":")[0] for r in result]
    assert engines == ["gemini"] * 17 + ["nllb"] * 17 + ["gemini"] * 31
    log = capsys.readouterr().out
    assert "đợt 2/4 (câu 18-34)" in log and "HTTP 503: The model is overloaded" in log
    assert "Phần này dịch bằng NLLB" in log and "Đợt sau vẫn dịch bằng Gemini" in log


def test_fatal_gemini_error_stops_cloud_for_the_rest(monkeypatch, capsys):
    calls = _gemini_failing_on(
        monkeypatch,
        {2},
        gemini_module.GeminiError("Gemini không dịch được (HTTP 401).", fatal=True),
    )
    segments = [SubtitleSegment(i, i + 1, f"Line {i}") for i in range(65)]
    result = translate_module._translate_segments(segments, "en", "vi", "cpu")
    assert calls == ["Line 0", "Line 17"]
    assert result[16].text.startswith("gemini:") and result[-1].text == "nllb:Line 64"
    assert "Dừng gọi Gemini, các đợt còn lại dịch bằng NLLB." in capsys.readouterr().out


def test_fallback_batch_is_not_cached_and_retries_gemini_next_run(tmp_path, monkeypatch):
    from pipeline.application.stage_cache import StageCache

    calls = _gemini_failing_on(monkeypatch, {2}, TimeoutError())
    cache = StageCache(tmp_path, "job")
    segments = [SubtitleSegment(i, i + 1, f"Line {i}") for i in range(45)]

    def run():
        return translate_module._translate_segments(
            segments, "en", "vi", "cpu", cache=cache, identity="vi"
        )

    first = run()
    assert first[15].text == "nllb:Line 15" and len(calls) == 3
    # Dot 1 lay tu cache; dot 2 (da roi ve NLLB) dich lai bang Gemini; dot 3 dich lai vi
    # khoa cua no chua 2 cau cuoi dot 2 lam ngu canh, nay da doi.
    second = run()
    assert calls[3:] == ["Line 15", "Line 30"]
    assert all(r.text.startswith("gemini:") for r in second)


def _real_gemini(monkeypatch, reply):
    """GeminiTranslator that, chi gia lap _call_api; ghi lai so cau va timeout moi request."""
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    for name in ("GEMINI_BACKUP_API_KEY", "GEMINI_API_KEYS", "GEMINI_BATCH_SIZE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(gemini_module, "RETRY_BACKOFF_SECONDS", 0)
    monkeypatch.setattr(translate_module, "NLLBTranslator", _FakeNLLB)
    _FakeNLLB.created = 0
    calls: list[tuple[int, float]] = []

    def fake_call(self, prompt, **kw):
        items = _items(prompt)
        calls.append((len(items), self._timeout))
        return reply(len(calls), items, prompt)

    monkeypatch.setattr(GeminiTranslator, "_call_api", fake_call)
    return calls


def _rows(items):
    return json.dumps([{"id": it["id"], "text": f"vi:{it['text']}"} for it in items])


def test_ninety_five_line_video_needs_exactly_one_gemini_request(monkeypatch):
    calls = _real_gemini(monkeypatch, lambda n, items, prompt: _rows(items))
    segments = [SubtitleSegment(i, i + 1.5, f"Line {i}") for i in range(95)]
    result = translate_module._translate_segments(segments, "en", "vi", "cpu")
    assert len(calls) == 1 and calls[0][0] == 95
    assert calls[0][1] == gemini_module.request_timeout(95)  # 25 + 0.5 x 95 giay
    assert [r.text for r in result] == [f"vi:Line {i}" for i in range(95)]
    assert _FakeNLLB.created == 0


def test_long_video_uses_few_large_batches(monkeypatch):
    calls = _real_gemini(monkeypatch, lambda n, items, prompt: _rows(items))
    segments = [SubtitleSegment(i, i + 1, f"Line {i}") for i in range(250)]
    translate_module._translate_segments(segments, "en", "vi", "cpu")
    assert [size for size, _ in calls] == [84, 84, 82]  # truoc day: 13 request x 20 cau
    long_lines = [SubtitleSegment(i, i + 1, "x" * 1000) for i in range(30)]
    del calls[:]
    translate_module._translate_segments(long_lines, "en", "vi", "cpu")
    assert [size for size, _ in calls] == [10, 10, 10]  # gioi han 12000 ky tu/dot


def test_large_batch_with_wrong_line_count_is_split_and_stays_on_gemini(monkeypatch, capsys):
    def reply(n, items, prompt):
        if len(items) > 30:
            return _rows(items[:-1])  # Gemini gop/bo sot 1 dong o dot dai
        return _rows(items)

    calls = _real_gemini(monkeypatch, reply)
    segments = [SubtitleSegment(i, i + 1, f"Line {i}") for i in range(60)]
    result = translate_module._translate_segments(segments, "en", "vi", "cpu")
    assert [size for size, _ in calls] == [60, 30, 30]  # sai 1 lan la chia doi, khong goi lai 60
    assert [r.text for r in result] == [f"vi:Line {i}" for i in range(60)]
    assert _FakeNLLB.created == 0
    log = capsys.readouterr().out
    assert "Chia đôi 30 + 30 câu, dịch lại bằng Gemini" in log


def test_split_half_that_still_fails_alone_goes_to_nllb(monkeypatch):
    prompts = []

    def reply(n, items, prompt):
        prompts.append(prompt)
        if n == 1:
            return _rows(items)[:-40]  # dau ra bi cat giua chung
        if items[0]["text"] == "Line 30":
            raise _http_error(503, "The model is overloaded.")
        return _rows(items)

    calls = _real_gemini(monkeypatch, reply)
    segments = [SubtitleSegment(i, i + 1, f"Line {i}") for i in range(60)]
    events = []
    result = translate_module._translate_segments(
        segments,
        "en",
        "vi",
        "cpu",
        on_progress=lambda done, total, engine, complete=False, **kw: events.append(engine),
    )
    assert [size for size, _ in calls] == [60, 30, 30, 30, 30]  # nua sau: 3 lan thu het luot
    assert [r.text for r in result[:30]] == [f"vi:Line {i}" for i in range(30)]
    assert [r.text for r in result[30:]] == [f"nllb:Line {i}" for i in range(30, 60)]
    assert events[-1] == "Gemini + NLLB"
    # Nua sau nhan 2 cau cuoi da dich cua nua dau lam ngu canh.
    assert "  - vi:Line 29" in prompts[2]


def _http_error(code, message):
    import io
    import urllib.error

    body = json.dumps({"error": {"code": code, "message": message}}).encode()
    return urllib.error.HTTPError("https://example.test", code, "err", {}, io.BytesIO(body))


def test_generate_reports_http_detail_and_restarts_from_primary_model(monkeypatch):
    monkeypatch.delenv("GEMINI_BACKUP_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    monkeypatch.setattr(gemini_module, "RETRY_BACKOFF_SECONDS", 0)
    translator = _make_translator(monkeypatch)
    primary = translator._model
    models = []

    def overloaded(prompt):
        models.append(translator._model)
        raise _http_error(503, "The model is overloaded. Please try again later.")

    monkeypatch.setattr(translator, "_call_api", overloaded)
    with pytest.raises(gemini_module.GeminiError) as info:
        translator.translate([SubtitleSegment(0, 1, "hello")])
    assert "HTTP 503: The model is overloaded" in str(info.value)
    assert info.value.fatal is False and models[-1] != primary

    # Loi tam thoi cua yeu cau truoc khong lam yeu cau sau bat dau tu model du phong.
    seen = []

    def ok(prompt):
        seen.append(translator._model)
        return json.dumps(["xin chào"])

    monkeypatch.setattr(translator, "_call_api", ok)
    assert translator.translate([SubtitleSegment(0, 1, "hello")])[0].text == "xin chào"
    assert seen == [primary]


def test_generate_marks_fatal_when_every_key_is_rejected(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "primary-key")
    monkeypatch.setenv("GEMINI_BACKUP_API_KEY", "backup-key")
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    monkeypatch.setattr(gemini_module, "RETRY_BACKOFF_SECONDS", 0)
    translator = GeminiTranslator("en", "vi")
    keys = []

    def rejected(prompt):
        keys.append(translator._api_key)
        raise _http_error(400, "API key not valid. Please pass a valid API key.")

    monkeypatch.setattr(translator, "_call_api", rejected)
    with pytest.raises(gemini_module.GeminiError) as info:
        translator.translate([SubtitleSegment(0, 1, "hello")])
    assert keys == ["primary-key", "backup-key"] and info.value.fatal is True
    assert "API key not valid" in str(info.value) and "primary-key" not in str(info.value)
    with pytest.raises(gemini_module.GeminiError):  # khoa da hong khong bi goi lai
        translator.translate([SubtitleSegment(0, 1, "hello")])
    assert len(keys) == 2


def _quota_world(monkeypatch, exhausted):
    """2 khoa; `exhausted` = tap (khoa, model) dang het quota. Ghi lai moi request."""
    monkeypatch.setenv("GEMINI_API_KEY", "primary-key")
    monkeypatch.setenv("GEMINI_BACKUP_API_KEY", "backup-key")
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(gemini_module, "RETRY_BACKOFF_SECONDS", 0)
    calls: list[tuple[str, str]] = []

    def fake_call(self, prompt, response_schema=None, temperature=0.2):
        calls.append((self._api_key, self._model))
        if (self._api_key, self._model) in exhausted:
            raise _http_error(429, "You exceeded your current quota.")
        if response_schema == {"type": "STRING"}:
            return json.dumps("Đừng bỏ lỡ chiếc máy này!")
        return _echo(prompt)

    monkeypatch.setattr(GeminiTranslator, "_call_api", fake_call)
    return calls


def test_model_exhausted_on_every_key_is_skipped_by_later_batches_and_hook(monkeypatch, capsys):
    primary, fallback = "gemini-3-flash-preview", "gemini-2.5-flash"
    calls = _quota_world(monkeypatch, {("primary-key", primary), ("backup-key", primary)})
    lines = [SubtitleSegment(i, i + 1, f"line {i}") for i in range(3)]
    with GeminiTranslator("en", "vi") as translator:
        translator.translate(lines)
        assert calls == [
            ("primary-key", primary),
            ("backup-key", primary),
            ("primary-key", fallback),
        ]
        del calls[:]
        translator.translate(lines)  # dot 2: khong ton them 2 lan 429 o model chinh
        assert calls == [("primary-key", fallback)]
    del calls[:]
    hook = gemini_module.generate_verbal_hook(["line 0"], "vi", 12, window_sec=3.0)
    assert hook and calls == [("primary-key", fallback)]  # phien moi (write_hook) cung vay
    assert f"{primary} vừa hết quota (HTTP 429) trên mọi khóa" in capsys.readouterr().out
    # Het thoi gian nghi thi thu lai model chinh.
    gemini_module.reset_quota_cooldowns()
    assert gemini_module.iter_gemini_key_model_pairs(["primary-key"], primary)[0][1] == primary


def test_model_exhausted_on_one_key_still_used_on_the_other_key(monkeypatch):
    primary = "gemini-3-flash-preview"
    calls = _quota_world(monkeypatch, {("primary-key", primary)})
    lines = [SubtitleSegment(i, i + 1, f"line {i}") for i in range(3)]
    with GeminiTranslator("en", "vi") as translator:
        translator.translate(lines)
        assert calls == [("primary-key", primary), ("backup-key", primary)]
        del calls[:]
        translator.translate(lines)
    assert calls == [("backup-key", primary)]  # khoa con quota van dung model chinh
    del calls[:]
    with GeminiTranslator("en", "vi") as fresh:  # phien moi bat dau bang khoa chinh
        fresh.translate(lines)
    assert calls == [("backup-key", primary)]
    # Khoa chinh cung tu dung lai model chinh sau thoi gian nghi.
    gemini_module.mark_quota_exhausted("primary-key", primary, seconds=0.0)
    assert not gemini_module.quota_cooling("primary-key", primary)
