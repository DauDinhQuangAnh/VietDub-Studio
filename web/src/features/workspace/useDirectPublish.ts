import { useQueueAction } from "../../lib/auto_publish";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api_client";
import { useWebSession, webKey, type DirectTask } from "../../lib/tiktok_web";

export type DirectVideo = {
  jobId: string;
  version: number;
  filename?: string;
  title: string;
  credit?: string;
};

type PublishOptions = {
  visibility: DirectTask["visibility"];
  ai: boolean;
  comment: boolean;
  duet: boolean;
  stitch: boolean;
};

const HISTORY_LIMIT = 50;
const POLL_INTERVAL_MS = 2000;

export function isActiveTask(row?: DirectTask) {
  return row?.status === "pending" || row?.status === "running";
}

function saveTask(rows: DirectTask[] = [], task: DirectTask) {
  return [task, ...rows.filter((row) => row.task_id !== task.task_id)].slice(0, HISTORY_LIMIT);
}

export function useDirectPublish(
  { jobId, version, filename, title, credit }: DirectVideo,
  { visibility, ai, comment, duet, stitch }: PublishOptions,
) {
  const client = useQueryClient();
  const { data: session, isLoading, isError } = useWebSession();
  const base = "/api/tiktok/jobs/" + jobId;
  const key = ["direct-history", jobId];
  const history = useQuery({
    queryKey: key,
    queryFn: () => api.get<DirectTask[]>(base + "/direct-tasks"),
    enabled: !!jobId,
    refetchInterval: (query) => (query.state.data?.some(isActiveTask) ? false : 10000),
  });
  const rows = history.data ?? [];
  const activeTask = rows.find(isActiveTask);
  const taskId = activeTask?.task_id;
  const task = useQuery({
    queryKey: ["direct-task", taskId],
    enabled: !!taskId,
    queryFn: async () => {
      const row = await api.get<DirectTask>("/api/tiktok/direct-tasks/" + taskId);
      client.setQueryData<DirectTask[]>(key, (old) => saveTask(old, row));
      if (!isActiveTask(row)) void client.invalidateQueries({ queryKey: webKey });
      return row;
    },
    retry: false,
    refetchInterval: (query) =>
      !query.state.data || isActiveTask(query.state.data) ? POLL_INTERVAL_MS : false,
  });
  const options = {
    version,
    filename,
    credit: credit ?? "",
    visibility,
    ai_label: ai,
    convert_vertical: true,
    allow_comment: comment,
    allow_duet: duet,
    allow_stitch: stitch,
  };
  const enqueue = useQueueAction();
  const addToQueue = () =>
    enqueue.mutate({
      path: "queue",
      body: { items: [{ ...options, job_id: jobId, caption: title }] },
    });
  const publish = useMutation({
    mutationFn: () =>
      api.post<DirectTask>(base + "/publish-direct", {
        ...options,
        title,
        session_updated_at: session?.updated_at,
      }),
    onSuccess: async (row) => {
      await client.cancelQueries({ queryKey: key });
      client.setQueryData<DirectTask[]>(key, (old) => saveTask(old, row));
    },
    onError: () => {
      void history.refetch();
      void client.invalidateQueries({ queryKey: webKey });
    },
  });
  const current = rows.find((row) => row.version === version && row.filename === filename);
  const busy = !!taskId || publish.isPending;

  return {
    session,
    isLoading,
    isError,
    rows,
    activeTask,
    current,
    busy,
    publish,
    enqueue,
    addToQueue,
    historyReady: history.isSuccess,
    statusError: history.isError || task.isError,
  };
}
