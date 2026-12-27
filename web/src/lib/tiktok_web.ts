import { useQuery } from "@tanstack/react-query";

import { api } from "./api_client";

export interface WebSession {
  provider: string;
  auth_mode?: "host_chrome" | "cookie";
  bridge_online?: boolean | null;
  available: boolean;
  connected: boolean;
  account_name: string | null;
  datacenter: string | null;
  has_proxy: boolean;
  updated_at: string | null;
  last_checked_at: string | null;
  last_error: string | null;
}

export interface DirectTask {
  task_id: string;
  job_id: string;
  version: number;
  filename: string;
  account_name: string;
  visibility: "public" | "private";
  status: "pending" | "running" | "done" | "failed";
  progress: number;
  message: string;
  error: string | null;
  diagnostic?: {
    stage: string;
    stage_label: string;
    error_type: string;
    reason: string;
    http_status: number | null;
    tiktok_code: number | null;
    part: number | null;
  };
  video_id: string | null;
  created_at: string;
  finished_at: string | null;
}

export const webKey = ["tiktok-web-session"] as const;
export const sessionApi = "/api/tiktok/web-session";

export function useWebSession() {
  return useQuery({
    queryKey: webKey,
    queryFn: () => api.get<WebSession>(sessionApi + "/status"),
    retry: false,
    refetchOnWindowFocus: true,
  });
}
