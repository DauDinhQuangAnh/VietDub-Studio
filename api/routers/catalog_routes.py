"""Metadata cho wizard FE: ngôn ngữ, danh sách giọng offline Tiếng Việt và nghe thử cục bộ."""

from fastapi import APIRouter, HTTPException, Response

from api.api_schemas import SubtitleAnimationPresetOut, VoiceSampleIn
from pipeline.domain.local_voices import voice_catalog
from pipeline.infrastructure.local_vi_tts import synthesize_sample_with_engine
from pipeline.infrastructure.nllb_translator import NLLB_LANGUAGE_CODES

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get("/languages")
def languages() -> dict:
    return {
        "targets": ["vi"],
        "sources": sorted(NLLB_LANGUAGE_CODES.keys()),
    }


@router.get("/voices/{language}")
def voices(language: str) -> list[dict]:
    try:
        return voice_catalog(language)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/voice-sample")
def voice_sample(body: VoiceSampleIn) -> Response:
    try:
        audio, engine = synthesize_sample_with_engine(
            body.language,
            body.voice,
            body.rate_percent,
            body.pitch_hz,
            engine=body.engine,
            broadcast_mastering=body.broadcast_mastering,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="Không tạo được mẫu giọng offline. Hãy kiểm tra bộ mô hình TTS trên máy.",
        ) from exc
    return Response(content=audio, media_type="audio/mpeg", headers={"X-TTS-Engine": engine})


@router.get("/pronunciation-domains")
def pronunciation_domains() -> list[dict]:
    from pipeline.application.pronunciation import list_available_domains

    return list_available_domains()


@router.get("/subtitle-animations", response_model=list[SubtitleAnimationPresetOut])
def subtitle_animations() -> list[dict[str, str]]:
    from pipeline.export.subtitle_export import SUBTITLE_ANIMATION_PRESETS

    return SUBTITLE_ANIMATION_PRESETS
