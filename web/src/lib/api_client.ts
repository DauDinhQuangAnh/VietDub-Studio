export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function fetchChecked(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (!headers.has("ngrok-skip-browser-warning")) {
    headers.set("ngrok-skip-browser-warning", "true");
  }
  const res = await fetch(path, { ...init, headers });
  if (!res.ok) {
    let detail = `Yêu cầu không thành công (${res.status}).`;
    try {
      const body: unknown = await res.json();
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body &&
        typeof body.detail === "string"
      ) {
        detail = body.detail;
      }
    } catch {
      /* Phản hồi không phải JSON. */
    }
    throw new ApiError(res.status, detail);
  }
  return res;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetchChecked(path, init);
  const contentType = res.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) return (await res.json()) as T;
  return (await res.blob()) as unknown as T;
}

export const api = {
  sampleVoice: async (body: unknown) => {
    const res = await fetchChecked("/api/meta/voice-sample", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    return { blob: await res.blob(), engine: res.headers.get("X-TTS-Engine") };
  },
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body: unknown) =>
    request<T>(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  patch: <T>(path: string, body: unknown) =>
    request<T>(path, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  put: <T>(path: string, body: unknown) =>
    request<T>(path, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  postForm: <T>(path: string, form: FormData) =>
    request<T>(path, { method: "POST", body: form }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};

/** URL file ket qua local (ho tro xem/tai theo phien ban v1, v2...). */
export function fileUrl(jobId: string, name: string, version?: number | null): string {
  const base = `/api/jobs/${jobId}/files/${encodeURIComponent(name)}`;
  return version ? `${base}?version=${version}` : base;
}

/** URL video gốc của tác vụ (dùng trong trình sửa phụ đề khi chưa có video lồng tiếng). */
export function originalUrl(jobId: string, version?: number | null): string {
  const base = `/api/jobs/${jobId}/original`;
  return version ? `${base}?version=${version}` : base;
}
