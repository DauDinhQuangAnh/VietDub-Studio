// Cac lua chon co dinh cua wizard - khop worker/pages/1_Upload.py (legacy) va
// api options schema.

export const TRIM_CHOICES: { label: string; value: number | null }[] = [
  { label: "Toàn bộ video", value: null },
  { label: "Chạy thử 60 giây đầu", value: 60 },
  { label: "Chạy thử 120 giây đầu", value: 120 },
];

export const RENDER_QUALITY_CHOICES: {
  label: string;
  value: "fast" | "balanced" | "high";
}[] = [
  { label: "Cân bằng", value: "balanced" },
  { label: "Nhanh", value: "fast" },
  { label: "Cao", value: "high" },
];

// Ten hien thi tieng Viet cho ma ngon ngu ISO 639-1 - khop
// NLLB_LANGUAGE_CODES (pipeline/infrastructure/translator_nllb.py,
// danh sach ngon ngu NGUON) + SUPPORTED_LANGUAGES (danh sach ngon ngu DICH).
export const LANGUAGE_NAMES: Record<string, string> = {
  vi: "Tiếng Việt",
  en: "Tiếng Anh",
  zh: "Tiếng Trung",
  ja: "Tiếng Nhật",
  ko: "Tiếng Hàn",
  fr: "Tiếng Pháp",
  es: "Tiếng Tây Ban Nha",
  de: "Tiếng Đức",
  ru: "Tiếng Nga",
  it: "Tiếng Ý",
  pt: "Tiếng Bồ Đào Nha",
  th: "Tiếng Thái",
  hi: "Tiếng Hindi",
  id: "Tiếng Indonesia",
  nl: "Tiếng Hà Lan",
  tr: "Tiếng Thổ Nhĩ Kỳ",
  pl: "Tiếng Ba Lan",
  ar: "Tiếng Ả Rập",
  uk: "Tiếng Ukraina",
};

export function languageName(code: string): string {
  return LANGUAGE_NAMES[code] ?? code;
}

export const STATUS_LABELS: Record<string, string> = {
  queued: "Đang chờ",
  running: "Đang chạy",
  done: "Hoàn thành",
  failed: "Thất bại",
};

// Khop worker/jobs/stages.py PIPELINE_STAGES (11 buoc) - dung cho progress bar
// nhieu doan.
export const PIPELINE_STEPS = [
  { key: "starting", label: "Khởi động" },
  { key: "download", label: "Tải video" },
  { key: "extract_audio", label: "Tách âm thanh" },
  { key: "denoise", label: "Khử ồn" },
  { key: "transcribe", label: "Nhận diện lời nói" },
  { key: "align", label: "Căn thời gian" },
  { key: "diarize", label: "Tách người nói" },
  { key: "merge", label: "Ghép kết quả" },
  { key: "translate", label: "Dịch" },
  { key: "dub", label: "Lồng tiếng" },
  { key: "bgm", label: "Tách nhạc nền gốc" },
  { key: "done", label: "Hoàn thành" },
];

export const TOTAL_STAGES = PIPELINE_STEPS.length;

export const STT_MODEL_CHOICES: { label: string; value: string }[] = [
  { label: "Large v3 Turbo (khuyên dùng, nhanh và nhẹ ~3,5 GB bộ nhớ GPU)", value: "large-v3-turbo" },
  { label: "Medium (cân bằng ~1,5 GB bộ nhớ GPU)", value: "medium" },
  { label: "Large v3 (độ chính xác cao nhất ~10 GB bộ nhớ GPU)", value: "large-v3" },
  { label: "Small (nhanh trên máy cấu hình thấp ~1 GB bộ nhớ GPU)", value: "small" },
];

export const HTX_CLEAR = "vi-preset:htx_clear_250";

export const LOCAL_VOICE_ENGINES: Record<string, "zerotts" | "vieneu"> = {
  "local:tien-dat": "zerotts",
  "local:gia-huy": "zerotts",
  "local:quang-minh": "zerotts",
  "local:huu-duc": "zerotts",
  "local:thai-son": "vieneu",
  "local:thanh-binh": "vieneu",
  "local:hai-dang": "vieneu",
  "local:thien-minh": "vieneu",
  "lab:tien-dat": "zerotts",
  "lab:gia-huy": "zerotts",
  "lab:quang-minh": "zerotts",
  "lab:huu-duc": "zerotts",
  "lab:thai-son": "vieneu",
  "lab:thanh-binh": "vieneu",
  "lab:hai-dang": "vieneu",
  "lab:thien-minh": "vieneu",
};

export function isLocalVoice(voice?: string | null): boolean {
  return Boolean(voice && voice in LOCAL_VOICE_ENGINES);
}

export function localVoiceEngine(voice?: string | null): "zerotts" | "vieneu" | null {
  return voice ? (LOCAL_VOICE_ENGINES[voice] ?? null) : null;
}

export function pitchLabel(voice?: string | null, pitch = 0) {
  if (voice === HTX_CLEAR) return String(250 + pitch) + " Hz";
  return (pitch >= 0 ? "+" : "") + pitch + " Hz";
}

export const VOICE_LABELS: Record<string, string> = {
  [HTX_CLEAR]: "HTX 250 Hz Clear",
  "local:tien-dat": "Tiến Đạt · ZeroTTS Offline",
  "local:thai-son": "Thái Sơn · VieNeu v3 Turbo Offline",
  "local:gia-huy": "Gia Huy · ZeroTTS Offline",
  "local:quang-minh": "Quang Minh · ZeroTTS Offline",
  "local:huu-duc": "Hữu Đức · ZeroTTS Offline",
  "local:thanh-binh": "Thanh Bình · VieNeu v3 Turbo Offline",
  "local:hai-dang": "Hải Đăng · VieNeu v3 Turbo Offline",
  "local:thien-minh": "Thiện Minh · VieNeu v3 Turbo Offline",
  "vi-preset:tiktok_review": "NamMinh · Review Công Nghệ TikTok",
  "vi-preset:podcast": "NamMinh · Podcast Trầm Ấm",
  "vi-preset:storyteller": "NamMinh · Kể Chuyện / Tài Liệu",
  "vi-preset:finance_news": "NamMinh · Phân Tích Chuyên Gia",
  "vi-VN-NamMinhNeural": "NamMinh Neural (Chuẩn)",
  "gemini:Charon": "Gemini Studio · Charon (Podcast trầm)",
  "gemini:Fenrir": "Gemini Studio · Fenrir (Review mạnh mẽ)",
  "gemini:Orus": "Gemini Studio · Orus (Bản tin chuyên sâu)",
  "gemini:Puck": "Gemini Studio · Puck (Nhanh năng lượng)",
  "gemini:Enceladus": "Gemini Studio · Enceladus (Truyền cảm)",
  "en-US-AndrewMultilingualNeural": "Andrew Multilingual (Nam)",
  "en-US-BrianMultilingualNeural": "Brian Multilingual (Nam)",
};

export function voiceDisplayName(voiceId?: string | null, customVoiceId?: string | null): string {
  if (customVoiceId) return `Giọng nhân bản (${customVoiceId.slice(0, 8)})`;
  if (!voiceId) return "NamMinh (Mặc định)";
  return VOICE_LABELS[voiceId] ?? voiceId;
}

export const ANIMATION_LABELS: Record<string, string> = {
  classic: "Cổ điển",
  karaoke_pop: "Karaoke Pop",
  hormozi_bold: "Hormozi Bold",
  typewriter_tech: "Tech Slide",
  cinema_fade: "Cinema Fade",
  neon_glow: "Neon Glow",
};

export function animationDisplayName(id?: string | null): string {
  if (!id) return "Cổ điển";
  return ANIMATION_LABELS[id] ?? id;
}

export function renderQualityLabel(q?: string | null): string {
  return RENDER_QUALITY_CHOICES.find((item) => item.value === q)?.label ?? q ?? "Cân bằng";
}

export function formatEngineLabel(engine?: string | null): string {
  if (!engine) return "Chưa xác định";
  const low = engine.toLowerCase();
  if (low === "zerotts") return "ZeroTTS (Offline)";
  if (low === "vieneu") return "VieNeu v3 Turbo (Offline)";
  if (low.includes("edge")) return "Edge Neural TTS";
  if (low.includes("clone")) return "VieNeu Voice Clone";
  if (low.includes("gemini")) return "Gemini TTS";
  if (low === "gtts") return "gTTS";
  return engine;
}
