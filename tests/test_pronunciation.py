"""Test bang phat am TTS (application/pronunciation.py) - ham thuan, khong
can model TTS that. Xac nhan file mac dinh JSON co that + duoc doc dung.
"""

from pipeline.application.pronunciation import (
    apply_pronunciation,
    list_available_domains,
    load_default_pronunciation,
    load_domain_pronunciation,
    parse_pronunciation_overrides,
    resolve_pronunciation_glossary,
)


def test_load_default_pronunciation_has_sql_seed_entry_for_vietnamese():
    glossary = load_default_pronunciation("vi")

    assert glossary.get("SQL") == "ét quy eo"


def test_load_default_pronunciation_returns_empty_for_unknown_language():
    assert load_default_pronunciation("xx") == {}


def test_parse_pronunciation_overrides_skips_invalid_lines():
    text = "SQL = ét quy eo\nkhong co dau bang\n = rong\nAPI = ây pi ai"

    overrides = parse_pronunciation_overrides(text)

    assert overrides == {"SQL": "ét quy eo", "API": "ây pi ai"}


def test_resolve_merges_default_and_job_overrides():
    glossary = resolve_pronunciation_glossary("vi", "API = ây pi ai")

    assert glossary["sql"] == "ét quy eo"
    assert glossary["api"] == "ây pi ai"


def test_resolve_job_override_replaces_default_entry():
    glossary = resolve_pronunciation_glossary("vi", "SQL = ét quy lờ")

    assert glossary["sql"] == "ét quy lờ"


def test_apply_pronunciation_replaces_whole_word_case_insensitively():
    # Dung glossary co dinh (khong phai file JSON that) de test nay khong vo
    # khi nguoi dung tu bo sung tu moi vao pronunciation_glossary.json.
    glossary = {"sql": "ét quy eo"}

    result = apply_pronunciation("Học SQL và sql server rất vui", glossary)

    assert result == "Học ét quy eo và ét quy eo server rất vui"


def test_apply_pronunciation_does_not_touch_partial_word():
    glossary = {"ai": "trí tuệ nhân tạo"}

    result = apply_pronunciation("PAINT khong phai la AI", glossary)

    assert result == "PAINT khong phai la trí tuệ nhân tạo"


def test_resolve_merges_multiple_domains():
    glossary = resolve_pronunciation_glossary("vi", "", selected_domains=["medical", "finance"])

    assert glossary["covid"] == "cô vít"
    assert glossary["fed"] == "phét"


def test_does_not_corrupt_vietnamese_words_ai_ba_sa():
    glossary = resolve_pronunciation_glossary("vi", "", selected_domains=["it", "hardware"])
    sentence = "Ai cũng biết chia thành ba bước, cẩn trọng với ba quả mìn khi làm AI và BA."
    out = apply_pronunciation(sentence, glossary)

    assert "Ai cũng biết chia thành ba bước, cẩn trọng với ba quả mìn" in out
    assert "ây ai" in out
    assert "bi ây" in out
    assert "bi ây bước" not in out
    assert "ây ai cũng biết" not in out


def test_single_pass_prevents_chained_double_replacement():
    glossary = resolve_pronunciation_glossary("vi", "", selected_domains=["it", "hardware"])
    out = apply_pronunciation("Gọi API, CLI và IDE trong dự án AI.", glossary)

    assert "ây pi ai" in out
    assert "xi eo ai" in out
    assert "ai đi i" in out
    assert "ây pi ây ai" not in out
    assert "xi eo ây ai" not in out
    assert "ây ai đi i" not in out


def test_normalizes_semiconductor_units_and_chip_models():
    glossary = resolve_pronunciation_glossary("vi", "", selected_domains=["it", "hardware"])
    text = (
        "Chip ASIC 3nm, 14nm, H100, Trainium2, M31, 18 TB/s, NRE, Turnkey, Broadcom và 73, tỷ USD."
    )
    out = apply_pronunciation(text, glossary)

    assert "ây xích" in out
    assert "3 na nô mét" in out
    assert "14 na nô mét" in out
    assert "hát một trăm" in out
    assert "trây ni âm hai" in out
    assert "em ba mươi mốt" in out
    assert "18 tê ra bai trên giây" in out
    assert "en a i" in out
    assert "tơn ki" in out
    assert "brót com" in out
    assert "73 tỷ đô la Mỹ" in out


def test_all_registered_pronunciation_domains_are_valid_json():
    domains = list_available_domains()
    assert domains
    for meta in domains:
        entries = load_domain_pronunciation(meta["id"])
        assert isinstance(entries, dict) and entries, f"Domain '{meta['id']}' empty or unreadable"
        assert all(isinstance(k, str) and isinstance(v, str) for k, v in entries.items())
