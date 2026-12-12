import { useQuery } from "@tanstack/react-query";

import { api } from "./api_client";
import type { SubtitleAnimationId, SubtitleAnimationPreset } from "./api_models";

export const FALLBACK_SUBTITLE_ANIMATIONS: SubtitleAnimationPreset[] = [
  {
    id: "classic",
    name: "Cổ điển",
    badge: "Chuẩn",
    description: "Phụ đề tĩnh sắc nét, dễ đọc trên mọi nền video.",
    recommended_for: "Mọi thể loại video",
    default_highlight: "#FFFFFF",
    preview_class: "anim-classic",
  },
  {
    id: "karaoke_pop",
    name: "Karaoke Pop",
    badge: "Hot TikTok",
    description: "Chạy màu nổi bật từng từ theo nhịp đọc kèm hiệu ứng nảy nhẹ.",
    recommended_for: "TikTok, Reels, YouTube Shorts",
    default_highlight: "#FACC15",
    preview_class: "anim-karaoke-pop",
  },
  {
    id: "hormozi_bold",
    name: "Hormozi Bold",
    badge: "Impact",
    description: "Cụm từ in hoa đậm 4–6 chữ bật nảy mạnh, nhấn màu từ khóa.",
    recommended_for: "Review công nghệ, Kể chuyện ngắn",
    default_highlight: "#FACC15",
    preview_class: "anim-hormozi-bold",
  },
  {
    id: "typewriter_tech",
    name: "Tech Slide",
    badge: "Tech",
    description: "Trượt mượt từ dưới lên kết hợp hiện dần sắc nét chuẩn kênh công nghệ.",
    recommended_for: "Tin tức AI, Review phần cứng",
    default_highlight: "#22D3EE",
    preview_class: "anim-typewriter-tech",
  },
  {
    id: "cinema_fade",
    name: "Cinema Fade",
    badge: "Podcast",
    description: "Hiện/ẩn mềm mại trên khung nền mờ thanh lịch chuẩn điện ảnh.",
    recommended_for: "Podcast, Phim tài liệu, Giải thích sâu",
    default_highlight: "#E2E8F0",
    preview_class: "anim-cinema-fade",
  },
  {
    id: "neon_glow",
    name: "Neon Glow",
    badge: "Neon",
    description: "Viền phát sáng neon nổi bật trên nền tối hiện đại.",
    recommended_for: "Gaming, AI/Cyberpunk, Video nền tối",
    default_highlight: "#22D3EE",
    preview_class: "anim-neon-glow",
  },
];

export const HIGHLIGHT_SWATCHES: { hex: string; label: string }[] = [
  { hex: "#FACC15", label: "Vàng TikTok" },
  { hex: "#FF6B00", label: "Cam Studio" },
  { hex: "#22D3EE", label: "Xanh Cyan" },
  { hex: "#4ADE80", label: "Xanh Neon" },
  { hex: "#F472B6", label: "Hồng Pop" },
];

export function useSubtitleAnimations() {
  const query = useQuery({
    queryKey: ["subtitle-animations"],
    queryFn: async () => {
      try {
        const res = await api.get<SubtitleAnimationPreset[]>("/api/meta/subtitle-animations");
        return Array.isArray(res) && res.length > 0 ? res : FALLBACK_SUBTITLE_ANIMATIONS;
      } catch {
        return FALLBACK_SUBTITLE_ANIMATIONS;
      }
    },
    initialData: FALLBACK_SUBTITLE_ANIMATIONS,
    staleTime: 5 * 60 * 1000,
  });

  return {
    presets: query.data && query.data.length > 0 ? query.data : FALLBACK_SUBTITLE_ANIMATIONS,
    isLoading: query.isLoading,
  };
}

export function findAnimationPreset(
  presets: SubtitleAnimationPreset[],
  id?: SubtitleAnimationId | string
): SubtitleAnimationPreset {
  return (
    presets.find((p) => p.id === id) ??
    FALLBACK_SUBTITLE_ANIMATIONS.find((p) => p.id === id) ??
    FALLBACK_SUBTITLE_ANIMATIONS[0]
  );
}
