"""Shared identifiers and controls for the Vietnamese Clear voice."""

HTX_CLEAR_VOICE = "vi-preset:htx_clear_250"
HTX_CLEAR_BASE_HZ = 250
HTX_CLEAR_SOURCE_PITCH = 0.915


def clear_target_hz(offset_hz: int) -> int:
    return HTX_CLEAR_BASE_HZ + max(-20, min(20, offset_hz))
