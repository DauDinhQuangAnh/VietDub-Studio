import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams, useNavigate } from "react-router-dom";

import NavBar from "../components/AppNavigation";
import Spinner from "../components/Spinner";
import SubtitlePlayground from "../components/SubtitlePlayground";
import { api, ApiError, fileUrl, previewSourceUrl } from "../lib/api_client";
import { languageName } from "../lib/job_options";
import {
  defaultOptions,
  type CustomVoiceOut,
  type JobFilesOut,
  type JobOut,
  type SubtitleSegment,
  type SubtitleStyleConfig,
  type VoiceInfo,
} from "../lib/api_models";

type Tab = "edit" | "style" | "translate" | "dub";

const TABS: { key: Tab; label: string }[] = [
  { key: "edit", label: "Chỉnh sửa phụ đề" },
  { key: "style", label: "Hiệu ứng & Xem trước" },
  { key: "translate", label: "Dịch phụ đề" },
  { key: "dub", label: "Lồng tiếng lại" },
];

function emptySegment(): SubtitleSegment {
  return { start: 0, end: 0, text: "", speaker: null };
}

export default function Editor() {
  const { id = "" } = useParams();
  const [query] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<Tab>("edit");
  const [language, setLanguage] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [rows, setRows] = useState<SubtitleSegment[]>([]);
  const [activeRowIndex, setActiveRowIndex] = useState(0);
  const [previewStyle, setPreviewStyle] = useState<SubtitleStyleConfig>(() => ({
    ...defaultOptions().subtitle.style,
    animation: "karaoke_pop",
    highlight_color: "#FACC15",
  }));
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [translateLanguage, setTranslateLanguage] = useState("en");
  const [translateMessage, setTranslateMessage] = useState<string | null>(null);
  const [dubLanguage, setDubLanguage] = useState("vi");
  const [dubVoice, setDubVoice] = useState<string | null>(null);
  const [dubCustomVoiceId, setDubCustomVoiceId] = useState<string | null>(null);
  const [dubKeepOriginal, setDubKeepOriginal] = useState(false);
  const [dubMessage, setDubMessage] = useState<string | null>(null);

  const { data: job } = useQuery({
    queryKey: ["job", id],
    queryFn: () => api.get<JobOut>(`/api/jobs/${id}`),
  });

  const version = Number(query.get("version")) || job?.current_version || 1;
  const qs = "?version=" + version;
  function goToRun(data: { version: number }) {
    void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    void queryClient.invalidateQueries({ queryKey: ["job", id] });
    navigate("/studio/jobs/" + id + "?version=" + data.version);
  }
  const { data: files } = useQuery({
    queryKey: ["job-files", id, version],
    queryFn: () => api.get<JobFilesOut>(`/api/jobs/${id}/files` + qs),
    enabled: job?.status === "done",
  });

  const { data: languages } = useQuery({
    queryKey: ["languages"],
    queryFn: () => api.get<{ targets: string[]; sources: string[] }>("/api/meta/languages"),
  });

  const { data: dubVoices = [] } = useQuery({
    queryKey: ["voices", dubLanguage],
    queryFn: () => api.get<VoiceInfo[]>(`/api/meta/voices/${dubLanguage}`),
    enabled: tab === "dub",
  });
  const { data: customVoices = [] } = useQuery({
    queryKey: ["custom-voices"],
    queryFn: () => api.get<CustomVoiceOut[]>("/api/voices"),
    enabled: tab === "dub",
  });

  useEffect(() => {
    if (language === null && files?.subtitles.length) setLanguage(files.subtitles[0].language);
  }, [files, language]);

  const {
    data: segments,
    isLoading: segmentsLoading,
    isError: segmentsError,
  } = useQuery({
    queryKey: ["subtitles", id, language, version],
    queryFn: () => api.get<SubtitleSegment[]>(`/api/jobs/${id}/subtitles/${language}` + qs),
    enabled: Boolean(job && language),
    refetchOnWindowFocus: false,
  });

  useEffect(() => {
    if (segments && !dirty) {
      setRows(segments);
      setActiveRowIndex(0);
      setSaveMessage(null);
    }
  }, [segments]);

  const saveSegments = useMutation({
    mutationFn: () => api.put(`/api/jobs/${id}/subtitles/${language}` + qs, { segments: rows }),
    onSuccess: () => {
      setDirty(false);
      queryClient.setQueryData(["subtitles", id, language, version], rows);
      setSaveMessage("Đã lưu bản nháp v" + version + ". Bấm Xuất bản mới để tạo tệp.");
      queryClient.invalidateQueries({ queryKey: ["job-files", id] });
    },
    onError: (err) =>
      setSaveMessage(err instanceof ApiError ? err.message : "Không lưu được. Vui lòng thử lại."),
  });

  const render = useMutation({
    mutationFn: async () => {
      await saveSegments.mutateAsync();
      return api.post<{ version: number }>("/api/jobs/" + id + "/render" + qs, {});
    },
    onSuccess: goToRun,
  });
  const listen = useMutation({
    mutationFn: async () => {
      const form = new FormData();
      form.append("text", rows[activeRowIndex]?.text ?? "");
      form.append("language", language && language !== "goc" ? language : "vi");
      if (dubVoice && dubLanguage === language) form.append("voice", dubVoice);
      const blob = await api.postForm<Blob>("/api/jobs/" + id + "/subtitles/preview-tts", form);
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.onended = audio.onerror = () => URL.revokeObjectURL(url);
      await audio.play();
    },
    onError: () => setSaveMessage("Chưa nghe thử được câu này."),
  });
  const translate = useMutation({
    mutationFn: () =>
      api.post<{ version: number }>(`/api/jobs/${id}/translate`, {
        version,
        target_language: translateLanguage,
      }),
    onSuccess: goToRun,
    onError: (err) =>
      setTranslateMessage(err instanceof ApiError ? err.message : "Không gửi được yêu cầu dịch."),
  });

  const dub = useMutation({
    mutationFn: () =>
      api.post<{ version: number }>(`/api/jobs/${id}/dub`, {
        version,
        target_language: dubLanguage,
        voice: dubVoice,
        keep_original_audio: dubKeepOriginal,
        custom_voice_id: dubCustomVoiceId,
      }),
    onSuccess: goToRun,
    onError: (err) =>
      setDubMessage(err instanceof ApiError ? err.message : "Không gửi được yêu cầu lồng tiếng."),
  });

  function updateRow(index: number, patch: Partial<SubtitleSegment>) {
    setDirty(true);
    setRows((prev) => prev.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  }

  function removeRow(index: number) {
    setDirty(true);
    setRows((prev) => prev.filter((_, i) => i !== index));
  }

  if (!job) {
    return (
      <div className="min-h-screen">
        <NavBar />
        <main className="mx-auto flex max-w-5xl items-center gap-2 px-4 py-8 text-ink-soft">
          <Spinner /> Đang tải...
        </main>
      </div>
    );
  }

  if (job.status !== "done") {
    return (
      <div className="min-h-screen">
        <NavBar />
        <main className="mx-auto max-w-5xl px-4 py-8">
          <div className="card text-ink-soft">
            Tác vụ này chưa xử lý xong nên chưa thể sửa phụ đề.{" "}
            <Link to={"/studio/jobs/" + id + qs} className="text-primary hover:underline">
              Xem tiến trình
            </Link>
          </div>
        </main>
      </div>
    );
  }

  const matchingVideo = files?.videos.find((v) => v.language === language);
  const videoSrc = matchingVideo
    ? fileUrl(id, matchingVideo.name, version)
    : previewSourceUrl(id, version);
  const activeSampleText =
    rows[activeRowIndex]?.text?.trim() ||
    rows.find((r) => r.text.trim())?.text?.trim() ||
    undefined;

  return (
    <div className="min-h-screen">
      <NavBar />
      <main className="mx-auto max-w-5xl px-3.5 py-5 sm:px-4 sm:py-8">
        <Link
          to={"/studio/jobs/" + id + qs}
          className="text-xs font-semibold text-ink-soft hover:text-primary sm:text-sm"
        >
          ← Quay lại chi tiết tác vụ
        </Link>
        <h1 className="mb-1 mt-2 break-words text-lg font-bold sm:text-2xl">
          Chỉnh sửa phụ đề v{version} · {job.filename}
        </h1>

        <div className="no-scrollbar -mx-3.5 mb-5 mt-3 flex flex-nowrap gap-1.5 overflow-x-auto border-b border-line px-3.5 sm:mx-0 sm:mb-6 sm:mt-4 sm:gap-2 sm:px-0">
          {TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setTab(t.key)}
              className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-xs font-semibold transition sm:text-sm sm:font-medium ${
                tab === t.key
                  ? "border-primary text-primary"
                  : "border-transparent text-ink-soft hover:text-ink"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {tab === "edit" && (
          <div className="grid grid-cols-1 gap-5 sm:gap-6 lg:grid-cols-5">
            <div className="min-w-0 lg:col-span-2">
              <video
                controls
                playsInline
                preload="metadata"
                className="aspect-video w-full rounded-xl bg-black"
                src={videoSrc}
              />
              {files && files.subtitles.length > 0 && (
                <div className="mt-4">
                  <label className="label">Ngôn ngữ phụ đề</label>
                  <select
                    className="input"
                    value={language ?? ""}
                    onChange={(e) => {
                      if (!dirty || confirm("Bỏ các thay đổi chưa lưu?")) {
                        setDirty(false);
                        setLanguage(e.target.value);
                      }
                    }}
                  >
                    {files.subtitles.map((group) => (
                      <option key={group.language} value={group.language}>
                        {group.label}
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </div>

            <div className="min-w-0 lg:col-span-3">
              {segmentsLoading && (
                <div className="flex items-center gap-2 text-ink-soft">
                  <Spinner /> Đang tải phụ đề...
                </div>
              )}
              {segmentsError && (
                <div className="card text-ink-soft">Không tìm thấy phụ đề cho ngôn ngữ này.</div>
              )}
              {!segmentsLoading && !segmentsError && files && files.subtitles.length === 0 && (
                <div className="card text-ink-soft">
                  Tác vụ này chưa có phụ đề nào để chỉnh sửa.
                </div>
              )}
              {!segmentsLoading && rows.length > 0 && (
                <>
                  <div className="max-h-[60vh] space-y-3 overflow-y-auto pr-1">
                    {rows.map((row, i) => (
                      <div
                        key={i}
                        onClick={() => setActiveRowIndex(i)}
                        className={
                          "card space-y-2 transition " +
                          (activeRowIndex === i ? "border-primary/60 ring-2 ring-primary/10" : "")
                        }
                      >
                        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                          <div className="min-w-0">
                            <label className="label">Bắt đầu (s)</label>
                            <input
                              type="number"
                              step="0.01"
                              className="input"
                              value={row.start}
                              onChange={(e) => updateRow(i, { start: Number(e.target.value) })}
                            />
                          </div>
                          <div className="min-w-0">
                            <label className="label">Kết thúc (s)</label>
                            <input
                              type="number"
                              step="0.01"
                              className="input"
                              value={row.end}
                              onChange={(e) => updateRow(i, { end: Number(e.target.value) })}
                            />
                          </div>
                          <div className="col-span-2 min-w-0 sm:col-span-1">
                            <label className="label">Người nói</label>
                            <input
                              type="text"
                              className="input"
                              value={row.speaker ?? ""}
                              onChange={(e) => updateRow(i, { speaker: e.target.value || null })}
                            />
                          </div>
                        </div>
                        <div>
                          <label className="label">Nội dung</label>
                          <textarea
                            className="input"
                            rows={2}
                            onFocus={() => setActiveRowIndex(i)}
                            value={row.text}
                            onChange={(e) => updateRow(i, { text: e.target.value })}
                          />
                        </div>
                        <button
                          type="button"
                          className="text-sm text-red-600 hover:underline"
                          onClick={() => removeRow(i)}
                        >
                          Xóa dòng
                        </button>
                      </div>
                    ))}
                  </div>
                  <div className="mt-4 grid grid-cols-2 gap-2.5 sm:flex sm:items-center sm:gap-3">
                    <button
                      type="button"
                      className="btn-ghost whitespace-nowrap"
                      onClick={() => {
                        setDirty(true);
                        setRows((prev) => [...prev, emptySegment()]);
                      }}
                    >
                      + Thêm dòng
                    </button>
                    <button
                      type="button"
                      className="btn-primary whitespace-nowrap"
                      disabled={saveSegments.isPending}
                      onClick={() => saveSegments.mutate()}
                    >
                      {saveSegments.isPending && <Spinner className="h-3 w-3" />}
                      {saveSegments.isPending ? "Đang lưu..." : "Lưu nháp"}
                    </button>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button
                      type="button"
                      className="btn-ghost"
                      disabled={listen.isPending || !rows[activeRowIndex]?.text.trim()}
                      onClick={() => listen.mutate()}
                    >
                      Nghe thử câu {activeRowIndex + 1}
                    </button>
                    <button
                      type="button"
                      className="btn-primary"
                      disabled={render.isPending || saveSegments.isPending}
                      onClick={() => render.mutate()}
                    >
                      Xuất bản mới
                    </button>
                  </div>
                  {render.error && <p role="alert">{render.error.message}</p>}
                  {saveMessage && <p className="mt-2 text-sm text-ink-soft">{saveMessage}</p>}
                </>
              )}
            </div>
          </div>
        )}

        {tab === "style" && (
          <div className="card space-y-5">
            <div className="flex flex-col gap-3 border-b border-line pb-4 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h2 className="text-base font-bold text-ink">Studio hiệu ứng phụ đề trực tiếp</h2>
                <p className="text-xs text-ink-soft">
                  Thử trước các phong cách Karaoke Pop, Hormozi Bold, Tech Slide, Neon Glow trực
                  tiếp trên lời thoại thật của video này.
                </p>
              </div>
              {rows.length > 0 && (
                <div className="w-full sm:w-72">
                  <label className="label">Câu thoại xem trước</label>
                  <select
                    className="input py-2 text-xs"
                    value={Math.min(activeRowIndex, Math.max(0, rows.length - 1))}
                    onChange={(e) => setActiveRowIndex(Number(e.target.value))}
                  >
                    {rows.slice(0, 40).map((r, idx) => (
                      <option key={idx} value={idx}>
                        #{idx + 1} ({r.start.toFixed(1)}s): {r.text.slice(0, 48)}
                        {r.text.length > 48 ? "…" : ""}
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </div>

            <SubtitlePlayground
              style={previewStyle}
              sampleText={activeSampleText}
              onChange={(patch) => setPreviewStyle((prev) => ({ ...prev, ...patch }))}
            />
          </div>
        )}

        {dirty && tab !== "edit" && (
          <p role="alert" className="text-sm text-amber-800">
            Hãy lưu bản nháp trước khi dịch hoặc lồng tiếng.
          </p>
        )}
        {tab === "translate" && (
          <div className="card max-w-lg space-y-4">
            <p className="text-sm text-ink-soft">
              Chỉ xuất phụ đề đã dịch (không tạo âm thanh). Tệp kết quả có mã ngôn ngữ, ví dụ
              video.en.srt.
            </p>
            <div>
              <label className="label">Ngôn ngữ dịch</label>
              <select
                className="input"
                value={translateLanguage}
                onChange={(e) => setTranslateLanguage(e.target.value)}
              >
                {(languages?.targets ?? []).map((code) => (
                  <option key={code} value={code}>
                    {languageName(code)}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="button"
              className="btn-primary"
              disabled={translate.isPending || dirty}
              onClick={() => translate.mutate()}
            >
              {translate.isPending && <Spinner className="h-3 w-3" />}
              {translate.isPending ? "Đang gửi yêu cầu..." : "Dịch và xuất tệp mới"}
            </button>
            {translateMessage && <p className="text-sm text-ink-soft">{translateMessage}</p>}
          </div>
        )}

        {tab === "dub" && (
          <div className="card max-w-lg space-y-4">
            <p className="text-sm text-ink-soft">
              Tự động dịch nếu chưa có bản dịch, sau đó lồng tiếng lại bằng ngôn ngữ, giọng đọc hoặc
              chế độ khác. Nếu video có nhiều người nói, giọng bên dưới áp dụng cho người nói đầu
              tiên; những người còn lại sẽ tự động được gán giọng khác.
            </p>
            <div>
              <label className="label">Ngôn ngữ lồng tiếng</label>
              <select
                className="input"
                value={dubLanguage}
                onChange={(e) => {
                  setDubLanguage(e.target.value);
                  setDubVoice(null);
                }}
              >
                {(languages?.targets ?? []).map((code) => (
                  <option key={code} value={code}>
                    {languageName(code)}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label">Giọng đã tạo (không bắt buộc)</label>
              <select
                className="input"
                value={dubCustomVoiceId ?? ""}
                onChange={(e) => setDubCustomVoiceId(e.target.value || null)}
              >
                <option value="">Không dùng, chọn giọng có sẵn bên dưới</option>
                {customVoices.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
              </select>
              {customVoices.length === 0 && (
                <p className="mt-1 text-xs text-ink-soft">
                  Chưa có giọng nào được tạo. Hãy tạo giọng tại{" "}
                  <Link to="/voices" className="underline">
                    Giọng của tôi
                  </Link>
                  .
                </p>
              )}
            </div>
            {!dubCustomVoiceId && (
              <div>
                <label className="label">Giọng đọc</label>
                <select
                  className="input"
                  value={dubVoice ?? ""}
                  onChange={(e) => setDubVoice(e.target.value || null)}
                >
                  <option value="">(Mặc định)</option>
                  {dubVoices.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.label}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <label className="flex items-center gap-2 text-sm text-ink">
              <input
                type="checkbox"
                checked={dubKeepOriginal}
                onChange={(e) => setDubKeepOriginal(e.target.checked)}
              />
              Giữ tiếng gốc giảm 70% + tiếng dịch lên trên (kiểu thuyết minh)
            </label>
            <button
              type="button"
              className="btn-primary"
              disabled={dub.isPending || dirty}
              onClick={() => dub.mutate()}
            >
              {dub.isPending && <Spinner className="h-3 w-3" />}
              {dub.isPending ? "Đang gửi yêu cầu..." : "Dịch và lồng tiếng"}
            </button>
            {dubMessage && <p className="text-sm text-ink-soft">{dubMessage}</p>}
          </div>
        )}
      </main>
    </div>
  );
}
