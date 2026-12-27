"""Soạn caption nhiều dòng và chọn hashtag trên trình soạn thảo TikTok Studio."""

from __future__ import annotations

import re
from typing import Any

_CAPTION_SELECTORS = (
    "[data-e2e='caption_container'] [contenteditable='true']",
    ".public-DraftEditor-content[contenteditable='true']",
    "div[contenteditable='true'][role='combobox']",
    "div[contenteditable='true']",
)
_HASHTAG_RE = re.compile(r"(#[0-9A-Za-z_\u00C0-\u024F\u1E00-\u1EFF]+)")
_HASHTAG_SUGGESTION_SELECTORS = (
    ".mention-list-popover .hashtag-suggestion-item[role='option']",
    ".hashtag-suggestion-item[role='option']",
    "[data-e2e='hashtag_suggestion_item']",
    "[class*='hashtag-suggestion'] [role='option']",
    "[class*='mention-list'] [role='option']",
)


def tokenize_caption_line(line: str) -> list[tuple[str, bool]]:
    """Tách văn bản và hashtag mà vẫn giữ nguyên các ký tự và khoảng trắng."""
    parts: list[tuple[str, bool]] = []
    pos = 0
    for match in _HASHTAG_RE.finditer(line):
        if match.start() > pos:
            parts.append((line[pos : match.start()], False))
        parts.append((match.group(1), True))
        pos = match.end()
    if pos < len(line):
        parts.append((line[pos:], False))
    return parts


def _select_hashtag_suggestion(page: Any, tag_without_hash: str) -> bool:
    """Chọn hashtag từ danh sách gợi ý của Draft.js."""
    target_lower = tag_without_hash.lower()
    for sel in _HASHTAG_SUGGESTION_SELECTORS:
        try:
            items = page.locator(sel)
            count = min(items.count(), 8)
        except Exception:
            continue
        if count <= 0:
            continue
        fallback_item = None
        for idx in range(count):
            item = items.nth(idx)
            try:
                if hasattr(item, "is_visible") and not item.is_visible():
                    continue
                txt = (item.inner_text() or "").strip()
            except Exception:
                continue
            if not txt:
                continue
            first_token = txt.splitlines()[0].strip().lstrip("#").lower()
            if first_token == target_lower:
                item.click(force=True, timeout=3000)
                page.wait_for_timeout(200)
                return True
            if fallback_item is None:
                fallback_item = item
        if fallback_item is not None:
            try:
                fallback_item.click(force=True, timeout=3000)
                page.wait_for_timeout(200)
                return True
            except Exception:
                pass
    return False


def set_caption(page: Any, caption: str) -> None:
    """Nhập mô tả và chọn các thẻ hashtag trong Draft.js."""
    editor = None
    for sel in _CAPTION_SELECTORS:
        loc = page.locator(sel).first
        if loc.count() > 0:
            editor = loc
            break
    if editor is None:
        return
    editor.click(force=True, timeout=5000)
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.wait_for_timeout(150)

    lines = caption.splitlines()
    for line_idx, line in enumerate(lines):
        tokens = tokenize_caption_line(line)
        for tok_idx, (chunk, is_hashtag) in enumerate(tokens):
            if not is_hashtag:
                if chunk:
                    page.keyboard.insert_text(chunk)
                continue
            tag_body = chunk[1:]
            # Gõ phím # để Draft.js mở danh sách gợi ý.
            if hasattr(page.keyboard, "type"):
                page.keyboard.type("#", delay=35)
                if tag_body:
                    page.keyboard.type(tag_body, delay=25)
            else:
                page.keyboard.insert_text(chunk)
            page.wait_for_timeout(900)
            picked = _select_hashtag_suggestion(page, tag_body)
            if not picked:
                # Đóng danh sách và chèn khoảng trắng nếu cần.
                page.keyboard.press("Escape")
                next_is_space = (
                    tok_idx + 1 < len(tokens)
                    and not tokens[tok_idx + 1][1]
                    and tokens[tok_idx + 1][0].startswith(" ")
                )
                if not next_is_space and tok_idx + 1 < len(tokens):
                    page.keyboard.insert_text(" ")
        if line_idx < len(lines) - 1:
            page.keyboard.press("Enter")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
