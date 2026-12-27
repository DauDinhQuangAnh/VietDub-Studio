import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api_client";
import { sessionApi, useWebSession, webKey, type WebSession } from "../lib/tiktok_web";

export default function TikTokWebSession() {
  const client = useQueryClient();
  const { data, isError, isLoading } = useWebSession();
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [chromeLabel, setChromeLabel] = useState("");

  const isHostChrome = data?.auth_mode === "host_chrome";
  const bridgeOffline = isHostChrome && data?.bridge_online === false;
  const legacyCookieInBridgeMode = isHostChrome && data?.connected && data?.provider === "autotok";

  async function send(
    action: "import" | "disconnect" | "check" | "open-login",
    form?: HTMLFormElement,
  ) {
    setBusy(action);
    setError("");
    setMessage(
      action === "open-login"
        ? "Đang mở cửa sổ Google Chrome riêng trên máy... Hãy quét mã QR bằng app TikTok trên điện thoại."
        : "",
    );
    try {
      const payload =
        action === "open-login"
          ? { account_name: (chromeLabel || data?.account_name || "default").trim() || "default" }
          : form
            ? Object.fromEntries(new FormData(form))
            : {};
      const response = await api.post<WebSession>(sessionApi + "/" + action, payload);
      await client.cancelQueries({ queryKey: webKey });
      client.setQueryData(webKey, response);
      if (!response.last_error) {
        if (action === "open-login") {
          setMessage(
            "Đã đăng nhập thành công và lưu hồ sơ Chrome riêng! Phiên này độc lập với điện thoại.",
          );
        } else if (action === "check") {
          setMessage(
            response.provider === "host_chrome"
              ? "Hồ sơ Chrome riêng vẫn đang đăng nhập bình thường trên TikTok Studio."
              : "TikTok đã chấp nhận phiên ở bước kiểm tra tải tệp. Từng bài đăng vẫn cần TikTok xác nhận riêng.",
          );
        } else if (action === "disconnect") {
          setMessage("Đã xóa phiên và hồ sơ đăng nhập trên máy.");
        } else {
          setMessage("Đã lưu phiên trên máy. Hãy kiểm tra phiên trước khi đăng.");
        }
      }
      form?.reset();
    } catch (err) {
      setMessage("");
      setError(err instanceof ApiError ? err.message : "Không thực hiện được. Hãy kiểm tra kết nối.");
    } finally {
      setBusy("");
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void send("import", event.currentTarget);
  }

  const cookieForm = (
    <>
      <details className="rounded-xl border border-line bg-cream-soft p-3 text-sm">
        <summary className="cursor-pointer font-semibold">Cách lấy cookie từ Chrome</summary>
        <ol className="mt-2 list-decimal space-y-1 pl-5 text-ink-soft">
          <li>Đăng nhập tài khoản của bạn trên www.tiktok.com.</li>
          <li>Nhấn F12 và mở thẻ Application.</li>
          <li>Trong Cookies, chọn https://www.tiktok.com.</li>
          <li>
            Chép riêng giá trị sessionid và tt-target-idc nếu có vào đúng ô bên dưới. Không gửi
            cookie qua tin nhắn.
          </li>
        </ol>
      </details>
      <form method="post" autoComplete="off" onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <label className="text-sm font-semibold">
          Mã phiên (sessionid)
          <input
            name="sessionid"
            required
            type="password"
            autoComplete="new-password"
            maxLength={1024}
            className="input mt-1"
            placeholder="Dán giá trị cookie của bạn"
          />
        </label>
        <label className="text-sm font-semibold">
          Trung tâm dữ liệu (tt-target-idc)
          <input
            name="datacenter"
            className="input mt-1"
            placeholder="Ví dụ alisg hoặc maliva"
            maxLength={64}
          />
          <span className="text-xs font-normal text-ink-soft">
            Để trống nếu tài khoản không có cookie này.
          </span>
        </label>
        <label className="text-sm font-semibold">
          Tên tài khoản gợi nhớ
          <input
            name="account_name"
            className="input mt-1"
            defaultValue={data?.account_name ?? "default"}
            key={data?.account_name ?? "default"}
            required
            maxLength={128}
          />
        </label>
        <label className="text-sm font-semibold">
          Proxy (tùy chọn)
          <input
            name="proxy"
            type="password"
            className="input mt-1"
            placeholder="http://user:pass@host:port"
            autoComplete="new-password"
          />
        </label>
        <button className="btn-primary justify-self-start" disabled={!!busy || !data?.available}>
          {busy === "import" ? "Đang lưu..." : "Lưu phiên TikTok"}
        </button>
      </form>
    </>
  );

  return (
    <section className="card mb-5 space-y-4 sm:mb-6" id="tiktok-web">
      <div className="flex flex-wrap items-center gap-2.5">
        <h2 className="text-base font-bold text-ink sm:text-lg">
          {isHostChrome
            ? "Đăng ngay lên TikTok (Chrome riêng — Chống văng điện thoại)"
            : "Đăng ngay lên TikTok (Phiên Cookie Web)"}
        </h2>
        <span
          className={
            "rounded-full px-2.5 py-1 text-xs font-semibold " +
            (data?.connected
              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/60 dark:text-emerald-200"
              : "bg-cream-soft text-ink-soft")
          }
        >
          {isLoading ? "Đang kiểm tra..." : data?.connected ? "Đã kết nối" : "Chưa kết nối"}
        </span>
        {isHostChrome && (
          <span
            className={
              "rounded-full px-2.5 py-1 text-xs font-semibold " +
              (data?.bridge_online
                ? "bg-sky-100 text-sky-800 dark:bg-sky-900/60 dark:text-sky-200"
                : "bg-amber-100 text-amber-800 dark:bg-amber-900/60 dark:text-amber-200")
            }
          >
            {data?.bridge_online ? "Chrome Bridge sẵn sàng" : "Chrome Bridge chưa bật"}
          </span>
        )}
      </div>

      <p className="text-sm text-ink-soft">
        {isHostChrome
          ? "Dùng Google Chrome thật trên Windows với hồ sơ riêng độc lập. Bạn chỉ cần quét mã QR 1 lần bằng app TikTok — không nhân bản sessionid nên giữ nguyên khóa bảo mật thiết bị, hạn chế tối đa tình trạng bị văng trên điện thoại."
          : "Dùng phiên của chính bạn để đăng từ trang kết quả. Phiên được lưu trên máy trong thư mục dữ liệu thử nghiệm. Hãy bảo mật cookie như mật khẩu. Ngắt kết nối sẽ xóa bản lưu trên máy này."}
      </p>

      {bridgeOffline && (
        <div
          role="alert"
          className="rounded-xl border border-amber-300/70 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-500/40 dark:bg-amber-950/40 dark:text-amber-200"
        >
          <strong>Host Chrome Bridge trên Windows chưa chạy.</strong> Hãy mở PowerShell trong thư
          mục dự án và chạy <code className="font-mono">.\scripts\bridge.ps1</code>, sau đó tải
          lại trang này.
        </div>
      )}

      {!isHostChrome && data?.available === false && (
        <p role="alert">Thiếu autotok hoặc Chromium. Hãy dựng lại môi trường thử nghiệm.</p>
      )}
      {isError && <p role="alert">Không đọc được trạng thái phiên. Hãy kiểm tra máy chủ.</p>}

      {legacyCookieInBridgeMode && (
        <div
          role="alert"
          className="rounded-xl border border-amber-300/70 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-500/40 dark:bg-amber-950/40 dark:text-amber-200"
        >
          Máy đang lưu phiên <strong>cookie dán tay cũ</strong> (dễ làm văng tài khoản trên điện
          thoại). Hãy bấm <strong>Đăng nhập bằng Chrome riêng (Quét mã QR)</strong> bên dưới để
          chuyển sang phiên Chrome độc lập an toàn hơn.
        </div>
      )}

      {data?.account_name && (
        <div className="flex flex-wrap items-center gap-3 rounded-xl bg-cream-soft p-3 text-sm">
          <div className="min-w-0 flex-1 break-words">
            <strong>{data.account_name}</strong>
            {data.provider === "host_chrome" && " · Chrome riêng (Windows)"}
            {data.datacenter && " · " + data.datacenter}
            {data.has_proxy && " · Có proxy"}
            <p className="text-xs text-ink-soft">
              {data.last_checked_at
                ? "Lần kiểm tra gần nhất " + new Date(data.last_checked_at).toLocaleString("vi-VN")
                : "Đã lưu trên máy, chưa kiểm tra với TikTok"}
            </p>
          </div>
          <button
            className="btn-ghost"
            disabled={!!busy || !data.available}
            onClick={() => void send("check")}
          >
            {busy === "check" ? "Đang kiểm tra..." : "Kiểm tra phiên"}
          </button>
          <button className="btn-ghost" disabled={!!busy} onClick={() => void send("disconnect")}>
            Ngắt kết nối
          </button>
        </div>
      )}

      {isHostChrome ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-end gap-3 rounded-xl border border-line bg-cream-soft/60 p-3">
            <label className="min-w-[200px] flex-1 text-sm font-semibold">
              Tên tài khoản gợi nhớ
              <input
                className="input mt-1"
                value={chromeLabel}
                onChange={e => setChromeLabel(e.target.value)}
                placeholder={data?.account_name ?? "default"}
                maxLength={128}
              />
            </label>
            <button
              type="button"
              className="btn-primary"
              disabled={!!busy || !data?.bridge_online}
              onClick={() => void send("open-login")}
            >
              {busy === "open-login"
                ? "Đang chờ quét mã QR..."
                : "Đăng nhập bằng Chrome riêng (Quét mã QR)"}
            </button>
          </div>

          <details className="rounded-xl border border-line/80 bg-cream-soft/40 p-3 text-sm">
            <summary className="cursor-pointer font-semibold text-ink-soft">
              Chế độ cũ: Dán sessionid thủ công (Không khuyến nghị — dễ văng điện thoại)
            </summary>
            <div className="mt-3 space-y-3">
              <p className="text-xs text-rose-700 dark:text-rose-300">
                Cảnh báo: Sao chép sessionid từ trình duyệt khác sang Docker có thể khiến TikTok
                thu hồi phiên và đăng xuất tài khoản trên điện thoại. Chỉ dùng khi cần kiểm thử kỹ
                thuật.
              </p>
              {cookieForm}
            </div>
          </details>
        </div>
      ) : (
        cookieForm
      )}

      {message && (
        <p role="status" className="text-sm text-emerald-700 dark:text-emerald-300">
          {message}
        </p>
      )}
      {(error || data?.last_error) && (
        <p role="alert" className="text-sm text-rose-700 dark:text-rose-300">
          {error || data?.last_error}
        </p>
      )}
    </section>
  );
}
