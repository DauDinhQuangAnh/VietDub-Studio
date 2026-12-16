"""Fixture dung chung: xoa trang thai cap tien trinh giua cac test."""

import pytest

from pipeline.infrastructure.gemini_translator import reset_quota_cooldowns


@pytest.fixture(autouse=True)
def _reset_gemini_quota_cooldowns():
    # Cap (khoa, model) bi 429 duoc nho o cap tien trinh; khong de lot sang test khac.
    reset_quota_cooldowns()
    yield
    reset_quota_cooldowns()
