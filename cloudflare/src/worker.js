/**
 * Cloudflare Worker: Frontend + API Gateway + R2 Storage
 * Bridges to Coolify Colab-CLI Launcher (to auto-boot Colab) & proxies heavy work to Colab Tunnel.
 */

const KV_TUNNEL_KEY = "active_colab_worker_url";

function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Access-Control-Allow-Origin": "*",
    },
  });
}

async function getColabWorkerUrl(env) {
  if (env.KARAOKE_KV) {
    const kvUrl = await env.KARAOKE_KV.get(KV_TUNNEL_KEY);
    if (kvUrl) return kvUrl.replace(/\/+$/, "");
  }
  return (env.COLAB_WORKER_URL || "").replace(/\/+$/, "");
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;

    if (request.method === "OPTIONS") {
      return new Response(null, {
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
          "Access-Control-Allow-Headers": "Content-Type, Authorization, X-Worker-Secret",
        },
      });
    }

    // 1. Colab / Launcher registration endpoint
    if (path === "/api/worker/register" && request.method === "POST") {
      const secret = request.headers.get("X-Worker-Secret") || "";
      if (env.WORKER_SECRET && secret !== env.WORKER_SECRET) {
        return jsonResponse({ error: "Unauthorized" }, 401);
      }
      const body = await request.json().catch(() => ({}));
      const tunnelUrl = (body.tunnel_url || "").trim().replace(/\/+$/, "");
      if (!tunnelUrl) {
        if (env.KARAOKE_KV) {
          await env.KARAOKE_KV.delete(KV_TUNNEL_KEY);
        }
        return jsonResponse({ ok: true, cleared: true });
      }
      if (!tunnelUrl.startsWith("https://")) {
        return jsonResponse({ error: "Invalid tunnel_url" }, 400);
      }
      if (env.KARAOKE_KV) {
        await env.KARAOKE_KV.put(KV_TUNNEL_KEY, tunnelUrl);
      }
      return jsonResponse({ ok: true, tunnel_url: tunnelUrl });
    }

    // 2. Auto-provision & status via Coolify Colab-CLI Launcher
    if (path === "/api/colab/provision" && request.method === "POST") {
      if (!env.COLAB_LAUNCHER_URL) {
        return jsonResponse({
          status: "awaiting_colab",
          ready: false,
          message: "Chưa cấu hình COLAB_LAUNCHER_URL trên Worker.",
        });
      }
      const resp = await fetch(`${env.COLAB_LAUNCHER_URL.replace(/\/+$/, "")}/provision`, {
        method: "POST",
        headers: { "X-Launcher-Secret": env.LAUNCHER_SECRET || "" },
      });
      const data = await resp.json();
      if (data.comfyui_url && env.KARAOKE_KV) {
        const cur = await env.KARAOKE_KV.get(KV_TUNNEL_KEY);
        if (cur !== data.comfyui_url) {
          await env.KARAOKE_KV.put(KV_TUNNEL_KEY, data.comfyui_url);
        }
      }
      return jsonResponse(data, resp.status);
    }

    if (path === "/api/colab/status" && request.method === "GET") {
      if (env.COLAB_LAUNCHER_URL) {
        try {
          const resp = await fetch(`${env.COLAB_LAUNCHER_URL.replace(/\/+$/, "")}/status`, {
            headers: { "X-Launcher-Secret": env.LAUNCHER_SECRET || "" },
          });
          const data = await resp.json();
          return jsonResponse(data, resp.status);
        } catch (err) {
          return jsonResponse({
            status: "error",
            ready: false,
            message: `Không gọi được Coolify Launcher: ${err.message}`,
          }, 502);
        }
      }
    }

    // 3. Manual Colab Tunnel URL override
    if (path === "/api/colab/connect" && request.method === "POST") {
      const body = await request.json().catch(() => ({}));
      const target = (body.url || "").trim().replace(/\/+$/, "");
      if (!target) return jsonResponse({ error: "Missing URL" }, 400);
      if (env.KARAOKE_KV) {
        await env.KARAOKE_KV.put(KV_TUNNEL_KEY, target);
      }
      return jsonResponse({ status: "ready", ready: true, comfyui_url: target, message: `Đã lưu URL: ${target}` });
    }

    // 3b. Instant curated stock videos from Edge (zero-latency, always valid 200 OK URLs)
    if (path === "/api/stock-videos" && request.method === "GET") {
      const q = (url.searchParams.get("q") || "").trim().toLowerCase();
      const curated = [
        {
          id: "green_field",
          title: "Đồng Cỏ Xanh Quê Hương",
          category: "Quê hương / Bolero",
          duration: 16,
          thumbnail: "https://images.pexels.com/videos/2098989/free-video-2098989.jpg?auto=compress&cs=tinysrgb&w=480",
          url: "https://videos.pexels.com/video-files/2098989/2098989-hd_1920_1080_30fps.mp4",
        },
        {
          id: "sunset_river",
          title: "Hoàng Hôn Trên Sông",
          category: "Trữ tình",
          duration: 20,
          thumbnail: "https://images.pexels.com/videos/856973/free-video-856973.jpg?auto=compress&cs=tinysrgb&w=480",
          url: "https://videos.pexels.com/video-files/856973/856973-hd_1920_1080_25fps.mp4",
        },
        {
          id: "ocean_waves",
          title: "Sóng Biển Chiều Tà",
          category: "Thư giãn / Acoustic",
          duration: 14,
          thumbnail: "https://images.pexels.com/videos/1093662/free-video-1093662.jpg?auto=compress&cs=tinysrgb&w=480",
          url: "https://videos.pexels.com/video-files/1093662/1093662-hd_1920_1080_30fps.mp4",
        },
        {
          id: "city_night_lights",
          title: "Đèn Đêm Thành Phố",
          category: "Nhạc trẻ / Remix",
          duration: 16,
          thumbnail: "https://images.pexels.com/videos/3121459/free-video-3121459.jpg?auto=compress&cs=tinysrgb&w=480",
          url: "https://videos.pexels.com/video-files/3121459/3121459-uhd_2560_1440_24fps.mp4",
        },
        {
          id: "clouds_sky",
          title: "Mây Trời Bình Yên",
          category: "Nhạc nhẹ / Ballad",
          duration: 15,
          thumbnail: "https://images.pexels.com/videos/855564/free-video-855564.jpg?auto=compress&cs=tinysrgb&w=480",
          url: "https://videos.pexels.com/video-files/855564/855564-hd_1920_1080_24fps.mp4",
        },
      ];
      const filtered = q
        ? curated.filter((v) => v.title.toLowerCase().includes(q) || v.category.toLowerCase().includes(q))
        : curated;
      return jsonResponse({ videos: filtered.length ? filtered : curated, source: "curated" });
    }

    // 4a. LoRA download for the Colab bootstrap (protected by WORKER_SECRET)
    if (path === "/api/worker/lora" && request.method === "GET") {
      const secret = request.headers.get("X-Worker-Secret") || "";
      if (!env.WORKER_SECRET || secret !== env.WORKER_SECRET) {
        return jsonResponse({ error: "Unauthorized" }, 401);
      }
      const obj = await env.KARAOKE_BUCKET.get("loras/ar_lora_inst_v3abc_comfyui.safetensors");
      if (!obj) return jsonResponse({ error: "LoRA not found in R2" }, 404);
      return new Response(obj.body, {
        headers: { "Content-Type": "application/octet-stream", "Content-Length": String(obj.size) },
      });
    }

    // 4b. Fast upload via R2 Edge -> Colab pulls over 1Gbps datacenter network (bypasses tunnel upload throttling)
    if (path === "/api/upload/file" && request.method === "POST" && env.KARAOKE_BUCKET) {
      const colabBase = await getColabWorkerUrl(env);
      if (!colabBase) {
        return jsonResponse({ detail: "Máy tạo nhạc chưa sẵn sàng. Vui lòng đợi đèn chuyển xanh." }, 503);
      }
      const form = await request.formData();
      const file = form.get("file");
      const kind = String(form.get("kind") || "general");
      if (!file || typeof file === "string") {
        return jsonResponse({ detail: "Chưa chọn file." }, 400);
      }
      const key = `uploads/${Date.now()}_${file.name.replace(/[^a-zA-Z0-9._-]/g, "_")}`;
      await env.KARAOKE_BUCKET.put(key, await file.arrayBuffer(), {
        httpMetadata: { contentType: file.type || "application/octet-stream" },
      });
      const r2PublicUrl = `${url.origin}/api/r2/files/${encodeURIComponent(key)}`;

      if (env.COLAB_LAUNCHER_URL) {
        ctx.waitUntil(
          fetch(`${env.COLAB_LAUNCHER_URL.replace(/\/+$/, "")}/touch`, {
            method: "POST",
            headers: { "X-Launcher-Secret": env.LAUNCHER_SECRET || "" },
          }).catch(() => {})
        );
      }

      const resp = await fetch(`${colabBase}/api/upload/from-url`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: r2PublicUrl, original_name: file.name, kind }),
      });
      if (resp.status === 502 || resp.status === 503 || resp.status === 504) {
        return jsonResponse(
          { detail: "Kết nối tới máy Colab bị gián đoạn (502). Vui lòng bấm 'Bật lại Colab' trong Cài đặt kỹ thuật." },
          502
        );
      }
      const outHeaders = new Headers(resp.headers);
      outHeaders.set("Access-Control-Allow-Origin", "*");
      return new Response(resp.body, { status: resp.status, headers: outHeaders });
    }

    // 4. R2 Storage endpoints
    if (path === "/api/r2/upload" && request.method === "POST") {
      if (!env.KARAOKE_BUCKET) {
        return jsonResponse({ error: "R2 bucket KARAOKE_BUCKET chưa được cấu hình" }, 500);
      }
      const form = await request.formData();
      const file = form.get("file");
      if (!file || typeof file === "string") {
        return jsonResponse({ error: "Missing file" }, 400);
      }
      const key = `${Date.now()}_${file.name.replace(/[^a-zA-Z0-9._-]/g, "_")}`;
      await env.KARAOKE_BUCKET.put(key, await file.arrayBuffer(), {
        httpMetadata: { contentType: file.type || "application/octet-stream" },
      });
      return jsonResponse({ key, url: `/api/r2/files/${encodeURIComponent(key)}` });
    }

    if (path.startsWith("/api/r2/files/") && request.method === "GET") {
      if (!env.KARAOKE_BUCKET) {
        return jsonResponse({ error: "R2 bucket not configured" }, 500);
      }
      const key = decodeURIComponent(path.replace("/api/r2/files/", ""));
      const obj = await env.KARAOKE_BUCKET.get(key);
      if (!obj) return new Response("Not found", { status: 404 });
      const headers = new Headers();
      obj.writeHttpMetadata(headers);
      headers.set("etag", obj.httpEtag);
      return new Response(obj.body, { headers });
    }

    // 5. Proxy remaining /api/* and /files/* to Colab Worker
    if (path.startsWith("/api/") || path.startsWith("/files/")) {
      const colabBase = await getColabWorkerUrl(env);
      if (!colabBase) {
        return jsonResponse({ detail: "Colab Worker chưa sẵn sàng." }, 503);
      }
      // Notify Coolify Launcher of real user activity (exclude passive status polling)
      if (
        env.COLAB_LAUNCHER_URL &&
        (path.startsWith("/api/upload/") ||
          path.startsWith("/api/beat/") ||
          path.startsWith("/api/karaoke/") ||
          path.startsWith("/api/jobs/"))
      ) {
        ctx.waitUntil(
          fetch(`${env.COLAB_LAUNCHER_URL.replace(/\/+$/, "")}/touch`, {
            method: "POST",
            headers: { "X-Launcher-Secret": env.LAUNCHER_SECRET || "" },
          }).catch(() => {})
        );
      }
      const targetUrl = `${colabBase}${path}${url.search}`;
      const proxyHeaders = new Headers(request.headers);
      proxyHeaders.delete("host");
      const init = { method: request.method, headers: proxyHeaders };
      if (request.method !== "GET" && request.method !== "HEAD") {
        init.body = request.body;
      }
      const resp = await fetch(targetUrl, init);
      const outHeaders = new Headers(resp.headers);
      outHeaders.set("Access-Control-Allow-Origin", "*");
      return new Response(resp.body, { status: resp.status, headers: outHeaders });
    }

    // Rewrite /static/* -> /* for Workers [assets] (since ../static is the asset root)
    if (path.startsWith("/static/")) {
      const assetUrl = new URL(request.url);
      assetUrl.pathname = path.replace(/^\/static/, "");
      return env.ASSETS.fetch(new Request(assetUrl.toString(), request));
    }

    return env.ASSETS.fetch(request);
  },
};
