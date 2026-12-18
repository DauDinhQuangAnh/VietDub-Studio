import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { api } from "../../lib/api_client";
import { useSubtitleAnimations } from "../../lib/subtitle_presets";
import { TRANSLATE_PRESETS } from "../../lib/job_options";
import {
  defaultOptions,
  type JobConfigOut,
  type JobOptions,
  type JobOut,
  type SavedPresetOut,
  type VideoMetadata,
  type VoiceInfo,
} from "../../lib/api_models";

import { hookValidationError } from "./hook";
import { STEPS, SourceMode, buildOptions, hydrateOptions } from "./options";

export function useCreation() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const [step, setStep] = useState(0);
  const [, setMaxStepReached] = useState(0);
  const [options, setOptions] = useState<JobOptions>(defaultOptions());
  const [file, setFile] = useState<File | null>(null);
  const [bgmFile, setBgmFile] = useState<File | null>(null);
  const [sourceMode, setSourceMode] = useState<SourceMode>("upload");
  const [videoUrl, setVideoUrl] = useState("");
  const [videoMetadata, setVideoMetadata] = useState<VideoMetadata | null>(null);
  const [selectedQuality, setSelectedQuality] = useState("best");
  const [presetIndex, setPresetIndex] = useState(0);
  const [sampleUrl, setSampleUrl] = useState<string | null>(null);
  const [reusedUploadSource, setReusedUploadSource] = useState<{
    jobId: string;
    filename: string;
  } | null>(null);
  const [hydratedFromJobId, setHydratedFromJobId] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement>(null);
  const { presets: animationPresets } = useSubtitleAnimations();

  const fromJobId = searchParams.get("fromJob");
  const fromVersionParam = searchParams.get("version");
  const requestedStepKey = searchParams.get("step");

  const {
    data: sourceJobConfig,
    isLoading: sourceConfigLoading,
    isError: sourceConfigError,
  } = useQuery({
    queryKey: ["job-config", fromJobId, fromVersionParam ?? "latest"],
    queryFn: () =>
      api.get<JobConfigOut>(
        `/api/jobs/${fromJobId}/config${fromVersionParam ? `?version=${fromVersionParam}` : ""}`,
      ),
    enabled: Boolean(fromJobId),
  });
  const nextVersionNumber = (sourceJobConfig?.active_version ?? 1) + 1;

  const patch = (updates: Partial<JobOptions>) => setOptions((o) => ({ ...o, ...updates }));

  const { data: languages } = useQuery({
    queryKey: ["languages"],
    queryFn: () => api.get<{ targets: string[]; sources: string[] }>("/api/meta/languages"),
  });
  const { data: voices = [], isLoading: voicesLoading } = useQuery({
    queryKey: ["voices", options.dubbing.target_language],
    queryFn: () => api.get<VoiceInfo[]>(`/api/meta/voices/${options.dubbing.target_language}`),
  });

  const sampleSettings = {
    language: options.dubbing.target_language,
    voice: options.dubbing.voice ?? voices[0]?.id,
    rate_percent: options.dubbing.rate_percent,
    pitch_hz: options.dubbing.pitch_hz,
    broadcast_mastering: options.audio.broadcast_mastering ?? true,
  };
  const sampleKey = JSON.stringify(sampleSettings);
  const previewVoice = useMutation({
    mutationFn: async (engine: "auto" | "gtts" | "gemini") => ({
      ...(await api.sampleVoice({ ...sampleSettings, engine })),
      key: sampleKey,
    }),
  });

  useEffect(() => {
    const sample = previewVoice.data;
    if (!sample || sample.key !== sampleKey || !options.dubbing.enabled) {
      setSampleUrl(null);
      return;
    }
    const url = URL.createObjectURL(sample.blob);
    setSampleUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [previewVoice.data, sampleKey, options.dubbing.enabled]);

  useEffect(() => {
    if (sampleUrl) void audioRef.current?.play().catch(() => {});
  }, [sampleUrl]);

  const analyzeSource = useMutation({
    mutationFn: async () => {
      const submittedUrl = videoUrl.trim();
      if (!submittedUrl) throw new Error("Vui lòng nhập đường dẫn video trước.");
      return api.post<VideoMetadata>("/api/jobs/source/analyze", { url: submittedUrl });
    },
    onSuccess: (metadata) => {
      setVideoMetadata(metadata);
      setVideoUrl(metadata.url);
      setSelectedQuality(metadata.qualities[0]?.id ?? "best");
    },
  });

  const createJob = useMutation({
    mutationFn: async () => {
      const optionsToSubmit = buildOptions(
        options,
        sourceMode,
        videoMetadata,
        videoUrl,
        selectedQuality,
        bgmFile,
      );
      const bgmCfg = optionsToSubmit.background_music!;
      // Neu dang chinh cau hinh tu 1 tac vu cu (va khong thay bang tep local moi),
      // goi endpoint /recreate de giu nguyen chuoi lich su phien ban + dung lai tep goc.
      if (fromJobId && !(sourceMode === "upload" && file)) {
        if (bgmCfg.enabled && bgmFile) {
          const bgmForm = new FormData();
          bgmForm.append("bgm_file", bgmFile);
          const uploaded = await api.postForm<{ stored_name: string; filename: string }>(
            `/api/jobs/${fromJobId}/bgm`,
            bgmForm,
          );
          optionsToSubmit.background_music = {
            ...bgmCfg,
            stored_name: uploaded.stored_name,
            filename: uploaded.filename,
          };
        }
        return api.post<JobOut>(`/api/jobs/${fromJobId}/recreate`, {
          options: optionsToSubmit,
        });
      }
      if (fromJobId) {
        optionsToSubmit.meta = {
          ...(optionsToSubmit.meta ?? {}),
          parent_job_id: fromJobId,
          parent_filename: sourceJobConfig?.filename,
        };
      }
      const form = new FormData();
      form.append("options", JSON.stringify(optionsToSubmit));
      if (sourceMode === "upload" && file) form.append("file", file);
      if (bgmCfg.enabled && bgmFile) form.append("bgm_file", bgmFile);
      return api.postForm<JobOut>("/api/jobs", form);
    },
    onSuccess: (job) => {
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.setQueryData(["job", job.id], job);
      navigate(
        fromJobId && job.current_version
          ? `/studio/jobs/${job.id}?version=${job.current_version}`
          : `/studio/jobs/${job.id}`,
      );
    },
  });

  const sourceValid =
    sourceMode === "upload"
      ? Boolean(file || reusedUploadSource)
      : Boolean(videoMetadata && selectedQuality);
  const sourceName =
    sourceMode === "upload"
      ? (file?.name ?? reusedUploadSource?.filename ?? "(chưa chọn tệp)")
      : (videoMetadata?.title ?? "(chưa phân tích đường dẫn)");
  // Source needs a video; Hook only blocks when a chosen mode lacks its input.
  const hookError = hookValidationError(options);
  const canAdvanceFromStep = (index: number) => {
    const key = STEPS[index]?.key;
    if (key === "source") return sourceValid;
    if (key === "hook") return !hookError;
    return true;
  };
  const canSubmit = sourceValid && !hookError;
  const selectedVoice = voices.find((v) => v.id === options.dubbing.voice) ?? voices[0] ?? null;

  const [activePresetId, setActivePresetId] = useState<string | null>(null);
  const [autoAppliedPresetKey, setAutoAppliedPresetKey] = useState<string | null>(null);
  const [savePresetOpen, setSavePresetOpen] = useState(false);
  const [newPresetName, setNewPresetName] = useState("");
  const [newPresetDesc, setNewPresetDesc] = useState("");
  const [savePresetNotice, setSavePresetNotice] = useState<string | null>(null);

  const { data: savedPresets = [] } = useQuery({
    queryKey: ["presets"],
    queryFn: () => api.get<SavedPresetOut[]>("/api/presets"),
  });

  const savePresetMutation = useMutation({
    mutationFn: () =>
      api.post<SavedPresetOut>("/api/presets", {
        name: newPresetName.trim(),
        description: newPresetDesc.trim(),
        options,
      }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["presets"] });
      setActivePresetId(created.id);
      setNewPresetName("");
      setNewPresetDesc("");
      setSavePresetOpen(false);
      setSavePresetNotice(`Đã lưu bộ cấu hình "${created.name}" thành công!`);
    },
  });

  const deletePresetMutation = useMutation({
    mutationFn: (id: string) => api.del(`/api/presets/${id}`),
    onSuccess: (_, id) => {
      queryClient.invalidateQueries({ queryKey: ["presets"] });
      if (activePresetId === id) setActivePresetId(null);
    },
  });

  // Hydrate full config when opening "/studio/new?fromJob=<id>&step=<optional>"
  useEffect(() => {
    if (!fromJobId || !sourceJobConfig?.available || !sourceJobConfig.options) return;
    if (hydratedFromJobId === fromJobId) return;

    const loaded = sourceJobConfig.options;
    const merged = hydrateOptions(loaded);
    merged.meta = { ...merged.meta, version: sourceJobConfig.current_version ?? 1 };
    setOptions(merged);

    const matchedPreset = TRANSLATE_PRESETS.findIndex(
      (p) =>
        p.maxChars === merged.translation.max_chars_per_line &&
        p.maxLines === merged.translation.max_lines,
    );
    if (matchedPreset >= 0) setPresetIndex(matchedPreset);

    if (sourceJobConfig.source_mode === "download" && sourceJobConfig.source_url) {
      const q = loaded.source?.download?.quality || "best";
      setSourceMode("download");
      setVideoUrl(sourceJobConfig.source_url);
      setSelectedQuality(q);
      setReusedUploadSource(null);
      setVideoMetadata({
        url: sourceJobConfig.source_url,
        title: loaded.source?.download?.title || sourceJobConfig.filename.replace(/\.mp4$/i, ""),
        qualities: [
          { id: "best", label: "Tốt nhất (mặc định)", format: "mp4" },
          { id: "1080p", label: "Full HD 1080p", format: "mp4" },
          { id: "720p", label: "HD 720p", format: "mp4" },
          { id: "480p", label: "SD 480p", format: "mp4" },
        ],
      });
    } else {
      setSourceMode("upload");
      setFile(null);
      if (sourceJobConfig.source_file_exists) {
        setReusedUploadSource({
          jobId: fromJobId,
          filename: sourceJobConfig.filename,
        });
      } else {
        setReusedUploadSource(null);
      }
    }

    setMaxStepReached(STEPS.length - 1);
    if (requestedStepKey) {
      const targetIdx = STEPS.findIndex((s) => s.key === requestedStepKey);
      if (targetIdx >= 0) setStep(targetIdx);
    }
    setHydratedFromJobId(fromJobId);
  }, [fromJobId, sourceJobConfig, hydratedFromJobId, requestedStepKey]);

  const applySavedPreset = (preset: SavedPresetOut) => {
    const defaults = defaultOptions();
    const p = preset.options ?? {};
    setOptions((o) => ({
      ...defaults,
      ...o,
      ...p,
      execution_mode: p.execution_mode ?? o.execution_mode ?? defaults.execution_mode,
      source: {
        ...defaults.source,
        ...o.source,
        ...(p.source ?? {}),
        download: o.source.download,
      },
      dubbing: {
        ...defaults.dubbing,
        ...(p.dubbing ?? {}),
      },
      translation: {
        ...defaults.translation,
        ...(p.translation ?? {}),
      },
      subtitle: {
        ...defaults.subtitle,
        ...(p.subtitle ?? {}),
        style: {
          ...defaults.subtitle.style,
          ...(p.subtitle?.style ?? {}),
          ...(String(p.subtitle?.style?.animation) === "pop_scale"
            ? { animation: "karaoke_pop" as const }
            : {}),
        },
      },
      audio: {
        ...defaults.audio,
        ...(p.audio ?? {}),
      },
      background_music: {
        ...defaults.background_music!,
        ...(p.background_music ?? {}),
      },
      output: {
        ...defaults.output,
        ...(p.output ?? {}),
      },
      tiktok: {
        ...defaults.tiktok!,
        ...(p.tiktok ?? {}),
        mode: "inbox",
        privacy_level: "SELF_ONLY",
        auto_publish: o.tiktok?.auto_publish ?? false,
      },
      hook: {
        ...defaults.hook!,
        ...(p.hook ?? {}),
      },
    }));
    if (p.execution_mode) {
      localStorage.setItem("vietdub_execution_mode", p.execution_mode);
    }
    setActivePresetId(preset.id);
  };

  useEffect(() => {
    if (fromJobId) return;
    const initialUrl = searchParams.get("url");
    if (initialUrl) {
      setSourceMode("download");
      setVideoUrl(initialUrl);
    }
  }, [searchParams, fromJobId]);

  useEffect(() => {
    if (fromJobId) return;
    const initialPreset = searchParams.get("preset");
    if (!initialPreset || savedPresets.length === 0) return;
    if (autoAppliedPresetKey === initialPreset) return;
    const matched = savedPresets.find((p) => p.id === initialPreset);
    if (matched) {
      applySavedPreset(matched);
      setAutoAppliedPresetKey(initialPreset);
    }
  }, [searchParams, fromJobId, savedPresets, autoAppliedPresetKey]);

  const resetCurrentStep = () => {
    const defaults = defaultOptions();
    const key = STEPS[step].key;

    if (key === "source") {
      patch({ source: defaults.source });
      setFile(null);
      setSourceMode("upload");
      setVideoUrl("");
      setVideoMetadata(null);
      setSelectedQuality("best");
      setMaxStepReached(0);
      return;
    }
    if (key === "hook") {
      patch({ hook: defaults.hook });
      return;
    }
    if (key === "voice") {
      patch({ dubbing: defaults.dubbing });
      setSampleUrl(null);
      return;
    }
    if (key === "translate") {
      patch({ translation: defaults.translation });
      setPresetIndex(0);
      return;
    }
    if (key === "subtitle") {
      patch({ subtitle: defaults.subtitle });
      return;
    }
    if (key === "audio") {
      patch({
        audio: defaults.audio,
        background_music: defaults.background_music,
        output: defaults.output,
      });
      setBgmFile(null);
      return;
    }

    setOptions(defaults);
    setFile(null);
    setBgmFile(null);
    setSourceMode("upload");
    setVideoUrl("");
    setVideoMetadata(null);
    setSelectedQuality("best");
    setPresetIndex(0);
    setSampleUrl(null);
    setMaxStepReached(0);
    setStep(0);
  };

  return {
    activePresetId,
    analyzeSource,
    animationPresets,
    applySavedPreset,
    audioRef,
    bgmFile,
    canAdvanceFromStep,
    canSubmit,
    createJob,
    hookError,
    deletePresetMutation,
    file,
    fromJobId,
    languages,
    newPresetDesc,
    newPresetName,
    nextVersionNumber,
    options,
    patch,
    presetIndex,
    previewVoice,
    resetCurrentStep,
    reusedUploadSource,
    sampleUrl,
    savePresetMutation,
    savePresetNotice,
    savePresetOpen,
    savedPresets,
    selectedQuality,
    selectedVoice,
    setBgmFile,
    setFile,
    setMaxStepReached,
    setNewPresetDesc,
    setNewPresetName,
    setOptions,
    setPresetIndex,
    setReusedUploadSource,
    setSavePresetNotice,
    setSavePresetOpen,
    setSelectedQuality,
    setSourceMode,
    setStep,
    setVideoMetadata,
    setVideoUrl,
    sourceConfigError,
    sourceConfigLoading,
    sourceJobConfig,
    sourceMode,
    sourceName,
    sourceValid,
    step,
    videoMetadata,
    videoUrl,
    voices,
    voicesLoading,
  };
}
export type CreationState = ReturnType<typeof useCreation>;
