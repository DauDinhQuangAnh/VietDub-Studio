# CLAUDE.md — Hướng dẫn làm việc trong repo VietDub Studio

## Tài liệu gốc
- Đọc [README.md](README.md) để nắm tổng quan tính năng và cách chạy.
- Đọc [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) để xem kiến trúc 6 lớp, hợp đồng API/Schema, lưu ý môi trường RTX 4050 / Windows và chuẩn code.
- Không tạo thêm file tài liệu trạng thái rời rạc trùng lặp mục đích; cập nhật trực tiếp vào `docs/ARCHITECTURE.md` hoặc `README.md` khi kiến trúc thay đổi.

## Quy ước bắt buộc
1. **Python**: Tuân thủ chuẩn Ruff (`line-length <= 100`, type hints, lazy import thư viện AI nặng, không emoji trong code/comment). Mọi chuỗi hiển thị cho người dùng là tiếng Việt có dấu.
2. **Giọng đọc**: Hệ thống ưu tiên 100% giọng nam tiếng Việt (mặc định `pitch_hz=+10`, `rate_percent=+8%`); không thêm giọng nữ vào mặc định/fallback.
3. **Phiên bản tác vụ tại chỗ**: Chỉnh cấu hình và chạy lại phải giữ cùng `job_id` và tạo phiên bản `v2`, `v3`... trong cùng tác vụ.
4. **Kiểm tra trước khi hoàn tất**:
   - Python: `ruff check .`, `ruff format --check .`, `pytest`
   - Frontend: `cd web && npm run build`
   - Bảo mật: tuyệt đối không commit `.env`, `storage/tiktok_tokens.json` hay media trong `storage/`.
