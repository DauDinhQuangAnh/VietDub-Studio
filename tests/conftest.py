"""Fixture dung chung: xoa trang thai cap tien trinh giua cac test."""

import pytest

from pipeline.infrastructure.gemini_translator import reset_quota_cooldowns

# `api/main.py` goi load_dotenv() khi import, nen khoa that trong .env lot vao os.environ cho
# cac test chay sau. Test nao can khoa thi tu monkeypatch.setenv khoa gia.
_REAL_KEY_ENV = (
    "GEMINI_API_KEY",
    "GEMINI_BACKUP_API_KEY",
    "GEMINI_API_KEYS",
    "AZURE_SPEECH_KEY",
    "AZURE_SPEECH_REGION",
)


@pytest.fixture(autouse=True)
def _reset_gemini_quota_cooldowns():
    # Cap (khoa, model) bi 429 duoc nho o cap tien trinh; khong de lot sang test khac.
    reset_quota_cooldowns()
    yield
    reset_quota_cooldowns()


@pytest.fixture(autouse=True)
def _no_real_gemini_keys(monkeypatch):
    for name in _REAL_KEY_ENV:
        monkeypatch.delenv(name, raising=False)
