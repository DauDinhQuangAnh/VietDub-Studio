"""Catalog and helpers for local offline Vietnamese male TTS voices.

Supports two CPU-friendly ONNX Runtime engines with zero PyTorch requirement:
- ZeroTTS ONNX (4 male voices: Tien Dat, Gia Huy, Quang Minh, Huu Duc)
- VieNeu-TTS v3 Turbo ONNX INT8 (4 male voices: Thai Son, Thanh Binh, Hai Dang, Thien Minh)
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LocalVoiceSpec:
    id: str
    engine: str  # "zerotts" | "vieneu"
    model_voice: str
    name: str
    label: str
    style: str
    legacy_id: str


LOCAL_ENGINES: dict[str, str] = {
    "zerotts": "ZeroTTS",
    "vieneu": "VieNeu v3 Turbo",
}

DEFAULT_LOCAL_ZEROTTS_VOICE = "local:tien-dat"
DEFAULT_LOCAL_VIENEU_VOICE = "local:thai-son"
DEFAULT_VOICE = DEFAULT_LOCAL_ZEROTTS_VOICE
OUTPUT_SAMPLE_RATE = 24000
SAMPLE_SENTENCE_VI = "Xin chào, đây là giọng đọc thử của công cụ lồng tiếng."

LOCAL_VOICE_SPECS: tuple[LocalVoiceSpec, ...] = (
    LocalVoiceSpec(
        id="local:tien-dat",
        engine="zerotts",
        model_voice="tiendat",
        name="Tiến Đạt",
        label="Tiến Đạt — ZeroTTS Offline (nam)",
        style="Offline ZeroTTS · giọng nam tự nhiên, rõ chữ, giàu cảm xúc",
        legacy_id="lab:tien-dat",
    ),
    LocalVoiceSpec(
        id="local:thai-son",
        engine="vieneu",
        model_voice="Thái Sơn",
        name="Thái Sơn",
        label="Thái Sơn — VieNeu v3 Turbo Offline (nam)",
        style="Offline VieNeu v3 Turbo · giọng nam sáng, nhịp nhanh gọn",
        legacy_id="lab:thai-son",
    ),
    LocalVoiceSpec(
        id="local:gia-huy",
        engine="zerotts",
        model_voice="giahuy",
        name="Gia Huy",
        label="Gia Huy — ZeroTTS Offline (nam)",
        style="Offline ZeroTTS · giọng nam trẻ trung, mượt mà",
        legacy_id="lab:gia-huy",
    ),
    LocalVoiceSpec(
        id="local:quang-minh",
        engine="zerotts",
        model_voice="quangminh",
        name="Quang Minh",
        label="Quang Minh — ZeroTTS Offline (nam)",
        style="Offline ZeroTTS · giọng nam chững chạc, truyền cảm",
        legacy_id="lab:quang-minh",
    ),
    LocalVoiceSpec(
        id="local:huu-duc",
        engine="zerotts",
        model_voice="huuduc",
        name="Hữu Đức",
        label="Hữu Đức — ZeroTTS Offline (nam)",
        style="Offline ZeroTTS · giọng nam trầm ấm, kể chuyện",
        legacy_id="lab:huu-duc",
    ),
    LocalVoiceSpec(
        id="local:thanh-binh",
        engine="vieneu",
        model_voice="Thanh Bình",
        name="Thanh Bình",
        label="Thanh Bình — VieNeu v3 Turbo Offline (nam)",
        style="Offline VieNeu v3 Turbo · giọng nam điềm đạm, rõ ràng",
        legacy_id="lab:thanh-binh",
    ),
    LocalVoiceSpec(
        id="local:hai-dang",
        engine="vieneu",
        model_voice="Hải Đăng",
        name="Hải Đăng",
        label="Hải Đăng — VieNeu v3 Turbo Offline (nam)",
        style="Offline VieNeu v3 Turbo · giọng nam khỏe khoắn, review công nghệ",
        legacy_id="lab:hai-dang",
    ),
    LocalVoiceSpec(
        id="local:thien-minh",
        engine="vieneu",
        model_voice="Thiện Minh",
        name="Thiện Minh",
        label="Thiện Minh — VieNeu v3 Turbo Offline (nam)",
        style="Offline VieNeu v3 Turbo · giọng nam ấm áp, thuyết minh",
        legacy_id="lab:thien-minh",
    ),
)

LOCAL_VOICES: dict[str, LocalVoiceSpec] = {spec.id: spec for spec in LOCAL_VOICE_SPECS}
_LEGACY_TO_LOCAL: dict[str, str] = {spec.legacy_id: spec.id for spec in LOCAL_VOICE_SPECS}


def normalize_local_voice_id(voice: str | None) -> str | None:
    """Map legacy `lab:*` voice IDs to production `local:*` IDs."""
    if not voice or not isinstance(voice, str):
        return voice
    return _LEGACY_TO_LOCAL.get(voice, voice)


def local_voice_spec(voice: str | None) -> LocalVoiceSpec | None:
    normalized = normalize_local_voice_id(voice)
    if not normalized:
        return None
    return LOCAL_VOICES.get(normalized)


def is_local_voice(voice: str | None) -> bool:
    return local_voice_spec(voice) is not None


def local_voice_engine(voice: str | None) -> str | None:
    spec = local_voice_spec(voice)
    return spec.engine if spec is not None else None


def local_voice_options() -> dict[str, str]:
    """Return `{display_label: voice_id}` ordered for the Vietnamese voice catalog."""
    return {spec.label: spec.id for spec in LOCAL_VOICE_SPECS}


def local_voice_styles() -> dict[str, str]:
    """Return `{voice_id: style_description}` for UI cards."""
    return {spec.id: spec.style for spec in LOCAL_VOICE_SPECS}


VOICE_OPTIONS: dict[str, dict[str, str]] = {
    "vi": local_voice_options(),
}


def default_voice(language: str = "vi") -> str:
    if language != "vi":
        raise ValueError(f"Chỉ hỗ trợ giọng lồng tiếng Tiếng Việt offline (nhận '{language}').")
    return DEFAULT_VOICE


def voice_catalog(language: str = "vi") -> list[dict]:
    """Danh sách 8 giọng nam Tiếng Việt offline (ZeroTTS & VieNeu v3 Turbo) cho UI."""
    if language != "vi":
        raise ValueError(f"Chỉ hỗ trợ giọng lồng tiếng Tiếng Việt offline (nhận '{language}').")
    return [
        {
            "label": spec.label,
            "id": spec.id,
            "gender": "nam",
            "style": spec.style,
            "recommended": True,
        }
        for spec in LOCAL_VOICE_SPECS
    ]
