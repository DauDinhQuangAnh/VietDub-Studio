# CLAUDE.md — Hướng dẫn làm việc trong repo VietDub Studio

## Tài liệu gốc
- [README.md](README.md): Tổng quan tính năng, cách khởi chạy và cơ chế dự phòng.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): Kiến trúc 6 lớp, Stage Cache, môi trường RTX 4050/Windows và chuẩn code.
- Không tạo thêm file tài liệu trạng thái rời rạc; cập nhật trực tiếp `README.md` hoặc `docs/ARCHITECTURE.md` khi kiến trúc thay đổi.

## Quy ước bắt buộc
1. **Python:** Tuân thủ Ruff (`line-length <= 100`), type hints, lazy import thư viện AI nặng, không emoji trong code/comment. Chuỗi hiển thị người dùng bằng tiếng Việt có dấu.
2. **Giọng đọc & Khung hình:** 100% giọng nam tiếng Việt (mặc định **HTX 250 Hz Clear** `+8%`, không thêm giọng nữ vào mặc định/fallback). Mọi video xuất chuẩn **khổ dọc 9:16 TikTok**, phụ đề chỉ dùng kiểu **Cổ điển** trải rộng `94%` đặt sát ngay dưới video (UI chỉ chọn Có / Không).
3. **Phiên bản tại chỗ:** Chỉnh cấu hình và chạy lại giữ cùng `job_id`, tạo `v2`, `v3`... và giữ tương thích ngược với `job_config.json` cũ.
4. **Kiểm tra trước khi hoàn tất:**
   - Python: `ruff check .`, `ruff format --check .`, `pytest`
   - Frontend: `cd web && npm run build && npm test && npx playwright test`
   - Bảo mật: không commit `.env`, `storage/tiktok_tokens.json`, `storage/cookies.txt` hay media trong `storage/`.
