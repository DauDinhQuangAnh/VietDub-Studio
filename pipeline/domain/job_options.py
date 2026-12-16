"""Versioned options shared by the web API, batch adapter and worker."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Giong tieng Viet KHOA CUNG theo yeu cau nguoi dung: NamMinh preset "Review Cong Nghe TikTok",
# toc do +8%, cao do +10Hz. Moi cau hinh (moi, cu, API, nghe thu) deu bi ep ve dung gia tri nay.
LOCKED_VI_VOICE = "vi-preset:tiktok_review"
LOCKED_VI_RATE_PERCENT = 8
LOCKED_VI_PITCH_HZ = 10


def locked_voice_settings(
    language: str | None, voice: str | None, rate_percent: int, pitch_hz: int
) -> tuple[str | None, int, int]:
    """(giong, toc do, cao do) se dung that: tieng Viet luon la giong khoa cung."""
    if (language or "vi") == "vi":
        return LOCKED_VI_VOICE, LOCKED_VI_RATE_PERCENT, LOCKED_VI_PITCH_HZ
    return voice, rate_percent, pitch_hz


class Options(BaseModel):
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)


class Download(Options):
    url: str
    quality: Literal["best", "1080p", "720p", "480p"] = "best"
    title: str | None = None


class Source(Options):
    trim_seconds: int | None = Field(None, ge=0)
    # Bo X giay cuoi video (vd. 20-40s quang cao sponsor) - khong can nham tong thoi luong.
    trim_end_seconds: float | None = Field(None, ge=0, le=600)
    source_language: str | None = None
    input_mode: Literal["download", "upload"] | None = None
    download: Download | None = None


class Dubbing(Options):
    enabled: bool = True
    target_language: str = Field("vi", pattern=r"^[a-zA-Z0-9_-]{1,24}$")
    voice: str | None = LOCKED_VI_VOICE
    rate_percent: int = LOCKED_VI_RATE_PERCENT
    pitch_hz: int = LOCKED_VI_PITCH_HZ
    custom_voice_id: str | None = None

    @model_validator(mode="before")
    @classmethod
    def language_default(cls, v):
        if isinstance(v, dict) and v.get("target_language", "vi") != "vi":
            return {"voice": None, "rate_percent": 0, "pitch_hz": 0, **v}
        return v

    @model_validator(mode="after")
    def lock_vietnamese_voice(self):
        # Cau hinh cu (vd. gemini:Fenrir, +6%) van parse duoc, chi bi ep ve giong khoa cung.
        self.voice, self.rate_percent, self.pitch_hz = locked_voice_settings(
            self.target_language, self.voice, self.rate_percent, self.pitch_hz
        )
        return self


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
    outline_width: float = 2
    position_x: float = 50
    position_y: float = 90
    opaque_box: bool = False
    background_opacity: float = 0.5
    animation: Literal[
        "classic", "karaoke_pop", "hormozi_bold", "typewriter_tech", "cinema_fade", "neon_glow"
    ] = "classic"
    highlight_color: str = "#FACC15"
    box_width_pct: float = 84
    font_weight: Literal["auto", "normal", "bold"] = "auto"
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
    original_volume: float = 0.12
    dub_volume: float = 1
    ducking: bool = True
    broadcast_mastering: bool = True
    preserve_original_music: bool = False
    original_music_volume: float = Field(0.95, ge=0, le=1.25)
    original_music_ducking: bool = True


class BackgroundMusicConfig(Options):
    enabled: bool = False
    filename: str | None = None
    stored_name: str | None = None
    volume: float = 0.22
    ducking: bool = True
    ducking_strength: Literal["light", "medium", "strong"] = "medium"
    trim_start_sec: float = 0
    trim_end_sec: float | None = None
    loop: bool = True
    insert_at_sec: float = 0
    fade_in_sec: float = 1.5
    fade_out_sec: float = 2.5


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


def _clean_text(value):
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text or None


class Hook(Options):
    """Hook 3 giay dau: cat dau tinh, ghep teaser thanh pham va cau mo dau.

    Mac dinh tat toan bo de moi job_config.json cu (khong co nhom `hook`) giu nguyen hanh vi.
    """

    trim_leading_silence: bool = False
    teaser_mode: Literal["off", "auto", "manual"] = "off"
    teaser_duration_sec: float = Field(2.2, ge=1.5, le=3.0)
    teaser_start_sec: float | None = Field(None, ge=0)
    teaser_badge_text: str | None = Field(None, max_length=60)
    verbal_hook_mode: Literal["off", "auto_viral", "custom"] = "off"
    verbal_hook_text: str | None = Field(None, max_length=160)

    @field_validator("teaser_badge_text", "verbal_hook_text", mode="before")
    @classmethod
    def strip_text(cls, v):
        return _clean_text(v)

    @model_validator(mode="after")
    def required_inputs(self):
        if self.teaser_mode == "manual" and self.teaser_start_sec is None:
            raise ValueError("Chọn mốc giây bắt đầu đoạn teaser khi dùng chế độ thủ công.")
        if self.verbal_hook_mode == "custom" and not self.verbal_hook_text:
            raise ValueError("Nhập câu hook mở đầu khi chọn chế độ tự nhập.")
        return self


class Meta(Options):
    version: int = 1
    parent_job_id: str | None = None
    root_job_id: str | None = None
    parent_filename: str | None = None
    recreated_at: str | None = None


class JobOptions(Options):
    schema_version: Literal[1] = 1
    execution_mode: Literal["CLOUD_FREE_API", "GPU_LOCAL"] = "CLOUD_FREE_API"
    source: Source = Source()
    dubbing: Dubbing = Dubbing()
    translation: Translation = Translation()
    subtitle: Subtitle = Subtitle()
    audio: Audio = Audio()
    background_music: BackgroundMusicConfig = BackgroundMusicConfig()
    output: Output = Output()
    tiktok: TikTok = TikTok()
    hook: Hook = Hook()
    meta: Meta = Meta()


def normalize_options(raw, *, disarm=False):
    if disarm and isinstance(raw, dict) and isinstance(raw.get("tiktok"), dict):
        raw = {**raw, "tiktok": {**raw["tiktok"], "auto_publish": False}}
    data = JobOptions.model_validate(raw).model_dump()
    for key in ("download", "input_mode"):
        if data["source"].get(key) is None:
            data["source"].pop(key, None)
    return data
