"""Metadata cho wizard FE: ngon ngu, danh sach giong (kem de xuat/style),
nghe thu giong (goi edge-tts dong bo, can internet).
"""

from fastapi import APIRouter, HTTPException, Response

from api.api_schemas import SubtitleAnimationPresetOut, VoiceSampleIn
from pipeline.infrastructure.edge_tts import synthesize_sample, voice_catalog
from pipeline.infrastructure.nllb_translator import (
    NLLB_LANGUAGE_CODES,
    SUPPORTED_LANGUAGES,
)

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get("/languages")
def languages() -> dict:
    return {
        "targets": SUPPORTED_LANGUAGES,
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
        audio = synthesize_sample(body.language, body.voice, body.rate_percent, body.pitch_hz)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Không tạo được mẫu giọng. Hãy kiểm tra kết nối Internet. Chi tiết: {exc}",
        ) from exc
    return Response(content=audio, media_type="audio/mpeg")


@router.get("/pronunciation-domains")
def pronunciation_domains() -> list[dict]:
    from pipeline.application.pronunciation import list_available_domains

    return list_available_domains()


@router.get("/subtitle-animations", response_model=list[SubtitleAnimationPresetOut])
def subtitle_animations() -> list[dict[str, str]]:
    from pipeline.export.subtitle_export import SUBTITLE_ANIMATION_PRESETS

    return SUBTITLE_ANIMATION_PRESETS
