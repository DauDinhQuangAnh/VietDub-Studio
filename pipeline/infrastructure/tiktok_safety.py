"""TikTok Community Guidelines safety screening & sanitization for captions/hashtags.

Protects creator accounts from automatic moderation strikes (gambling/cheating, fraud/scam,
weapons/explosives, theft/hacking, dangerous stunts, self-harm, controlled substances,
crude bodily-waste/medical claims, and spam hashtags).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Emoji frequently correlated with gambling, weapons, drugs, or graphic harm triggers
BLOCKED_EMOJIS = frozenset("🎰🎲🃏🀄🔫💣🧨🔪🗡️⚔️💉💊🚬🩸💀☠️🍺🍻🥃🍷🍸")

# Banned spam tags + policy-triggering hashtag substrings (matched on ASCII-folded lowercase)
SPAM_TAG_KEYS = frozenset(
    {
        "fyp",
        "foryou",
        "foryoupage",
        "viral",
        "videohay",
        "chiase",
        "trending",
        "xuhuongtiktok",
        "xyzbca",
    }
)

POLICY_BANNED_TAG_SUBSTRINGS: tuple[str, ...] = (
    # Gambling / casino / cheating / fraud
    "cobac",
    "bacbip",
    "casino",
    "songbac",
    "songbai",
    "taixiu",
    "xocdia",
    "lode",
    "cado",
    "nhacai",
    "danhbai",
    "poker",
    "gambl",
    "slotmachine",
    "xucxac",
    "gianlan",
    "bipbom",
    "luadao",
    "chiemdoat",
    "scam",
    "fraud",
    "cheat",
    # Theft / hacking / illegal bypass
    "tromxe",
    "tromcap",
    "cuop",
    "hack",
    "crack",
    "phakhoa",
    "behoa",
    "dotnhap",
    "chotroi",
    "choden",
    # Weapons / explosives / violence / self-harm
    "thuocno",
    "tuhuy",
    "vukhi",
    "baoluc",
    "tuha",
    "tutu",
    "sinhtu",
    "giet",
    "maume",
    "bomno",
    "sungdan",
    "thuocdoc",
    # Controlled substances / adult / sensitive bodily/medical
    "matuy",
    "chatcam",
    "thuocla",
    "vape",
    "pod",
    "ruoubia",
    "nuoctieu",
    "18cong",
    "nhaycam",
    "nsfw",
    "porn",
    "sex",
)


@dataclass(frozen=True)
class SafetyRule:
    code: str
    severity: str  # "high_risk" | "caution"
    label: str
    advice: str
    patterns: tuple[re.Pattern[str], ...]


def _fold_text(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    stripped = stripped.replace("đ", "d").replace("Đ", "D")
    return stripped.lower()


def _rx(*items: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(p, re.IGNORECASE) for p in items)


SAFETY_RULES: tuple[SafetyRule, ...] = (
    SafetyRule(
        code="gambling_fraud",
        severity="high_risk",
        label="Cờ bạc / Casino / Gian lận",
        advice=(
            "Rủi ro rất cao bị TikTok gắn vi phạm Cờ bạc & Gian lận. Tránh hoàn toàn các từ "
            "như cờ bạc bịp, sòng bạc, casino, xúc xắc, gian lận, lừa đảo, chip giả và các "
            "biểu tượng 🎰🎲; nếu đăng hãy đóng khung thành 'thí nghiệm tâm lý / giải mã kỹ thuật'."
        ),
        patterns=_rx(
            r"\b(?:co\s*bac|bac\s*bip|song\s*bac|song\s*bai|casino|tai\s*xiu|xoc\s*dia|"
            r"nha\s*cai|xuc\s*xac|chip\s*gia|bip\s*bom|gian\s*lan|lua\s*dao|scam|cheat(?:er|ing)?|"
            r"gambl(?:e|ing)|poker|blackjack|roulette)\b",
        ),
    ),
    SafetyRule(
        code="theft_hacking",
        severity="high_risk",
        label="Trộm cắp / Hack / Thiết bị phá khóa",
        advice=(
            "Dễ bị quét hành vi phi pháp hoặc hướng dẫn xâm nhập. Tránh từ 'hack', 'trộm xe', "
            "'chợ đen', 'bẻ khóa'; chuyển sang góc nhìn 'cảnh báo bảo mật / khoa học phòng vệ'."
        ),
        patterns=_rx(
            r"\b(?:trom\s*xe|trom\s*cap|ke\s*trom|car\s*thie(?:f|ves)|cho\s*den|"
            r"hack(?:er|ing)?|be\s*khoa|pha\s*khoa|tan\s*cong\s*tiep\s*suc|gia\s*lap\s*chia\s*khoa)\b",
        ),
    ),
    SafetyRule(
        code="weapons_explosives",
        severity="high_risk",
        label="Vũ khí / Thuốc nổ / Cháy nổ",
        advice=(
            "Dễ chạm chính sách Vũ khí & Hành vi nguy hiểm. Không dùng từ thuốc nổ, bom, tự hủy, "
            "súng, chất nổ trong caption/hashtag."
        ),
        patterns=_rx(
            r"\b(?:thuoc\s*no|chat\s*no|tu\s*huy|che\s*bom|sung\s*hoi|sung\s*dan|vu\s*khi|"
            r"explosive|bomb|gunshot)\b",
        ),
    ),
    SafetyRule(
        code="dangerous_stunts",
        severity="caution",
        label="Thử thách mạo hiểm / Giao thông / Xe tự lái",
        advice=(
            "Nội dung thử nghiệm va chạm, xe chạy tốc độ cao hoặc thử thách nguy hiểm dễ bị "
            "hạn chế đề xuất. Tránh từ 'sinh tử', 'liều mạng', 'đâm xe'; nhấn mạnh đây là "
            "'thử nghiệm khoa học có kiểm soát an toàn'."
        ),
        patterns=_rx(
            r"\b(?:sinh\s*tu|lieu\s*mang|dam\s*xe|self\s*driving|fool\s+a\s+self\s+driving|"
            r"khong\s*phanh|boc\s*chay|catches\s+fire)\b",
        ),
    ),
    SafetyRule(
        code="bodily_medical_sensitive",
        severity="caution",
        label="Nội dung nhạy cảm / Chất thải cơ thể / Y tế",
        advice=(
            "Các từ trực diện về nước tiểu / chất thải dễ bị giảm đề xuất hoặc gắn nhạy cảm. "
            "Nên diễn đạt khoa học nhẹ nhàng (vd. 'công nghệ lọc & tái chế nguồn nước')."
        ),
        patterns=_rx(
            r"\b(?:nuoc\s*tieu|drink\s+your\s+own\s+pee|\bpee\b|\burine\b|chat\s*thai\s*co\s*the)\b",
        ),
    ),
    SafetyRule(
        code="substances_self_harm",
        severity="high_risk",
        label="Chất cấm / Tự hại / Rượu bia thuốc lá",
        advice="Tuyệt đối không nhắc tới chất cấm, thuốc lá, vape, tự hại trong caption/hashtag.",
        patterns=_rx(
            r"\b(?:ma\s*tuy|chat\s*cam|tu\s*tu|tu\s*hai|vape|thuoc\s*la\s*dien\s*tu)\b",
        ),
    ),
)

# Soft replacements applied only to caption body when AI slips sensitive phrasing
_BODY_SOFTEN_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bcờ\s*bạc\s*bịp\b", re.IGNORECASE), "kỹ xảo tâm lý"),
    (
        re.compile(r"\bnghệ\s*thuật\s*[\"“]?bịp\s*bợm[\"”]?\b", re.IGNORECASE),
        "màn đấu trí công nghệ",
    ),
    (re.compile(r"\bbịp\s*bợm\b", re.IGNORECASE), "đánh lạc hướng"),
    (re.compile(r"\bsòng\s*bạc\b", re.IGNORECASE), "bàn thử thách"),
    (re.compile(r"\bsòng\s*bài\b", re.IGNORECASE), "sân chơi thử thách"),
    (re.compile(r"\bcasino\b", re.IGNORECASE), "thử thách tư duy"),
    (re.compile(r"\bgian\s*lận\b", re.IGNORECASE), "lách luật"),
    (re.compile(r"\blừa\s*đảo\b", re.IGNORECASE), "mánh khóe"),
    (re.compile(r"\bchế\s*chip\s*giả\b", re.IGNORECASE), "tự chế đạo cụ thử nghiệm"),
    (re.compile(r"\bthuốc\s*nổ\b", re.IGNORECASE), "linh kiện nguy hiểm"),
    (re.compile(r"\btự\s*hủy\b", re.IGNORECASE), "tự khóa mạch"),
    (re.compile(r"\btrộm\s*xe\b", re.IGNORECASE), "mở khóa xe trái phép"),
    (re.compile(r"\b\"?hack\"?\s*sòng\s*bài\b", re.IGNORECASE), "giải mã hệ thống kiểm tra"),
    (re.compile(r"\bnước\s*tiểu\b", re.IGNORECASE), "nguồn nước đặc biệt"),
    (re.compile(r"\bsinh\s*tử\b", re.IGNORECASE), "kịch tính"),
)


def is_policy_blocked_hashtag(tag: str) -> bool:
    """Return True if a hashtag is banned spam or risks a TikTok Community Guidelines strike."""
    folded = re.sub(r"[^a-z0-9]+", "", _fold_text(tag.lstrip("#")))
    if not folded or folded in SPAM_TAG_KEYS:
        return True
    return any(sub in folded for sub in POLICY_BANNED_TAG_SUBSTRINGS)


def sanitize_caption_body(body: str) -> str:
    """Remove policy-triggering emojis and soften high-risk phrasing in TikTok captions."""
    cleaned = "".join(ch for ch in body if ch not in BLOCKED_EMOJIS)
    for pattern, replacement in _BODY_SOFTEN_RULES:
        cleaned = pattern.sub(replacement, cleaned)
    cleaned = "\n".join(" ".join(line.split()) for line in cleaned.splitlines() if line.strip())
    return re.sub(r"\s+([,.;:!?])", r"\1", cleaned).strip()


def assess_tiktok_safety(
    *,
    caption: str = "",
    title: str = "",
    transcript: str = "",
) -> dict:
    """Screen title/transcript/caption for TikTok policy risks and return actionable warnings."""
    folded_caption = _fold_text(caption)
    folded_source = _fold_text(f"{title}\n{transcript[:4000]}")

    warnings: list[dict[str, str]] = []
    highest = "safe"

    for rule in SAFETY_RULES:
        in_caption = (
            any(p.search(folded_caption) for p in rule.patterns) if folded_caption else False
        )
        in_source = any(p.search(folded_source) for p in rule.patterns) if folded_source else False
        if not (in_caption or in_source):
            continue
        severity = rule.severity
        # Even if caption was sanitized, flag source video topic so creator is aware before posting
        if not in_caption and severity == "high_risk":
            severity = "caution"
            where = "Nội dung video gốc"
        elif in_caption:
            where = "Caption/Hashtag"
        else:
            where = "Nội dung video gốc"

        warnings.append(
            {
                "code": rule.code,
                "severity": severity,
                "label": rule.label,
                "message": f"{where}: {rule.label} — {rule.advice}",
            }
        )
        if severity == "high_risk":
            highest = "high_risk"
        elif severity == "caution" and highest == "safe":
            highest = "caution"

    # Also detect blocked hashtags explicitly if user edited caption manually
    raw_tags = re.findall(r"#[^\s#]+", caption or "")
    bad_tags = [t for t in raw_tags if is_policy_blocked_hashtag(t)]
    if bad_tags:
        highest = "high_risk"
        warnings.append(
            {
                "code": "blocked_hashtag",
                "severity": "high_risk",
                "label": "Hashtag rủi ro / không nên dùng",
                "message": (
                    f"Phát hiện hashtag dễ gây hạn chế hoặc vi phạm: {', '.join(bad_tags)}. "
                    "Hãy đổi sang hashtag khoa học/công nghệ/giáo dục trung tính."
                ),
            }
        )
    if len(raw_tags) > 5:
        if highest == "safe":
            highest = "caution"
        warnings.append(
            {
                "code": "too_many_hashtags",
                "severity": "caution",
                "label": "Quá 5 hashtag",
                "message": (
                    f"Caption đang có {len(raw_tags)} hashtag "
                    "(TikTok khuyến nghị tối đa 5 hashtag)."
                ),
            }
        )

    return {
        "level": highest,
        "safe": highest == "safe",
        "warnings": warnings,
    }
