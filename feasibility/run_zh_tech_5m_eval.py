"""End-to-end evaluation & benchmark for a 5-minute Chinese tech video.

Runs the exact production pipeline:
  TranscriptionPipeline -> translate_and_export -> dub_and_export
and records per-stage latency, VRAM peak, segment counts, and sample outputs.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

sys.stdout.reconfigure(encoding="utf-8")
load_dotenv()

from pipeline.application.dubbing_workflow import DubRenderOptions, dub_and_export  # noqa: E402
from pipeline.application.pronunciation import resolve_pronunciation_glossary  # noqa: E402
from pipeline.application.transcription_workflow import TranscriptionPipeline  # noqa: E402
from pipeline.application.translation_workflow import translate_and_export  # noqa: E402
from pipeline.export.subtitle_export import FORMAT_WRITERS  # noqa: E402
from pipeline.infrastructure.audio_timing import probe_duration_seconds  # noqa: E402
from pipeline.infrastructure.groq_transcriber import CloudGroqTranscriber  # noqa: E402
from pipeline.pipeline_settings import PipelineConfig  # noqa: E402


def _vram_peak_mb() -> float | None:
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.synchronize()
            return round(torch.cuda.max_memory_allocated() / (1024**2), 1)
    except Exception:
        pass
    return None


def _reset_vram_peak() -> None:
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
    except Exception:
        pass


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    input_video = root / "feasibility" / "samples" / "zh_tech_5m.mp4"
    out_dir = root / "storage" / "eval_zh_tech_5m"
    work_dir = out_dir / "_work"
    out_dir.mkdir(parents=True, exist_ok=True)

    config = PipelineConfig.from_env()
    print(
        f"[CONFIG] device={config.device} | whisper={config.whisper_model} "
        f"({config.whisper_compute_type}) | mode={config.execution_mode}"
    )

    stage_times: dict[str, float] = {}
    stage_vram: dict[str, float | None] = {}
    current_stage = {"name": None, "t0": time.perf_counter()}

    def on_stage(name: str) -> None:
        now = time.perf_counter()
        prev = current_stage["name"]
        if prev is not None:
            stage_times[prev] = round(now - current_stage["t0"], 2)
            stage_vram[prev] = _vram_peak_mb()
            print(f"[STAGE DONE] {prev}: {stage_times[prev]}s | VRAM peak: {stage_vram[prev]} MB")
        _reset_vram_peak()
        current_stage["name"] = name
        current_stage["t0"] = now
        print(f"[STAGE START] {name}...")

    t_total_0 = time.perf_counter()
    stem = input_video.stem

    transcriber_factory = lambda: CloudGroqTranscriber(language="zh")  # noqa: E731
    pipeline = TranscriptionPipeline(
        config=config,
        work_dir=work_dir,
        transcriber_factory=transcriber_factory,
    )
    segments, detected_lang = pipeline.run(input_video, on_stage=on_stage)

    # Flush last transcription stage
    on_stage("export_source_subs")
    for fmt, writer in FORMAT_WRITERS.items():
        (out_dir / f"{stem}.{fmt}").write_text(writer(segments), encoding="utf-8")

    # Stage: Translate
    on_stage("translate")
    translated = translate_and_export(
        segments=segments,
        source_language=detected_lang,
        target_language="vi",
        device=config.device,
        out_dir=out_dir,
        stem=stem,
        glossary_text="英伟达 = NVIDIA\n微软 = Microsoft\n大模型 = mô hình ngôn ngữ lớn",
        max_chars_per_line=42,
        max_lines=2,
    )

    # Stage: Dub
    on_stage("dub")
    dub_options = DubRenderOptions(
        voice="vi-VN-NamMinhNeural",
        rate_percent=0,
        pitch_hz=0,
        original_volume=0.12,
        dub_volume=1.0,
        ducking=True,
        output_format="mp4",
        burn_subtitles=False,
        pronunciation=resolve_pronunciation_glossary("vi", "", ["it", "hardware"]),
    )
    output_video = dub_and_export(
        segments=translated,
        target_language="vi",
        source_video=input_video,
        work_dir=work_dir,
        out_dir=out_dir,
        stem=stem,
        options=dub_options,
    )

    # Flush dub stage
    now = time.perf_counter()
    stage_times["dub"] = round(now - current_stage["t0"], 2)
    stage_vram["dub"] = _vram_peak_mb()
    print(f"[STAGE DONE] dub: {stage_times['dub']}s | VRAM peak: {stage_vram['dub']} MB")

    total_elapsed = round(time.perf_counter() - t_total_0, 2)
    in_dur = probe_duration_seconds(input_video)
    out_dur = probe_duration_seconds(output_video)

    summary = {
        "input_video": str(input_video),
        "output_video": str(output_video),
        "input_duration_sec": round(in_dur, 2),
        "output_duration_sec": round(out_dur, 2),
        "output_size_mb": round(output_video.stat().st_size / (1024**2), 2),
        "detected_language": detected_lang,
        "source_segments_count": len(segments),
        "translated_segments_count": len(translated),
        "total_elapsed_sec": total_elapsed,
        "rtf": round(total_elapsed / in_dur, 3),
        "stage_times_sec": stage_times,
        "stage_vram_peak_mb": stage_vram,
        "sample_translations": [
            {"start": round(s.start, 2), "end": round(s.end, 2), "vi": s.text.replace("\n", " ")}
            for s in translated[:10]
        ],
    }
    report_path = out_dir / "eval_report.json"
    report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== EVALUATION SUMMARY ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
