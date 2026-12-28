"""Tests for TikTok AI caption generation, exact 5-hashtag enforcement, and StageCache fallback."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

from api.routers.tiktok_routes import caption_text
from pipeline.infrastructure import tiktok_publisher as tp
from pipeline.infrastructure.tiktok_safety import (
    assess_tiktok_safety,
    is_policy_blocked_hashtag,
)
from tests.test_api_routes import _finish
from tests.test_api_routes import client as client


def _tags(caption: str) -> list[str]:
    return re.findall(r"#[^\s#]+", caption)


def test_enforce_rules_caps_dedupes_and_filters_banned_tags():
    raw = (
        '```text\nCaption: "Phân tích lỗ hổng bảo mật chìa khóa xe cực hay 🚗"\n'
        "#fyp #viral #CoBacBip #ThuThuatCasino #GianLan #TromXe #MarkRober "
        "#BaoMatXe #baomatxe #BảoMậtXe #AnNinhMang #CongNghe #KhoaHocThuVi #ExtraTag\n```"
    )
    out = tp._enforce_tiktok_caption_rules(
        raw,
        fallback_title="I Outsmarted Pro Car Thieves (Phần 1)",
        default_tags=tp._STYLE_DESCRIPTIONS["general"][1],
    )
    tags = _tags(out)
    assert len(tags) == 5
    assert tags == ["#MarkRober", "#BaoMatXe", "#AnNinhMang", "#CongNghe", "#KhoaHocThuVi"]
    assert out.startswith("[Phần 1] Phân tích lỗ hổng bảo mật chìa khóa xe cực hay 🚗")
    assert "```" not in out
    assert "Caption:" not in out


def test_policy_safety_blocks_gambling_tags_softens_body_and_warns():
    for bad in ("#CoBacBip", "#ThuThuatCasino", "#GianLan", "#TromXe", "#HackXe", "#ThuocNo"):
        assert is_policy_blocked_hashtag(bad) is True
    for ok in ("#MarkRober", "#KhoaHocThuVi", "#CongNghe", "#BietThemMotDieu", "#LearnOnTikTok"):
        assert is_policy_blocked_hashtag(ok) is False

    risky_raw = (
        "[Phần 2] Sòng bạc này có chiêu cờ bạc bịp và chế chip giả cực tinh vi 🎲🎰\n"
        "#MarkRober #CoBacBip #GianLan #KhamPha #KienThucThuVi"
    )
    safe_caption = tp._enforce_tiktok_caption_rules(
        risky_raw,
        fallback_title="Last Cheater Standing Wins $10,000 (Phần 2)",
        default_tags=tp._STYLE_DESCRIPTIONS["general"][1],
    )
    tags = _tags(safe_caption)
    assert len(tags) == 5
    assert "#CoBacBip" not in safe_caption
    assert "#GianLan" not in safe_caption
    assert "🎲" not in safe_caption and "🎰" not in safe_caption
    assert "cờ bạc bịp" not in safe_caption.lower()
    assert "sòng bạc" not in safe_caption.lower()

    # Even when caption is sanitized, source video topic still raises a caution warning
    report = assess_tiktok_safety(
        caption=safe_caption,
        title="Last Cheater Standing Wins $10,000 (Phần 2)",
        transcript="Quy định duy nhất của sòng bạc này là gian lận bằng xúc xắc.",
    )
    assert report["level"] == "caution"
    assert any(w["code"] == "gambling_fraud" for w in report["warnings"])

    # Unsanitized risky caption triggers high_risk
    high = assess_tiktok_safety(caption="Chiêu cờ bạc bịp cực đỉnh #CoBacBip")
    assert high["level"] == "high_risk"
    assert any(w["code"] == "blocked_hashtag" for w in high["warnings"])


def test_enforce_rules_pads_to_exact_five_when_fewer_given():
    out = tp._enforce_tiktok_caption_rules(
        "Thử nghiệm cực đỉnh! #MarkRober #RobotPiano",
        fallback_title="Robot Piano",
        default_tags=tp._STYLE_DESCRIPTIONS["tech"][1],
    )
    tags = _tags(out)
    assert len(tags) == 5
    assert tags[:2] == ["#MarkRober", "#RobotPiano"]
    assert len({t.lower() for t in tags}) == 5


def test_sample_transcript_includes_head_middle_and_tail_for_long_video():
    head = "OPENING_HOOK " + ("a " * 2500)
    mid = ("b " * 1250) + "MIDDLE_TWIST " + ("b " * 1250)
    tail = ("c " * 2500) + " ENDING_PAYOFF"
    sampled = tp._sample_transcript_for_caption(head + mid + tail, max_chars=2000)
    assert "OPENING_HOOK" in sampled
    assert "MIDDLE_TWIST" in sampled
    assert "ENDING_PAYOFF" in sampled
    assert len(sampled) <= 2100


def test_generate_tiktok_caption_uses_gemini_and_enforces_five_tags(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    captured_prompt: list[str] = []

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return None

    def _fake_urlopen(req, timeout=30):
        body = json.loads(req.data.decode("utf-8"))
        captured_prompt.append(body["contents"][0]["parts"][0]["text"])
        reply = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": (
                                    "Chế tạo robot piano thách đấu Rush E suýt cháy nhà 🎹🔥 "
                                    "Bạn chấm mấy điểm?\n"
                                    "#fyp #MarkRober #RushE #RobotPiano #KhoaHoc #CongNghe #ThuaTag"
                                )
                            }
                        ]
                    }
                }
            ]
        }
        return _FakeResp(json.dumps(reply).encode("utf-8"))

    monkeypatch.setattr(tp.urllib.request, "urlopen", _fake_urlopen)
    result = tp.generate_tiktok_caption(
        "Đây là chiếc đàn piano robot tên Chopsticks chơi bài Rush E...",
        fallback_title="Robot Piano Catches Fire Playing Rush E.vi",
    )
    assert "ĐÚNG 5 HASHTAG" in captured_prompt[0]
    assert "đúng 3 câu" in captured_prompt[0]
    assert "Cre:" not in result
    credited = tp.generate_tiktok_caption("Đàn piano robot", credit="Mark Rober")
    assert credited.endswith("\nCre: Mark Rober\n\n" + " ".join(_tags(credited)))
    assert len(_tags(credited)) == 5
    tags = _tags(result)
    assert len(tags) == 5
    assert "#fyp" not in result.lower()
    assert "#ThuaTag" not in result


def test_generate_tiktok_caption_fallback_without_key_has_exact_five_tags(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_BACKUP_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    result = tp.generate_tiktok_caption(
        "Nội dung thử nghiệm", fallback_title="Mẹo hay (Phần 2).vi", content_style="lifestyle"
    )
    assert "Mẹo hay (Phần 2)" in result
    assert ".vi" not in result
    assert len(_tags(result)) == 5


def test_caption_text_falls_back_to_stage_cache_when_no_subtitle_files(tmp_path: Path):
    job_dir = tmp_path / "job1"
    out_dir = job_dir / "output"
    out_dir.mkdir(parents=True)
    cache_dir = job_dir / "stage_cache" / "abc123"
    cache_dir.mkdir(parents=True)
    (cache_dir / "translated.json").write_text(
        json.dumps(
            {
                "data": [
                    {"start": 0.0, "end": 2.0, "text": "Câu dịch một từ cache."},
                    {"start": 2.0, "end": 4.0, "text": "Câu dịch hai từ cache."},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    prefix = out_dir / "video.vi"
    extracted = caption_text(prefix, job_dir=job_dir)
    assert "Câu dịch một từ cache." in extracted
    assert "Câu dịch hai từ cache." in extracted

    # Explicit .txt still takes precedence when present
    Path(f"{prefix}.txt").write_text("Nội dung từ tệp txt.", encoding="utf-8")
    assert caption_text(prefix, job_dir=job_dir) == "Nội dung từ tệp txt."


def test_normalize_credit_and_keep_suffix_on_long_caption():
    out = tp._enforce_tiktok_caption_rules(
        ("Thử thách 🧠 " * 600)
        + "\nCre: Cre: Mark Rober\ncre: Mark Rober\n#Piano #Robot #RushE #KhamPha #LearnOnTikTok",
        fallback_title="Robot (Phần 1)",
        default_tags=(),
        credit="  Cre: Cre: Mark \n Rober 🎲 #fyp  ",
    )
    assert len(out.encode("utf-16-le")) <= 4400
    assert out.startswith("[Phần 1] ")
    assert out.count("Cre:") == 1
    assert out.endswith("\nCre: Mark Rober\n\n#Piano #Robot #RushE #KhamPha #LearnOnTikTok")
    assert len(_tags(out)) == 5


def test_credit_replaces_model_guess_and_cannot_inject_tags():
    out = tp._enforce_tiktok_caption_rules(
        "Một chi tiết nhỏ! \nCre: Sai tên\nCre: HTX Studio\n#fyp #Robot",
        fallback_title="",
        default_tags=("#Robot", "#Casino"),
        credit="Cre: HTX Studio\n#spam",
    )
    assert out.splitlines()[:3] == ["Một chi tiết nhỏ!", "Cre: HTX Studio", ""]
    assert len(set(_tags(out))) == 5 and "#spam" not in out
    assert not any(is_policy_blocked_hashtag(tag) for tag in _tags(out))


def test_credit_fallback_and_backwards_compatibility(monkeypatch):
    monkeypatch.setattr(
        "pipeline.infrastructure.gemini_translator.resolve_gemini_api_keys", lambda: []
    )
    caption = tp.generate_tiktok_caption("", fallback_title="Thí nghiệm.vi", credit="Mark Rober")
    assert caption.startswith("Thí nghiệm\nCre: Mark Rober\n\n#")
    assert len(_tags(caption)) == 5
    original = tp.generate_tiktok_caption("", fallback_title="Thí nghiệm.vi")
    for empty in ("", "  ", "Cre:  \n", "🎰"):
        assert (
            tp.generate_tiktok_caption("", fallback_title="Thí nghiệm.vi", credit=empty) == original
        )
    assert "Cre:" not in original


def test_job_credit_survives_creation_and_manual_override(client, monkeypatch):
    monkeypatch.setattr(
        "pipeline.infrastructure.gemini_translator.resolve_gemini_api_keys", lambda: []
    )
    options = {
        "source": {
            "download": {
                "url": "https://youtu.be/abc123",
                "title": "Piano",
                "uploader": "  Mark\n Rober ",
            }
        }
    }
    response = client.post("/api/jobs", data={"options": json.dumps(options)})
    assert response.status_code == 200, response.text
    job = response.json()
    folder = _finish(client, job)
    name = "Piano.vi.dubbed.mp4"
    (folder / name).write_bytes(b"video")
    jid = job["id"]
    cfg = client.get(f"/api/jobs/{jid}/config").json()
    assert cfg["source_uploader"] == cfg["summary"]["source_uploader"] == "Mark Rober"
    assert cfg["options"]["source"]["download"]["uploader"] == "Mark Rober"
    url = f"/api/tiktok/jobs/{jid}/caption"
    for extra, expected in [
        ({}, "Mark Rober"),
        ({"credit": " "}, "Mark Rober"),
        ({"credit": "HTX Studio"}, "HTX Studio"),
    ]:
        resp = client.post(url, json={"version": 1, "filename": name, **extra})
        assert resp.status_code == 200, resp.text
        assert resp.json()["caption"].splitlines()[1] == "Cre: " + expected
    assert client.get(f"/api/jobs/{jid}/config").json()["source_uploader"] == "Mark Rober"
