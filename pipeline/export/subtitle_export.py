"""Ham export subtitle sang SRT/VTT/ASS/TXT/JSON va Viral Animated ASS Engine -
ham thuan, khong phu thuoc AI libs nen test duoc ma khong can may dev that.
"""

import json
import math
import re
from dataclasses import dataclass

from pipeline.domain.subtitle_types import SubtitleSegment

SUBTITLE_ANIMATION_PRESETS: list[dict[str, str]] = [
    {
        "id": "classic",
        "name": "Cổ điển",
        "badge": "Chuẩn",
        "description": "Phụ đề tĩnh sắc nét, dễ đọc trên mọi nền video.",
        "recommended_for": "Mọi thể loại video",
        "default_highlight": "#FFFFFF",
        "preview_class": "anim-classic",
    },
    {
        "id": "karaoke_pop",
        "name": "Karaoke Pop",
        "badge": "Hot TikTok",
        "description": "Chạy màu nổi bật từng từ theo nhịp đọc kèm hiệu ứng nảy nhẹ.",
        "recommended_for": "TikTok, Reels, YouTube Shorts",
        "default_highlight": "#FACC15",
        "preview_class": "anim-karaoke-pop",
    },
    {
        "id": "hormozi_bold",
        "name": "Hormozi Bold",
        "badge": "Impact",
        "description": "Cụm từ in hoa đậm 4–6 chữ bật nảy mạnh, nhấn màu từ khóa.",
        "recommended_for": "Review công nghệ, Kể chuyện ngắn",
        "default_highlight": "#FACC15",
        "preview_class": "anim-hormozi-bold",
    },
    {
        "id": "typewriter_tech",
        "name": "Tech Slide",
        "badge": "Tech",
        "description": "Trượt mượt từ dưới lên kết hợp hiện dần sắc nét chuẩn kênh công nghệ.",
        "recommended_for": "Tin tức AI, Review phần cứng",
        "default_highlight": "#22D3EE",
        "preview_class": "anim-typewriter-tech",
    },
    {
        "id": "cinema_fade",
        "name": "Cinema Fade",
        "badge": "Podcast",
        "description": "Hiện/ẩn mềm mại trên khung nền mờ thanh lịch chuẩn điện ảnh.",
        "recommended_for": "Podcast, Phim tài liệu, Giải thích sâu",
        "default_highlight": "#E2E8F0",
        "preview_class": "anim-cinema-fade",
    },
    {
        "id": "neon_glow",
        "name": "Neon Glow",
        "badge": "Neon",
        "description": "Viền phát sáng neon nổi bật trên nền tối hiện đại.",
        "recommended_for": "Gaming, AI/Cyberpunk, Video nền tối",
        "default_highlight": "#22D3EE",
        "preview_class": "anim-neon-glow",
    },
]

ANIMATION_PRESETS = SUBTITLE_ANIMATION_PRESETS

_VALID_ANIMATIONS = frozenset(preset["id"] for preset in SUBTITLE_ANIMATION_PRESETS)

_HEX_COLOR_RE = re.compile(r"^[0-9A-Fa-f]{6}$")
_WORD_ALNUM_RE = re.compile(r"[^\w]", re.UNICODE)

# Tu khoa nhan manh cho phong cach Hormozi Bold (cong nghe / review / so lieu)
_POWER_WORDS = frozenset(
    {
        "AI",
        "API",
        "ASIC",
        "CPU",
        "GPU",
        "NPU",
        "RAM",
        "ROM",
        "SSD",
        "SOC",
        "TSMC",
        "NVIDIA",
        "APPLE",
        "GOOGLE",
        "CHIP",
        "CHIPSET",
        "SIÊU",
        "NHANH",
        "MẠNH",
        "KHỦNG",
        "ĐỈNH",
        "TIỀN",
        "TRIỆU",
        "TỶ",
        "NGAY",
        "THẬT",
        "CỰC",
        "QUAN",
        "TRỌNG",
        "KHÁC",
        "BIỆT",
        "BÍ",
        "MẬT",
        "MIỄN",
        "PHÍ",
        "ĐỘT",
        "PHÁ",
        "MỚI",
        "NHẤT",
        "KHÔNG",
        "CHÍNH",
        "XÁC",
        "TỐC",
        "ĐỘ",
        "HIỆU",
        "SUẤT",
        "NĂNG",
        "LƯỢNG",
    }
)


def _format_srt_timestamp(seconds: float) -> str:
    total_ms = int(round(max(0.0, seconds) * 1000))
    hours, total_ms = divmod(total_ms, 3_600_000)
    minutes, total_ms = divmod(total_ms, 60_000)
    secs, ms = divmod(total_ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _format_vtt_timestamp(seconds: float) -> str:
    return _format_srt_timestamp(seconds).replace(",", ".")


def _format_ass_timestamp(seconds: float) -> str:
    total_cs = int(round(max(0.0, seconds) * 100))
    hours, total_cs = divmod(total_cs, 360_000)
    minutes, total_cs = divmod(total_cs, 6_000)
    secs, cs = divmod(total_cs, 100)
    return f"{hours:d}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _label(segment: SubtitleSegment) -> str:
    prefix = f"[{segment.speaker}] " if segment.speaker else ""
    return f"{prefix}{segment.text.strip()}"


def _single_line_text(text: str) -> str:
    return " ".join(text.split())


def _sanitize_ass_text(text: str) -> str:
    """Tranh ky tu '{' va '}' lam hong block override tag trong ASS."""
    return text.replace("{", "(").replace("}", ")")


def to_srt(segments: list[SubtitleSegment]) -> str:
    lines = []
    for i, seg in enumerate(segments, start=1):
        lines.append(str(i))
        lines.append(f"{_format_srt_timestamp(seg.start)} --> {_format_srt_timestamp(seg.end)}")
        lines.append(_label(seg))
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def to_vtt(segments: list[SubtitleSegment]) -> str:
    lines = ["WEBVTT", ""]
    for seg in segments:
        lines.append(f"{_format_vtt_timestamp(seg.start)} --> {_format_vtt_timestamp(seg.end)}")
        lines.append(_label(seg))
        lines.append("")
    return "\n".join(lines).strip() + "\n"


@dataclass(frozen=True)
class SubtitleStyle:
    """Style hien thi phu de ASS - mac dinh khop CHINH XAC header cu (truoc
    khi parameterize) de khong doi hanh vi cac cho goi to_ass() khong truyen
    style. Dung boi wizard Upload (buoc Phu de) + hardsub (audio_mixer.py).

    Vi tri phu de la toa do TU DO (position_x/position_y, % tinh tu goc
    tren-trai khung hinh) thay vi 3 muc co dinh nhu truoc - FE cho keo tha
    truc tiep tren khung xem truoc (xem CreateJob.tsx buoc Phu de).
    """

    font: str = "Arial"
    font_size: int = 48
    text_color: str = "#FFFFFF"
    background_color: str = "#000000"
    outline_width: float = 2.0
    position_x: float = 50.0  # % tu trai, 0..100
    position_y: float = 90.0  # % tu tren, 0..100
    opaque_box: bool = False
    background_opacity: float = 0.5  # 0..1, chi dung cho mau nen sau chu
    animation: str = "classic"
    highlight_color: str = "#FACC15"
    box_width_pct: float = 84.0  # % chieu ngang hop phu de (40..96)
    font_weight: str = "auto"  # "auto" | "normal" | "bold"
    italic: bool = False
    uppercase: bool = False
    vertical_anchor: str = "middle"  # "middle" (\an5) | "top" (\an8, neo sat duoi video 16:9)
    play_res_x: int = 1920
    play_res_y: int = 1080


TIKTOK_VERTICAL_WIDTH = 1080
TIKTOK_VERTICAL_HEIGHT = 1920
TIKTOK_SUBTITLE_GAP_PX = 24
TIKTOK_MAX_TOP_ANCHOR_Y = 1420
TIKTOK_VERTICAL_NATIVE_Y_PCT = 78.0
TIKTOK_CLASSIC_BOX_WIDTH_PCT = 94.0


def tiktok_vertical_subtitle_style(
    style: SubtitleStyle,
    source_dims: tuple[int, int] | None,
) -> tuple[SubtitleStyle, bool]:
    """Chuan hoa phu de Co dien cho khung doc 9:16 TikTok.

    Tra ve `(resolved_style, needs_vertical_convert)`:
    - Video ngang (`w > h`): chuyen sang khung doc 1080x1920 (nen mo + video o giua),
      neo phu de Co dien (`\\an8`) ngay ben duoi sat mep duoi video (cach 24px), rong 94%.
    - Video da doc (`h >= w`): giu nguyen khung doc, gan phu de Co dien rong 94% o vung an toan.
    """
    from dataclasses import replace

    width_pct = max(float(style.box_width_pct), TIKTOK_CLASSIC_BOX_WIDTH_PCT)
    weight = "bold" if style.font_weight == "auto" else style.font_weight
    outline = max(float(style.outline_width), 3.5)
    base = replace(
        style,
        animation="classic",
        font_weight=weight,
        outline_width=outline,
        opaque_box=False,
        box_width_pct=width_pct,
        position_x=50.0,
    )
    if source_dims is None:
        return base, False
    src_w, src_h = source_dims
    if src_w > src_h and src_w > 0 and src_h > 0:
        fg_h = min(
            TIKTOK_VERTICAL_HEIGHT,
            max(2, (round(TIKTOK_VERTICAL_WIDTH * src_h / src_w) // 2) * 2),
        )
        video_bottom_y = (TIKTOK_VERTICAL_HEIGHT + fg_h) // 2
        anchor_y = min(video_bottom_y + TIKTOK_SUBTITLE_GAP_PX, TIKTOK_MAX_TOP_ANCHOR_Y)
        pos_y_pct = round((anchor_y / TIKTOK_VERTICAL_HEIGHT) * 100.0, 2)
        return (
            replace(
                base,
                play_res_x=TIKTOK_VERTICAL_WIDTH,
                play_res_y=TIKTOK_VERTICAL_HEIGHT,
                position_y=pos_y_pct,
                vertical_anchor="top",
            ),
            True,
        )
    return (
        replace(
            base,
            play_res_x=src_w,
            play_res_y=src_h,
            position_y=TIKTOK_VERTICAL_NATIVE_Y_PCT,
            vertical_anchor="middle",
        ),
        False,
    )


def _normalize_hex(hex_color: str, fallback: str = "#FFFFFF") -> str:
    cleaned = (hex_color or "").strip().lstrip("#")
    if len(cleaned) == 3 and all(c in "0123456789abcdefABCDEF" for c in cleaned):
        cleaned = "".join(c * 2 for c in cleaned)
    if _HEX_COLOR_RE.match(cleaned):
        return cleaned.upper()
    return fallback.lstrip("#").upper()


def _hex_to_ass_color(hex_color: str, alpha: float = 0.0) -> str:
    """#RRGGBB -> &HAABBGGRR (ASS dao thu tu kenh mau, alpha 0=duc 255=trong)."""
    value = _normalize_hex(hex_color)
    r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    clamped_alpha = min(1.0, max(0.0, alpha))
    a = round(clamped_alpha * 255)
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def _hex_to_ass_bgr(hex_color: str) -> str:
    """#RRGGBB -> &HBBGGRR& cho inline override tag (\\1c, \\3c)."""
    value = _normalize_hex(hex_color)
    r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    return f"&H{b:02X}{g:02X}{r:02X}&"


def _word_timing_weight(word: str) -> float:
    """Trong so thoi luong phat am ty le theo do dai tu + nhip ngat dau cau."""
    core = _WORD_ALNUM_RE.sub("", word)
    weight = max(1, len(core)) + 1.5
    if word.endswith((".", "!", "?", "…")):
        weight += 2.2
    elif word.endswith((",", ";", ":")):
        weight += 1.2
    return weight


def _split_words_with_timing(text: str, duration_cs: int) -> list[tuple[str, int]]:
    """Chia chuoi thanh tung tu kem thoi luong centisecond ty le chinh xac.

    Tong thoi luong cac tu luon khop dung `max(len(words), int(duration_cs))`
    nho phan bo phan du lon nhat (Hamilton), dam bao khong bao gio co tu 0cs
    va khong bi lech nhip (drift) o cuoi cau.
    """
    words = text.split()
    if not words:
        return []

    total_cs = max(len(words), int(duration_cs))
    weights = [_word_timing_weight(word) for word in words]
    total_weight = sum(weights)

    remaining = total_cs - len(words)
    raw_extra = [(weight / total_weight) * remaining for weight in weights]
    floors = [int(x) for x in raw_extra]
    leftover = remaining - sum(floors)
    if leftover > 0:
        order = sorted(
            range(len(words)),
            key=lambda idx: (raw_extra[idx] - floors[idx], weights[idx]),
            reverse=True,
        )
        for idx in order[:leftover]:
            floors[idx] += 1

    return [(word, 1 + extra) for word, extra in zip(words, floors, strict=True)]


def _balanced_two_line_split_index(words: list[str], max_line_chars: int = 44) -> int | None:
    """Neu dong dai hon max_line_chars va co >= 6 tu, tim diem ngat 2 dong can bang."""
    joined_len = sum(len(w) for w in words) + max(0, len(words) - 1)
    if joined_len <= max_line_chars or len(words) < 6:
        return None
    target = joined_len / 2
    best_idx = len(words) // 2
    best_diff = float("inf")
    running = 0
    for idx in range(1, len(words)):
        running += len(words[idx - 1]) + (1 if idx > 1 else 0)
        diff = abs(running - target)
        if diff < best_diff:
            best_diff = diff
            best_idx = idx
    return best_idx


def _wrap_ass_lines(text: str, max_line_chars: int = 46) -> str:
    """Ngat dong can bang bang \\N cho dong dai de khong bao gio tran khung hinh
    hoac bi libass bo qua dong 2 do ky tu xuong dong tho (\\n).
    """
    words = text.split()
    if not words:
        return ""
    joined_len = sum(len(w) for w in words) + max(0, len(words) - 1)
    if joined_len <= max_line_chars:
        return " ".join(words)
    # Neu fit gon trong 2 dong thi chia can bang 2 dong dep nhat
    if joined_len <= max_line_chars * 2 + 6:
        split_idx = _balanced_two_line_split_index(words, max_line_chars=max_line_chars)
        if split_idx is not None:
            return f"{' '.join(words[:split_idx])}\\N{' '.join(words[split_idx:])}"
    # Cau rat dai (vd. tren video doc 9:16): chia thanh 2-3 dong can bang theo max_line_chars
    num_lines = max(2, math.ceil(joined_len / max(12, max_line_chars)))
    target_per_line = joined_len / num_lines
    lines: list[list[str]] = []
    current: list[str] = []
    cur_len = 0
    for word in words:
        wlen = len(word)
        next_len = cur_len + (1 if current else 0) + wlen
        should_break = (
            current
            and len(lines) + 1 < num_lines
            and (
                next_len > max_line_chars
                or (cur_len >= target_per_line * 0.85 and next_len > target_per_line * 1.15)
            )
        )
        if should_break:
            lines.append(current)
            current = [word]
            cur_len = wlen
        else:
            current.append(word)
            cur_len = next_len
    if current:
        lines.append(current)
    return "\\N".join(" ".join(line) for line in lines)


def _effective_font_size(style: SubtitleStyle) -> int:
    """Quy doi co chu theo he quy chieu PlayResY=1080 de video doc (1080x1920)
    khong bi thu nho chu con ~56% so voi video ngang (1920x1080).
    """
    base_size = max(12, int(style.font_size))
    if style.play_res_y > style.play_res_x:
        # Video doc 9:16: libass scale Fontsize theo PlayResY (1920) nen can
        # quy doi de giu chu to ro, de doc tren man hinh dien thoai (~67-70px
        # khi user chon 46-48px tren UI).
        scale = (float(style.play_res_y) / 1080.0) * 0.82
        scaled = round(base_size * scale)
        max_portrait = max(48, round(style.play_res_x * 0.085))
        return max(base_size, min(max_portrait, scaled))
    if style.play_res_y != 1080 and style.play_res_y > 0:
        return max(12, round(base_size * (float(style.play_res_y) / 1080.0)))
    return base_size


def _effective_outline_width(style: SubtitleStyle, base_outline: float) -> float:
    """Scale nhe do day vien / dem hop nen theo PlayResY cho video doc."""
    if style.play_res_y > style.play_res_x and base_outline > 0:
        scale = min(1.45, max(1.0, (float(style.play_res_y) / 1080.0) * 0.78))
        return round(base_outline * scale, 1)
    return base_outline


def _effective_max_chars(style: SubtitleStyle, base_landscape_chars: int = 46) -> int:
    """Tinh so ky tu toi da moi dong theo kich thuoc khung hinh that (ngang
    1920x1080 hay doc 1080x1920), co chu thuc te va be rong hop chu (%).
    """
    clamped_width_pct = min(96.0, max(40.0, float(style.box_width_pct)))
    width_ratio = clamped_width_pct / 84.0
    landscape_limit = max(16, round(base_landscape_chars * width_ratio))
    effective_fsize = _effective_font_size(style)
    effective_outline = _effective_outline_width(style, float(style.outline_width))
    # Tren video doc (PlayResX < PlayResY, vd 1080x1920), uoc luong theo pixel thuc te
    # (thuc do font Be Vietnam Pro / Arial bold tieng Viet: ~0.335 * font_size / ky tu)
    usable_px = float(style.play_res_x) * (clamped_width_pct / 100.0)
    usable_px = max(240.0, usable_px - max(24.0, effective_outline * 2.0))
    char_ratio = 0.39 if style.uppercase else 0.32
    char_px = max(10.0, float(effective_fsize) * char_ratio)
    canvas_limit = max(16, int(usable_px / char_px))
    return min(landscape_limit, canvas_limit)


def _chunk_timed_words(
    timed_words: list[tuple[str, int]],
    min_words: int = 4,
    max_words: int = 6,
) -> list[list[tuple[str, int]]]:
    """Chia danh sach tu co timing thanh cac cum 4-6 tu can bang (tranh cum le 1-2 tu)."""
    n = len(timed_words)
    if n == 0:
        return []
    if n <= max_words:
        return [timed_words]

    num_chunks = math.ceil(n / max_words)
    base_size, remainder = divmod(n, num_chunks)
    if base_size < min_words and num_chunks > 1:
        num_chunks = max(1, n // min_words)
        base_size, remainder = divmod(n, num_chunks)

    chunks: list[list[tuple[str, int]]] = []
    cursor = 0
    for idx in range(num_chunks):
        size = base_size + (1 if idx < remainder else 0)
        chunks.append(timed_words[cursor : cursor + size])
        cursor += size
    return chunks


def _is_power_or_tech_word(raw_word: str) -> bool:
    """Nhan dien tu khoa cong nghe, viet tat in hoa, so lieu hoac tu nhan manh."""
    core = _WORD_ALNUM_RE.sub("", raw_word)
    if not core:
        return False
    if any(ch.isdigit() for ch in core):
        return True
    if len(core) >= 2 and core.isupper() and any(ch.isalpha() for ch in core):
        return True
    return core.upper() in _POWER_WORDS


def _format_hormozi_chunk(
    words: list[str],
    chunk_index: int,
    highlight_bgr: str,
    primary_bgr: str,
) -> str:
    """In hoa tung cum tu va nhan mau xen ke cac tu khoa manh / cong nghe."""
    highlighted_indices: set[int] = set()
    for idx, word in enumerate(words):
        if _is_power_or_tech_word(word):
            highlighted_indices.add(idx)

    # Gioi han toi da 2 tu nhan trong 1 cum de giu do tuong phan cao, de doc
    if len(highlighted_indices) > 2:
        picked = sorted(
            highlighted_indices,
            key=lambda i: (any(c.isdigit() for c in words[i]), len(words[i])),
            reverse=True,
        )[:2]
        highlighted_indices = set(picked)
    elif not highlighted_indices and words:
        # Khong co tu khoa dac biet -> nhan xen ke 1 tu dai/noi bat nhat trong cum
        anchor = (chunk_index + 1) % len(words)
        longest = max(range(len(words)), key=lambda i: len(_WORD_ALNUM_RE.sub("", words[i])))
        highlighted_indices.add(longest if chunk_index % 2 == 0 else anchor)

    parts: list[str] = []
    for idx, word in enumerate(words):
        upper_word = word.upper()
        if idx in highlighted_indices:
            parts.append(f"{{\\1c{highlight_bgr}}}{upper_word}{{\\1c{primary_bgr}}}")
        else:
            parts.append(upper_word)
    return " ".join(parts)


def _format_tech_text(
    text: str,
    highlight_bgr: str,
    primary_bgr: str,
    max_line_chars: int = 48,
) -> str:
    """Nhan nhe cac thuat ngu viet tat / so lieu trong preset typewriter_tech."""
    wrapped = _wrap_ass_lines(text, max_line_chars=max_line_chars)
    rendered_lines: list[str] = []
    for line in wrapped.split("\\N"):
        tokens: list[str] = []
        for word in line.split():
            core = _WORD_ALNUM_RE.sub("", word)
            is_tech = bool(core) and (
                any(ch.isdigit() for ch in core)
                or (len(core) >= 2 and core.isupper() and any(ch.isalpha() for ch in core))
            )
            if is_tech:
                tokens.append(f"{{\\1c{highlight_bgr}}}{word}{{\\1c{primary_bgr}}}")
            else:
                tokens.append(word)
        rendered_lines.append(" ".join(tokens))
    return "\\N".join(rendered_lines)


def _build_ass_header(style: SubtitleStyle, animation: str) -> str:
    primary = _hex_to_ass_color(style.text_color)
    secondary = "&H000000FF"
    outline_color = _hex_to_ass_color("#000000")
    back_color = _hex_to_ass_color(style.background_color, alpha=style.background_opacity)
    bold = 0
    spacing: int | float = 0
    border_style = 3 if style.opaque_box else 1
    outline: float = style.outline_width
    shadow: float = 1.5 if animation == "classic" and not style.opaque_box and outline >= 3.0 else 0
    margin_l = 10
    margin_r = 10
    margin_v = 20

    if animation == "karaoke_pop":
        # ASS karaoke: SecondaryColour hien truoc khi doc, PrimaryColour quet khi doc
        primary = _hex_to_ass_color(style.highlight_color)
        secondary = _hex_to_ass_color(style.text_color)
        outline_color = _hex_to_ass_color("#000000")
        back_color = _hex_to_ass_color("#000000", alpha=0.35)
        bold = -1
        border_style = 1
        outline = max(style.outline_width, 3.0)
        shadow = 2
        margin_l = max(40, round(style.play_res_x * 0.06))
        margin_r = margin_l
    elif animation == "hormozi_bold":
        primary = _hex_to_ass_color(style.text_color)
        secondary = _hex_to_ass_color(style.highlight_color)
        outline_color = _hex_to_ass_color("#000000")
        back_color = _hex_to_ass_color("#000000", alpha=0.3)
        bold = -1
        border_style = 1
        outline = 4
        shadow = 3
        margin_l = max(40, round(style.play_res_x * 0.06))
        margin_r = margin_l
    elif animation == "typewriter_tech":
        primary = _hex_to_ass_color(style.text_color)
        secondary = _hex_to_ass_color(style.highlight_color)
        outline_color = _hex_to_ass_color("#0B1120")
        back_color = _hex_to_ass_color(style.background_color, alpha=0.35)
        bold = -1
        spacing = 1
        border_style = 3 if style.opaque_box else 1
        outline = max(style.outline_width, 2.5)
        shadow = 1
        margin_l = max(40, round(style.play_res_x * 0.06))
        margin_r = margin_l
    elif animation == "cinema_fade":
        primary = _hex_to_ass_color(style.text_color)
        secondary = _hex_to_ass_color(style.highlight_color)
        # BorderStyle=3 dung OutlineColour lam nen hop mo sau chu
        outline_color = _hex_to_ass_color(style.background_color, alpha=0.35)
        back_color = _hex_to_ass_color(style.background_color, alpha=0.45)
        bold = 0
        spacing = 1.5
        border_style = 3
        outline = 10
        shadow = 0
        margin_l = max(50, round(style.play_res_x * 0.08))
        margin_r = margin_l
    elif animation == "neon_glow":
        primary = _hex_to_ass_color(style.text_color)
        secondary = _hex_to_ass_color(style.highlight_color)
        outline_color = _hex_to_ass_color(style.highlight_color, alpha=0.15)
        back_color = _hex_to_ass_color(style.highlight_color, alpha=0.65)
        bold = -1
        border_style = 1
        outline = 3
        shadow = 1
        margin_l = max(40, round(style.play_res_x * 0.06))
        margin_r = margin_l

    if style.font_weight == "bold":
        bold = -1
    elif style.font_weight == "normal":
        bold = 0
    italic_flag = -1 if style.italic else 0

    clamped_width_pct = min(96.0, max(40.0, float(style.box_width_pct)))
    if abs(clamped_width_pct - 84.0) > 0.5:
        side_margin = max(20, round(style.play_res_x * (1.0 - clamped_width_pct / 100.0) / 2.0))
        margin_l = side_margin
        margin_r = side_margin

    effective_font_size = _effective_font_size(style)
    effective_outline = _effective_outline_width(style, outline)

    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {style.play_res_x}\n"
        f"PlayResY: {style.play_res_y}\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{style.font},{effective_font_size},{primary},{secondary},"
        f"{outline_color},{back_color},"
        f"{bold},{italic_flag},0,0,100,100,{spacing:g},0,{border_style},{effective_outline:g},{shadow:g},"
        f"2,{margin_l},{margin_r},{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
    )


def _render_segment_events(
    seg: SubtitleSegment,
    style: SubtitleStyle,
    animation: str,
    pos_x: int,
    pos_y: int,
) -> list[str]:
    start_ts = _format_ass_timestamp(seg.start)
    end_ts = _format_ass_timestamp(seg.end)
    label_text = _label(seg).upper() if style.uppercase else _label(seg)
    clean_text = _sanitize_ass_text(_single_line_text(label_text))

    anchor_tag = "\\an8" if style.vertical_anchor == "top" else "\\an5"
    if animation == "classic":
        max_chars = _effective_max_chars(style, base_landscape_chars=46)
        classic_body = _wrap_ass_lines(clean_text, max_line_chars=max_chars)
        return [
            f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,"
            f"{{{anchor_tag}\\pos({pos_x},{pos_y})}}{classic_body}"
        ]

    duration_cs = max(1, int(round((seg.end - seg.start) * 100)))
    primary_bgr = _hex_to_ass_bgr(style.text_color)
    highlight_bgr = _hex_to_ass_bgr(style.highlight_color)

    if animation == "karaoke_pop":
        timed_words = _split_words_with_timing(clean_text, duration_cs)
        if not timed_words:
            return [
                f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{{\\an5\\pos({pos_x},{pos_y})}}"
            ]
        words_only = [word for word, _ in timed_words]
        split_idx = _balanced_two_line_split_index(
            words_only, max_line_chars=_effective_max_chars(style, base_landscape_chars=44)
        )
        tokens = [f"{{\\kf{cs}}}{word}" for word, cs in timed_words]
        if split_idx is not None:
            body = f"{' '.join(tokens[:split_idx])}\\N{' '.join(tokens[split_idx:])}"
        else:
            body = " ".join(tokens)
        pop_tag = (
            f"{{\\an5\\pos({pos_x},{pos_y})"
            f"\\t(0,80,\\fscx108\\fscy108)\\t(80,160,\\fscx100\\fscy100)}}"
        )
        return [f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{pop_tag}{body}"]

    if animation == "hormozi_bold":
        timed_words = _split_words_with_timing(clean_text, duration_cs)
        chunks = _chunk_timed_words(timed_words, min_words=4, max_words=6)
        if not chunks:
            return [
                f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{{\\an5\\pos({pos_x},{pos_y})}}"
            ]

        total_allocated_cs = sum(cs for chunk in chunks for _, cs in chunk)
        seg_span_sec = max(0.01, seg.end - seg.start)
        events: list[str] = []
        elapsed_cs = 0
        bounce_tag = (
            f"{{\\an5\\pos({pos_x},{pos_y})\\bord4\\shad3"
            f"\\fscx85\\fscy85\\t(0,90,\\fscx105\\fscy105)\\t(90,150,\\fscx100\\fscy100)}}"
        )
        for chunk_idx, chunk in enumerate(chunks):
            chunk_cs = sum(cs for _, cs in chunk)
            chunk_start_sec = seg.start + seg_span_sec * (elapsed_cs / total_allocated_cs)
            elapsed_cs += chunk_cs
            chunk_end_sec = (
                seg.end
                if chunk_idx == len(chunks) - 1
                else seg.start + seg_span_sec * (elapsed_cs / total_allocated_cs)
            )
            chunk_body = _format_hormozi_chunk(
                [w for w, _ in chunk],
                chunk_index=chunk_idx,
                highlight_bgr=highlight_bgr,
                primary_bgr=primary_bgr,
            )
            events.append(
                f"Dialogue: 0,{_format_ass_timestamp(chunk_start_sec)},"
                f"{_format_ass_timestamp(chunk_end_sec)},Default,,0,0,0,,"
                f"{bounce_tag}{chunk_body}"
            )
        return events

    if animation == "typewriter_tech":
        slide_start_y = min(style.play_res_y, pos_y + 24)
        body = _format_tech_text(
            clean_text,
            highlight_bgr=highlight_bgr,
            primary_bgr=primary_bgr,
            max_line_chars=_effective_max_chars(style, base_landscape_chars=48),
        )
        move_tag = f"{{\\an5\\move({pos_x},{slide_start_y},{pos_x},{pos_y},0,180)\\fad(120,80)}}"
        return [f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{move_tag}{body}"]

    if animation == "cinema_fade":
        body = _wrap_ass_lines(
            clean_text, max_line_chars=_effective_max_chars(style, base_landscape_chars=48)
        )
        fade_tag = f"{{\\an5\\pos({pos_x},{pos_y})\\fad(200,160)}}"
        return [f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{fade_tag}{body}"]

    # neon_glow
    body = _wrap_ass_lines(
        clean_text, max_line_chars=_effective_max_chars(style, base_landscape_chars=46)
    )
    glow_tag = f"{{\\an5\\pos({pos_x},{pos_y})\\3c{highlight_bgr}\\bord3\\blur4\\fad(100,80)}}"
    return [f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{glow_tag}{body}"]


def to_ass(segments: list[SubtitleSegment], style: SubtitleStyle | None = None) -> str:
    style = style or SubtitleStyle()
    animation = (
        "karaoke_pop"
        if style.animation == "pop_scale"
        else style.animation
        if style.animation in _VALID_ANIMATIONS
        else "classic"
    )
    # \an5\pos(x,y) ghi de vi tri tu Style header (Alignment/Margin ben duoi
    # giu nguyen gia tri cu o che do classic de tuong thich nguoc).
    pos_x = round(style.position_x / 100 * style.play_res_x)
    pos_y = round(style.position_y / 100 * style.play_res_y)

    lines = [_build_ass_header(style, animation)]
    for seg in segments:
        lines.extend(_render_segment_events(seg, style, animation, pos_x, pos_y))
    return "\n".join(lines) + "\n"


def to_txt(segments: list[SubtitleSegment]) -> str:
    return "\n".join(_label(seg) for seg in segments) + "\n"


def to_json(segments: list[SubtitleSegment]) -> str:
    data = [
        {
            "start": seg.start,
            "end": seg.end,
            "text": _single_line_text(seg.text),
            "speaker": seg.speaker,
        }
        for seg in segments
    ]
    return json.dumps(data, ensure_ascii=False, indent=2)


FORMAT_WRITERS = {
    "srt": to_srt,
    "vtt": to_vtt,
    "ass": to_ass,
    "txt": to_txt,
    "json": to_json,
}
