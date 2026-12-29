"""Versioned options shared by the web API, batch adapter and worker."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from pipeline.domain.local_voices import (
    DEFAULT_LOCAL_ZEROTTS_VOICE,
    is_local_voice,
    normalize_local_voice_id,
)


class Options(BaseModel):
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)


class Download(Options):
    url: str
    quality: Literal["best", "1080p", "720p", "480p"] = "best"
    title: str | None = None
    uploader: str | None = None

    @field_validator("uploader")
    @classmethod
    def normalize_uploader(cls, value: str | None) -> str | None:
        return " ".join((value or "").split()) or None


class Source(Options):
    trim_seconds: int | None = Field(None, ge=0)
    source_language: str | None = None
    input_mode: Literal["download", "upload"] | None = None
    download: Download | None = None


class Dubbing(Options):
    enabled: bool = True
    target_language: str = Field("vi", pattern=r"^[a-zA-Z0-9_-]{1,24}$")
    voice: str | None = DEFAULT_LOCAL_ZEROTTS_VOICE
    rate_percent: int = 5
    pitch_hz: int = 0
    prefer_quality: bool = False
    custom_voice_id: str | None = None

    @model_validator(mode="before")
    @classmethod
    def language_default(cls, v):
        if not isinstance(v, dict):
            return v
        normalized_voice = normalize_local_voice_id(v.get("voice"))
        if normalized_voice != v.get("voice"):
            v = {**v, "voice": normalized_voice}
        if v.get("target_language", "vi") != "vi":
            return {"voice": None, "rate_percent": 0, "pitch_hz": 0, "prefer_quality": False, **v}
        voice = v.get("voice")
        if not is_local_voice(voice):
            # Ánh xạ giọng đám mây / HTX Clear cũ về giọng offline mặc định (tương thích ngược).
            return {
                **v,
                "voice": DEFAULT_LOCAL_ZEROTTS_VOICE,
                "pitch_hz": 0,
                "prefer_quality": False,
            }
        return {**v, "pitch_hz": 0, "prefer_quality": False}


class Translation(Options):
    glossary: str = ""
    pronunciation: str = ""
    pronunciation_domains: list[str] = ["it", "hardware"]
    max_chars_per_line: int = Field(42, ge=1, le=500)
    max_lines: int = Field(2, ge=1, le=20)


class SubtitleStyleConfig(Options):
    font: str = "Be Vietnam Pro"
    font_size: int = Field(48, gt=0)
    text_color: str = "#FFFFFF"
    background_color: str = "#000000"
    outline_width: float = 3.5
    position_x: float = 50
    position_y: float = 70
    opaque_box: bool = False
    background_opacity: float = 0.5
    animation: Literal[
        "classic", "karaoke_pop", "hormozi_bold", "typewriter_tech", "cinema_fade", "neon_glow"
    ] = "classic"
    highlight_color: str = "#FACC15"
    box_width_pct: float = 94
    font_weight: Literal["auto", "normal", "bold"] = "bold"
    italic: bool = False
    uppercase: bool = False

    @field_validator("animation", mode="before")
    @classmethod
    def legacy(cls, v):
        return "karaoke_pop" if v == "pop_scale" else v


class Subtitle(Options):
    burn_in: bool = False
    style: SubtitleStyleConfig = SubtitleStyleConfig()


class Audio(Options):
    original_volume: float = 0.1
    dub_volume: float = 1
    ducking: bool = False
    broadcast_mastering: bool = True
    preserve_original_music: bool = False
    original_music_volume: float = Field(1.0, ge=0, le=1.25)
    original_music_ducking: bool = False


class Output(Options):
    format: Literal["mp4", "mkv"] = "mp4"
    quality: Literal["fast", "balanced", "high"] = "balanced"


class TikTok(Options):
    auto_publish: bool = False
    mode: Literal["inbox"] = "inbox"
    privacy_level: Literal["SELF_ONLY"] = "SELF_ONLY"
    convert_vertical: bool = True
    title: str = ""

    @model_validator(mode="before")
    @classmethod
    def sandbox(cls, v):
        if isinstance(v, dict) and not v.get("auto_publish"):
            return {**v, "mode": "inbox", "privacy_level": "SELF_ONLY"}
        return v


class Meta(Options):
    version: int = 1
    parent_job_id: str | None = None
    root_job_id: str | None = None
    parent_filename: str | None = None
    recreated_at: str | None = None


class JobOptions(Options):
    schema_version: Literal[1] = 1
    execution_mode: Literal["GPU_LOCAL"] = "GPU_LOCAL"
    source: Source = Source()
    dubbing: Dubbing = Dubbing()
    translation: Translation = Translation()
    subtitle: Subtitle = Subtitle()
    audio: Audio = Audio()
    output: Output = Output()
    tiktok: TikTok = TikTok()
    meta: Meta = Meta()

    @field_validator("execution_mode", mode="before")
    @classmethod
    def coerce_gpu_local(cls, value):
        if value in (None, "", "CLOUD_FREE_API", "GPU_LOCAL"):
            return "GPU_LOCAL"
        return value


def normalize_options(raw, *, disarm=False):
    if disarm and isinstance(raw, dict) and isinstance(raw.get("tiktok"), dict):
        raw = {**raw, "tiktok": {**raw["tiktok"], "auto_publish": False}}
    data = JobOptions.model_validate(raw).model_dump()
    data.pop("hook", None)
    data.pop("background_music", None)
    data["source"].pop("trim_end_seconds", None)
    download = data["source"].get("download")
    if download is not None and download.get("uploader") is None:
        download.pop("uploader", None)
    for key in ("download", "input_mode"):
        if data["source"].get(key) is None:
            data["source"].pop(key, None)
    return data
