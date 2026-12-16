"""Reuse recognition and translation independently of subtitle rendering."""

import json
import os
from dataclasses import asdict

from pipeline.application.job_versioning import read_job_config, resolve_version_paths
from pipeline.application.stage_cache import (
    atomic_write,
    edited_segments,
    encode,
    key,
    restore_segments,
)
from pipeline.application.video_hook import prep_inputs, verbal_inputs
from pipeline.domain.job_options import normalize_options
from pipeline.export.subtitle_export import FORMAT_WRITERS
from pipeline.infrastructure.gemini_translator import DEFAULT_GEMINI_MODEL
from pipeline.infrastructure.groq_transcriber import DEFAULT_GROQ_MODEL


def translation_inputs(options):
    return {k: options["translation"][k] for k in ("glossary", "max_chars_per_line", "max_lines")}


class SubtitleStages:
    def __init__(self, cache, config, options, out_dir, stem):
        self.cache = cache
        self.out = out_dir
        self.stem = stem
        self.options = options
        self.language = options["dubbing"]["target_language"]
        self.recognition = key(
            "stt-v1",
            cache.source,
            options["source"].get("source_language"),
            options["execution_mode"],
            getattr(config, "whisper_model", None),
            getattr(config, "whisper_compute_type", None),
            DEFAULT_GROQ_MODEL,
            bool(getattr(config, "hf_token", None)),
        )
        self.prior = None
        self.approved_source = False
        self.inherited = None
        self.drafts = None
        self.same_translation = False
        self.same_hook = True
        version = options["meta"]["version"]
        base = options["meta"].get("edit_version", version - 1)
        if isinstance(base, int) and 0 < base < version:
            root = out_dir.parent
            try:
                _, folder, prior, _ = resolve_version_paths(root, out_dir, base)
                old = normalize_options(read_job_config(folder) or {}, disarm=True)
                marker = prior / "_logs" / "input.json"

                if marker.is_file():
                    if json.loads(marker.read_bytes())["recognition"] != self.recognition:
                        return
                elif (
                    old["source"] != options["source"]
                    or old["execution_mode"] != options["execution_mode"]
                    or prep_inputs(old) != prep_inputs(options)
                ):
                    return
                self.inherited = prior / "_logs" / "approved"
                self.prior = prior
                self.legacy = not marker.exists()
                self.drafts = root / "drafts" / f"v{base}"
                self.same_translation = old["dubbing"][
                    "target_language"
                ] == self.language and translation_inputs(options) == translation_inputs(old)
                self.same_hook = verbal_inputs(options) == verbal_inputs(old)
            except (OSError, KeyError, TypeError, ValueError):
                pass

    def transcribe(self, run):

        atomic_write(self.out / "_logs" / "input.json", encode({"recognition": self.recognition}))
        cached = self.cache.load("transcript.json", self.recognition)
        if self.prior:
            draft = self.drafts / "goc.json"
            if not draft.exists():
                draft = self.inherited / "goc.json"
            old = self.prior / f"{self.stem}.json"
            language = self.prior / f"{self.stem}.source_language.txt"
            if draft.is_file() or (
                self.legacy and not cached and old.is_file() and language.is_file()
            ):
                if draft.is_file() and draft.parent == self.drafts:
                    self.same_translation = False
                segments = edited_segments(draft if draft.is_file() else old)
                self.approved_source = draft.is_file()
                lang = language.read_text(encoding="utf8").strip()
                if self.approved_source:
                    atomic_write(self.out / "_logs" / "approved" / "goc.json", encode(segments))
                if not self.approved_source:
                    self.cache.save(
                        "transcript.json",
                        self.recognition,
                        {"segments": [asdict(x) for x in segments], "language": lang},
                    )
                return segments, lang
        if cached:
            return restore_segments(cached["segments"]), cached["language"]
        segments, language = run()
        rows = [asdict(s) for s in segments]
        restore_segments(rows)
        self.cache.save(
            "transcript.json", self.recognition, {"segments": rows, "language": language}
        )
        return segments, language

    def translate(self, segments, detected, run, hook=None):
        """`run(identity)` dich lai tu dau. `hook` (VerbalHook) chen cau hook mo dau sau khi
        dich: khoa cac dot dich (`base`) khong doi khi chi doi cau hook, con ket qua cuoi
        (`translated.json`) co khoa rieng."""
        base = key(
            "translation-v1",
            self.recognition,
            segments,
            detected,
            self.language,
            translation_inputs(self.options),
            os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
        )
        identity = key("translation-hook-v1", base, hook.identity) if hook else base
        cached = self.cache.load("translated.json", identity)
        cacheable = True
        translated = None
        approved = False
        # Chi doi cau hook: giu ban dich da duyet/sua tay va ap lai cau hook moi len tren.
        # Tat cau hook: khong dung lai ban cu (cau dau da bi thay bang cau hook).
        if self.prior and self.same_translation and (self.same_hook or hook is not None):
            draft = self.drafts / f"{self.language}.json"
            old = self.prior / f"{self.stem}.{self.language}.json"
            if not draft.exists():
                draft = self.inherited / f"{self.language}.json"
            if draft.exists():
                translated = edited_segments(draft)
                approved = True
            elif self.legacy and not cached and old.is_file():
                translated = edited_segments(old)
            if translated is not None and not self.same_hook:
                translated, cacheable = hook.apply(translated)
        if translated is None and cached:
            translated = restore_segments(cached)
        if translated is None:
            translated = run(base)
            if hook:
                translated, cacheable = hook.apply(translated)
        rows = [asdict(s) for s in translated]
        restore_segments(rows)
        if approved:
            atomic_write(self.out / "_logs" / "approved" / f"{self.language}.json", encode(rows))
        elif rows != cached and cacheable:
            self.cache.save("translated.json", identity, rows)
        for fmt, writer in FORMAT_WRITERS.items():
            (self.out / f"{self.stem}.{self.language}.{fmt}").write_text(
                writer(translated), encoding="utf8"
            )
        return translated
