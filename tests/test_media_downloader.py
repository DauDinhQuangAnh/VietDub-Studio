"""Test cac ham thuan trong downloader_ytdlp.py - khong goi yt-dlp/mang that."""

from pipeline.infrastructure.media_downloader import (
    _cookie_options,
    friendly_yt_dlp_error,
)


def test_cookie_options_empty_when_env_unset(monkeypatch):
    monkeypatch.delenv("YTDLP_COOKIES_FILE", raising=False)

    assert _cookie_options() == {}


def test_cookie_options_empty_when_file_does_not_exist(monkeypatch, tmp_path):
    monkeypatch.setenv("YTDLP_COOKIES_FILE", str(tmp_path / "does-not-exist.txt"))

    assert _cookie_options() == {}


def test_cookie_options_returns_cookiefile_when_file_exists(monkeypatch, tmp_path):
    cookies_file = tmp_path / "cookies.txt"
    cookies_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    monkeypatch.setenv("YTDLP_COOKIES_FILE", str(cookies_file))

    assert _cookie_options() == {"cookiefile": str(cookies_file)}


def test_friendly_error_detects_youtube_bot_check():
    message = friendly_yt_dlp_error("ERROR: [youtube] abc123: Sign in to confirm you're not a bot.")

    assert "Làm mới cookie" in message


def test_friendly_error_detects_cookies_are_needed_variant():
    message = friendly_yt_dlp_error("Fresh cookies (not necessarily logged in) are needed.")

    assert "Làm mới cookie" in message


def test_friendly_error_passes_through_unknown_message():
    assert friendly_yt_dlp_error("some other random error") == "some other random error"


def test_youtube_js_options_enables_ejs_remote_component():
    from pipeline.infrastructure.media_downloader import _youtube_js_options

    assert _youtube_js_options() == {"remote_components": ["ejs:github"]}


def test_download_video_retries_without_stale_cookies_on_403_at_full_quality(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace

    from pipeline.infrastructure import media_downloader as md

    cookies = tmp_path / "cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    monkeypatch.setenv("YTDLP_COOKIES_FILE", str(cookies))
    monkeypatch.setattr(md, "check_ffmpeg", lambda: None)

    seen_opts: list[dict] = []

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts
            seen_opts.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def download(self, urls):
            if "cookiefile" in self.opts:
                raise RuntimeError(
                    "ERROR: unable to download video data: HTTP Error 403: Forbidden"
                )
            (tmp_path / "_download_vid.mp4").write_bytes(b"fullhd")

    monkeypatch.setitem(sys.modules, "yt_dlp", SimpleNamespace(YoutubeDL=FakeYDL))
    out = md.download_video("https://www.youtube.com/watch?v=abc123", "best", tmp_path / "out.mp4")
    assert out.read_bytes() == b"fullhd"
    assert len(seen_opts) == 2
    assert "cookiefile" in seen_opts[0]
    assert "cookiefile" not in seen_opts[1]
    assert seen_opts[0]["format"] == seen_opts[1]["format"]
