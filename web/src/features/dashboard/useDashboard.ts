import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { api } from "../../lib/api_client";
import { type JobOut, type JobPageOut } from "../../lib/api_models";

import { JOBS_PAGE_SIZE, normalizeJobPage, pollJobs } from "./options";

type JobFilterKey = "all" | "active" | "done" | "failed";

function parsePageParam(raw: string | null): number {
  const num = Number(raw);
  return Number.isInteger(num) && num >= 1 ? num : 1;
}

export function useDashboard() {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const jobListRef = useRef<HTMLDivElement>(null);

  const [filter, setFilterState] = useState<JobFilterKey>("all");
  const [search, setSearchState] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPageState] = useState(() => parsePageParam(searchParams.get("page")));
  const [expandedConfigJobId, setExpandedConfigJobId] = useState<string | null>(null);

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

  const filters = [
    { key: "all", label: "Tất cả", count: counts.all },
    { key: "active", label: "Đang xử lý", count: counts.active },
    { key: "done", label: "Hoàn thành", count: counts.done },
    { key: "failed", label: "Thất bại", count: counts.failed },
  ];

  return {
    counts,
    currentPage,
    deleteJob,
    expandedConfigJobId,
    filter,
    filters,
    goToPage,
    isFetching,
    isLoading,
    jobListRef,
    jobs: visible,
    pageSize: JOBS_PAGE_SIZE,
    rerunJob,
    search,
    setExpandedConfigJobId,
    setFilter,
    setSearch,
    total,
    totalPages,
    visible,
  };
}
export type DashboardState = ReturnType<typeof useDashboard>;
