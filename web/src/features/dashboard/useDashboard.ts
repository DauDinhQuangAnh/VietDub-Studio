import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { api, ApiError } from "../../lib/api_client";
import { type BatchCreateJobsOut, type JobOut, type SavedPresetOut } from "../../lib/api_models";

import {
  HeroMode,
  BatchChannelPresetId,
  BatchSubtitleOption,
  parseBatchUrls,
  buildBatch,
  pollJobs,
} from "./options";

export function useDashboard() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [expandedConfigJobId, setExpandedConfigJobId] = useState<string | null>(null);
  const [heroMode, setHeroMode] = useState<HeroMode>("single");
  const [quickUrl, setQuickUrl] = useState("");
  const [quickPresetId, setQuickPresetId] = useState("htx_tech_review");

  // Channel Batch Builder state
  const [batchText, setBatchText] = useState("");
  const [batchPresetId, setBatchPresetId] = useState<BatchChannelPresetId>("htx_tech_review");
  const [batchSubtitle, setBatchSubtitle] = useState<BatchSubtitleOption>("karaoke_pop");
  const [batchAutoTikTok, setBatchAutoTikTok] = useState(false);
  const [batchResult, setBatchResult] = useState<BatchCreateJobsOut | null>(null);
  const [batchError, setBatchError] = useState<string | null>(null);

  const parsedBatchUrls = useMemo(() => parseBatchUrls(batchText), [batchText]);
  const batchTooMany = parsedBatchUrls.length > 15;

  const { data: savedPresets = [] } = useQuery({
    queryKey: ["presets"],
    queryFn: () => api.get<SavedPresetOut[]>("/api/presets"),
  });
  const activeQuickPreset =
    savedPresets.find((p) => p.id === quickPresetId) ?? savedPresets[0] ?? null;

  const { data: jobs = [], isLoading } = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api.get<JobOut[]>("/api/jobs"),
    refetchInterval: (q) => pollJobs(q.state.data),
  });

  const deleteJob = useMutation({
    mutationFn: (id: string) => api.del(`/api/jobs/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs"] }),
  });

  const rerunJob = useMutation({
    mutationFn: (id: string) => api.post(`/api/jobs/${id}/rerun`, {}),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs"] }),
  });

  const createBatch = useMutation({
    mutationFn: async () => {
      const options = buildBatch(batchPresetId, batchSubtitle, batchAutoTikTok);
      return api.post<BatchCreateJobsOut>("/api/jobs/batch", {
        urls: parsedBatchUrls,
        options,
      });
    },
    onMutate: () => {
      setBatchError(null);
      setBatchResult(null);
    },
    onSuccess: (res) => {
      setBatchResult(res);
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      if (res.errors.length === 0 && res.created.length > 0) {
        setBatchText("");
      }
    },
    onError: (err) => {
      setBatchError(
        err instanceof ApiError
          ? err.message
          : "Không thể khởi tạo hàng loạt. Vui lòng kiểm tra lại danh sách đường dẫn.",
      );
    },
  });

  const counts = {
    all: jobs.length,
    active: jobs.filter((j) => j.status === "queued" || j.status === "running").length,
    done: jobs.filter((j) => j.status === "done").length,
    failed: jobs.filter((j) => j.status === "failed").length,
  };

  const visible = jobs.filter((j) => {
    const matchesSearch =
      !search.trim() || j.filename.toLowerCase().includes(search.trim().toLowerCase());
    if (!matchesSearch) return false;
    if (filter === "active") return j.status === "queued" || j.status === "running";
    if (filter === "done") return j.status === "done";
    if (filter === "failed") return j.status === "failed";
    return true;
  });

  const handleQuickStart = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = quickUrl.trim();
    const presetKey = activeQuickPreset?.id ?? quickPresetId;
    if (!cleaned) {
      navigate(`/studio/new?preset=${encodeURIComponent(presetKey)}`);
      return;
    }
    navigate(
      `/studio/new?url=${encodeURIComponent(cleaned)}&preset=${encodeURIComponent(presetKey)}`,
    );
  };

  const handleBatchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (parsedBatchUrls.length === 0) {
      setBatchError("Vui lòng dán ít nhất 1 đường dẫn video (mỗi dòng 1 link).");
      return;
    }
    if (batchTooMany) {
      setBatchError("Tối đa 15 video cho mỗi lượt khởi tạo hàng loạt.");
      return;
    }
    createBatch.mutate();
  };

  const filters = [
    { key: "all", label: "Tất cả", count: counts.all },
    { key: "active", label: "Đang xử lý", count: counts.active },
    { key: "done", label: "Hoàn thành", count: counts.done },
    { key: "failed", label: "Thất bại", count: counts.failed },
  ];

  return {
    activeQuickPreset,
    batchAutoTikTok,
    batchError,
    batchPresetId,
    batchResult,
    batchSubtitle,
    batchText,
    batchTooMany,
    counts,
    createBatch,
    deleteJob,
    expandedConfigJobId,
    filter,
    filters,
    handleBatchSubmit,
    handleQuickStart,
    heroMode,
    isLoading,
    jobs,
    parsedBatchUrls,
    quickPresetId,
    quickUrl,
    rerunJob,
    savedPresets,
    search,
    setBatchAutoTikTok,
    setBatchError,
    setBatchPresetId,
    setBatchSubtitle,
    setBatchText,
    setExpandedConfigJobId,
    setFilter,
    setHeroMode,
    setQuickPresetId,
    setQuickUrl,
    setSearch,
    visible,
  };
}
export type DashboardState = ReturnType<typeof useDashboard>;
