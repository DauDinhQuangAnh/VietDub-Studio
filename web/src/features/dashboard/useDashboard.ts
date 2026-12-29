import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { api, ApiError } from "../../lib/api_client";
import {
  type BatchCreateJobsOut,
  type JobOut,
  type JobPageOut,
  type SavedPresetOut,
} from "../../lib/api_models";

import {
  JOBS_PAGE_SIZE,
  HeroMode,
  BatchChannelPresetId,
  BatchSubtitleOption,
  parseBatchUrls,
  buildBatch,
  normalizeJobPage,
  pollJobs,
} from "./options";

type JobFilterKey = "all" | "active" | "done" | "failed";

function parsePageParam(raw: string | null): number {
  const num = Number(raw);
  return Number.isInteger(num) && num >= 1 ? num : 1;
}

export function useDashboard() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const jobListRef = useRef<HTMLDivElement>(null);

  const [filter, setFilterState] = useState<JobFilterKey>("all");
  const [search, setSearchState] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPageState] = useState(() => parsePageParam(searchParams.get("page")));
  const [expandedConfigJobId, setExpandedConfigJobId] = useState<string | null>(null);
  const [heroMode, setHeroMode] = useState<HeroMode>("single");
  const [quickUrl, setQuickUrl] = useState("");
  const [quickPresetId, setQuickPresetId] = useState("vi_offline_tiendat");

  // Channel Batch Builder state
  const [batchText, setBatchText] = useState("");
  const [batchPresetId, setBatchPresetId] = useState<BatchChannelPresetId>("vi_offline_tiendat");
  const [batchSubtitle, setBatchSubtitle] = useState<BatchSubtitleOption>("none");
  const [batchAutoTikTok, setBatchAutoTikTok] = useState(false);
  const [batchResult, setBatchResult] = useState<BatchCreateJobsOut | null>(null);
  const [batchError, setBatchError] = useState<string | null>(null);

  const parsedBatchUrls = useMemo(() => parseBatchUrls(batchText), [batchText]);
  const batchTooMany = parsedBatchUrls.length > 15;

  const updatePageParam = (nextPage: number) => {
    setPageState(nextPage);
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (nextPage <= 1) {
          next.delete("page");
        } else {
          next.set("page", String(nextPage));
        }
        return next;
      },
      { replace: true },
    );
  };

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(search.trim());
    }, 200);
    return () => window.clearTimeout(timer);
  }, [search]);

  const setFilter = (nextFilter: string) => {
    const safeFilter: JobFilterKey =
      nextFilter === "active" || nextFilter === "done" || nextFilter === "failed"
        ? nextFilter
        : "all";
    setFilterState(safeFilter);
    setExpandedConfigJobId(null);
    updatePageParam(1);
  };

  const setSearch = (nextSearch: string) => {
    setSearchState(nextSearch);
    setExpandedConfigJobId(null);
    if (page !== 1) updatePageParam(1);
  };

  const goToPage = (nextPage: number) => {
    const clamped = Math.max(1, Math.min(nextPage, totalPages));
    if (clamped === page) return;
    setExpandedConfigJobId(null);
    updatePageParam(clamped);
    jobListRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const { data: savedPresets = [] } = useQuery({
    queryKey: ["presets"],
    queryFn: () => api.get<SavedPresetOut[]>("/api/presets"),
  });
  const activeQuickPreset =
    savedPresets.find((p) => p.id === quickPresetId) ?? savedPresets[0] ?? null;

  const {
    data: jobsPageRaw,
    isLoading,
    isFetching,
    isPlaceholderData,
  } = useQuery({
    queryKey: ["jobs", "page", page, JOBS_PAGE_SIZE, filter, debouncedSearch],
    queryFn: async () => {
      const params = new URLSearchParams({
        page: String(page),
        page_size: String(JOBS_PAGE_SIZE),
        status: filter,
      });
      if (debouncedSearch) params.set("search", debouncedSearch);
      const res = await api.get<JobPageOut | JobOut[]>(`/api/jobs/page?${params.toString()}`);
      return normalizeJobPage(res, page, JOBS_PAGE_SIZE);
    },
    placeholderData: keepPreviousData,
    refetchInterval: (q) => pollJobs(q.state.data),
  });

  const jobsPage = useMemo(
    () => normalizeJobPage(jobsPageRaw, page, JOBS_PAGE_SIZE),
    [jobsPageRaw, page],
  );
  const visible = jobsPage.items;
  const counts = jobsPage.counts;
  const total = jobsPage.total;
  const totalPages = jobsPage.total_pages;
  const currentPage = jobsPage.page;

  useEffect(() => {
    if (!isPlaceholderData && jobsPageRaw && jobsPage.page !== page) {
      updatePageParam(jobsPage.page);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isPlaceholderData, jobsPageRaw, jobsPage.page]);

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
      updatePageParam(1);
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
    currentPage,
    deleteJob,
    expandedConfigJobId,
    filter,
    filters,
    goToPage,
    handleBatchSubmit,
    handleQuickStart,
    heroMode,
    isFetching,
    isLoading,
    jobListRef,
    jobs: visible,
    pageSize: JOBS_PAGE_SIZE,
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
    total,
    totalPages,
    visible,
  };
}
export type DashboardState = ReturnType<typeof useDashboard>;
