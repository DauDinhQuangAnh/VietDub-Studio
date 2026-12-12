"""Quy tắc phát âm tùy chỉnh cho giọng đọc lồng tiếng (TTS) - CHỈ ảnh hưởng
audio, KHÔNG đổi chữ hiển thị trên phụ đề xuất ra.

Hỗ trợ nạp theo LĨNH VỰC / CHUYÊN NGÀNH (IT, Medical, Finance, Gaming, Marketing, Hardware)
từ các file JSON riêng biệt trong `pipeline/infrastructure/pronunciation_domains/`.
"""

import json
import re
from pathlib import Path

_INFRA_DIR = Path(__file__).resolve().parent.parent / "infrastructure"
_DEFAULT_GLOSSARY_PATH = _INFRA_DIR / "pronunciation_glossary.json"
_DOMAINS_DIR = _INFRA_DIR / "pronunciation_domains"

DOMAIN_METADATA = [
    {
        "id": "it",
        "label": "CNTT / Lập trình / AI",
        "icon": "💻",
        "category": "Công nghệ & Khoa học",
    },
    {
        "id": "hardware",
        "label": "Công nghệ / Phần cứng / Ô tô",
        "icon": "🚗",
        "category": "Công nghệ & Khoa học",
    },
    {
        "id": "medical",
        "label": "Y tế / Dược / Sức khỏe",
        "icon": "🩺",
        "category": "Công nghệ & Khoa học",
    },
    {
        "id": "finance",
        "label": "Tài chính / Ngân hàng / Crypto",
        "icon": "📈",
        "category": "Kinh doanh & Đời sống",
    },
    {
        "id": "marketing",
        "label": "Marketing / E-Commerce",
        "icon": "🛍️",
        "category": "Kinh doanh & Đời sống",
    },
    {
        "id": "realestate",
        "label": "Bất động sản / Kiến trúc",
        "icon": "🏢",
        "category": "Kinh doanh & Đời sống",
    },
    {
        "id": "education",
        "label": "Giáo dục / Học thuật / Du học",
        "icon": "🎓",
        "category": "Kinh doanh & Đời sống",
    },
    {
        "id": "gaming",
        "label": "Gaming / Esports / Streamer",
        "icon": "🎮",
        "category": "Giải trí & Thể thao",
    },
    {
        "id": "sports",
        "label": "Thể thao / Fitness / Gym",
        "icon": "⚽",
        "category": "Giải trí & Thể thao",
    },
    {
        "id": "cinema",
        "label": "Điện ảnh / Phim ảnh / Music",
        "icon": "🎬",
        "category": "Giải trí & Thể thao",
    },
    {
        "id": "fashion",
        "label": "Thời trang / Làm đẹp / Skincare",
        "icon": "💄",
        "category": "Văn hóa & Đời sống",
    },
    {
        "id": "culinary",
        "label": "Ẩm thực / Nấu ăn / Nhà hàng",
        "icon": "☕",
        "category": "Văn hóa & Đời sống",
    },
]


def list_available_domains() -> list[dict[str, str]]:
    """Trả về danh sách tất cả các chuyên ngành có sẵn từ điển."""
    return DOMAIN_METADATA


def load_default_pronunciation(language: str) -> dict[str, str]:
    if not _DEFAULT_GLOSSARY_PATH.exists():
        return {}
    data = json.loads(_DEFAULT_GLOSSARY_PATH.read_text(encoding="utf-8"))
    return dict(data.get(language, {}))


def load_domain_pronunciation(domain_id: str) -> dict[str, str]:
    domain_file = _DOMAINS_DIR / f"{domain_id}.json"
    if not domain_file.exists():
        return {}
    return json.loads(domain_file.read_text(encoding="utf-8"))


def parse_pronunciation_overrides(text: str) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        term, _, pronunciation = line.partition("=")
        term, pronunciation = term.strip(), pronunciation.strip()
        if term and pronunciation:
            overrides[term] = pronunciation
    return overrides


def resolve_pronunciation_glossary(
    language: str,
    overrides_text: str = "",
    selected_domains: list[str] | None = None,
) -> dict[str, str]:
    merged: dict[str, str] = {}

    # 1. Nạp từ điển chung
    for k, v in load_default_pronunciation(language).items():
        merged[k.lower()] = v

    # 2. Nạp từ điển các chuyên ngành được chọn (ít nhất nạp 'it' làm mặc định nếu không chọn)
    domains = selected_domains or ["it"]
    for dom in domains:
        for k, v in load_domain_pronunciation(dom).items():
            merged[k.lower()] = v

    # 3. Nạp override thủ công từ textarea (ghi đè cao nhất)
    for k, v in parse_pronunciation_overrides(overrides_text).items():
        merged[k.lower()] = v

    return merged


# Cac tu viet tat ngan (<=4 ky tu) de trung voi tu tieng Viet thong dung
# ("ai", "ba", "sa", "vi", "ti", "co", "do", "bo", "go", "c", "r"...) ->
# CHI duoc phep phien am khi xuat hien o dang VIET HOA TOAN BO (vd. "AI", "BA"),
# tuyet doi KHONG cham vao chu thuong hoac chu dau cau tieng Viet ("ai", "Ai", "ba").
_UPPERCASE_ONLY_TERMS = frozenset(
    {
        "ai",
        "ba",
        "sa",
        "it",
        "ui",
        "ux",
        "io",
        "ic",
        "ip",
        "os",
        "vm",
        "pm",
        "po",
        "qa",
        "qc",
        "ml",
        "dl",
        "cv",
        "ci",
        "cd",
        "vc",
        "wb",
        "be",
        "fe",
        "hr",
        "pr",
        "go",
        "vi",
        "ti",
        "co",
        "do",
        "bo",
        "so",
        "c",
        "r",
        "nm",
    }
)

_UNIT_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    # Sua dau phay lo lung truoc don vi (vd. "73, tỷ" -> "73 tỷ")
    (re.compile(r"(\d+)\s*,\s+(tỷ|triệu|nghìn|ngàn|phần trăm)\b", re.IGNORECASE), r"\1 \2"),
    # Don vi ban dan & hieu nang dinh lien so (phan biet nm vs Nm)
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*nm\b"), r"\1 na nô mét"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*Nm\b"), r"\1 niu tơn mét"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*TB/s\b", re.IGNORECASE), r"\1 tê ra bai trên giây"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*GB/s\b", re.IGNORECASE), r"\1 gi ga bai trên giây"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*MB/s\b", re.IGNORECASE), r"\1 mê ga bai trên giây"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*TB\b"), r"\1 tê ra bai"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*GB\b"), r"\1 gi ga bai"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*MB\b"), r"\1 mê ga bai"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*GHz\b", re.IGNORECASE), r"\1 gi ga héc"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*MHz\b", re.IGNORECASE), r"\1 mê ga héc"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*mAh\b", re.IGNORECASE), r"\1 mi li am pe giờ"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*ms\b"), r"\1 mi li giây"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*kW\b"), r"\1 ki lô oát"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*W\b"), r"\1 oát"),
    # Ma chip / model AI pho bien
    (re.compile(r"\bH100\b"), "hát một trăm"),
    (re.compile(r"\bH200\b"), "hát hai trăm"),
    (re.compile(r"\bA100\b"), "ây một trăm"),
    (re.compile(r"\bB100\b"), "bê một trăm"),
    (re.compile(r"\bB200\b"), "bê hai trăm"),
    (re.compile(r"\bGB200\b"), "gi bi hai trăm"),
    (re.compile(r"\bM31\b"), "em ba mươi mốt"),
    (re.compile(r"\bTrainium\s*2\b", re.IGNORECASE), "trây ni âm hai"),
    (re.compile(r"\bTrainium\s*3\b", re.IGNORECASE), "trây ni âm ba"),
    (re.compile(r"\bMaia\s*300\b", re.IGNORECASE), "mai a ba trăm"),
    (re.compile(r"\bMaia\s*200\b", re.IGNORECASE), "mai a hai trăm"),
    (re.compile(r"\bTPU\s*v(\d+)\b", re.IGNORECASE), r"ti pi diu vê \1"),
    (re.compile(r"\bHBM3E\b", re.IGNORECASE), "hát bê em ba e"),
    (re.compile(r"\bHBM4\b", re.IGNORECASE), "hát bê em bốn"),
    (re.compile(r"\bHBM3\b", re.IGNORECASE), "hát bê em ba"),
    (re.compile(r"\bN2P\b"), "en hai pi"),
    (re.compile(r"\bN3E\b"), "en ba e"),
    (re.compile(r"\bFP4\b"), "ép pê bốn"),
    (re.compile(r"\bFP8\b"), "ép pê tám"),
    (re.compile(r"\bFP16\b"), "ép pê mười sáu"),
    (re.compile(r"\bBF16\b"), "bi ép mười sáu"),
]


def normalize_tech_units_for_speech(text: str) -> str:
    """Chuan hoa cac cum so + don vi ky thuat (3nm, 18 TB/s, H100, Trainium2...)
    va sua dau phay lo lung truoc khi ap tu dien phat am TTS.
    """
    for pattern, repl in _UNIT_REPLACEMENTS:
        text = pattern.sub(repl, text)
    return text


def apply_pronunciation(text: str, glossary: dict[str, str]) -> str:
    """Ap dung bang phat am TTS trong DUNG 1 LUOT (single-pass regex) de:
    1. Tuyet doi khong xay ra thay the day chuyen (vd. API -> ây pi ai,
       khong bi bien thanh 'ây pi ây ai').
    2. Phan biet HOA/thuong cho cac tu viet tat ngan de khong doc nham
       tu tieng Viet ('ai', 'ba', 'sa'...).
    """
    if not text:
        return text
    text = normalize_tech_units_for_speech(text)
    if not glossary:
        return text

    norm_map: dict[str, str] = {}
    for k, v in glossary.items():
        cleaned = k.strip()
        if cleaned and v:
            norm_map[cleaned.lower()] = v
    if not norm_map:
        return text

    # Sap xep tu dai -> ngan de cum tu dai ('Silicon IP', 'Faraday Technology')
    # luon duoc uu tien khop truoc tu con.
    ordered_terms = sorted(norm_map.keys(), key=len, reverse=True)
    combined = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(t) for t in ordered_terms) + r")(?!\w)",
        flags=re.IGNORECASE,
    )

    def _replace(match: re.Match[str]) -> str:
        raw = match.group(0)
        key = raw.lower()
        if key in _UPPERCASE_ONLY_TERMS:
            # Chi phien am khi tu goc VIET HOA (vd. AI, BA, IC, IP, NRE)
            # Ngoai le: 'nm' viet thuong dung doc lap van giu nguyen.
            if key == "nm":
                return "na nô mét" if raw == "nm" else "niu tơn mét"
            if not raw.isupper():
                return raw
        return norm_map[key]

    return combined.sub(_replace, text)
