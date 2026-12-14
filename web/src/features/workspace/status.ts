export function scheduleLabel(row: {
  status: string;
  tiktok_status?: string | null;
  mode?: string;
}) {
  if (row.tiktok_status === "FAILED" || row.status === "failed") return "Lỗi";
  if (row.mode === "inbox" && row.tiktok_status === "SEND_TO_USER_INBOX")
    return "Đã gửi vào hộp thư";
  if (row.mode === "direct" && row.tiktok_status === "PUBLISH_COMPLETE") return "Đã đăng";
  if (row.status === "pending") return "Chờ đến giờ";
  if (row.status === "held") return "Lịch cũ đã tạm dừng";
  if (["processing", "running"].includes(row.status)) return "Đang xử lý";
  return "Chờ đối soát";
}
