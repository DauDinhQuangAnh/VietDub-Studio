import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api_client";

export type QueueConfig = {
  buffer_ahead: number;
  min_gap_minutes: number;
  tail_delay_minutes: number;
  pause_on_high_risk: boolean;
};

export type QueueItem = {
  item_id: string;
  job_id: string;
  job_filename: string;
  job_status: string;
  version: number | null;
  resolved_version: number | null;
  caption: string;
  visibility: "public" | "private";
  status: "pending" | "publishing" | "done" | "skipped" | "failed" | "blocked_safety" | "uncertain";
  state: string;
  progress: number | null;
  wait_reason: string;
  ready_at: string | null;
  video_id: string | null;
  error: string | null;
  safety: { level: string; warnings: { message: string }[] } | null;
};

type Queue = {
  config: QueueConfig;
  items: QueueItem[];
  paused: boolean;
  pause_reason: string | null;
  last_published_at: string | null;
  can_manage?: boolean;
};

const base = "/api/tiktok/auto-publish/";
const queryKey = ["tiktok-auto-publish"] as const;

export function useAutoQueue() {
  return useQuery({
    queryKey,
    queryFn: () => api.get<Queue>(base + "queue"),
    refetchInterval: (query) =>
      query.state.data?.items?.some((i) => i.status === "publishing") ? 2000 : 10000,
    retry: false,
  });
}

export type QueueAction = { path: string; body?: unknown; method?: "PATCH" | "DELETE" };

export function useQueueAction() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ path, body, method }: QueueAction) => {
      if (method === "DELETE") return api.del<Queue>(base + path);
      if (method === "PATCH") return api.patch<Queue>(base + path, body);
      return api.post<Queue>(base + path, body ?? {});
    },
    onSuccess: async (queue) => {
      await client.cancelQueries({ queryKey });
      client.setQueryData(queryKey, queue);
    },
    onError: () => void client.invalidateQueries({ queryKey }),
  });
}
