const state = {
  refAudioFilename: null,
  activeBeatFilename: null,
  activeBeatSource: "outputs",
  bgType: "stock",
  bgValue: "",
  watermarkFilename: "",
  tapSyncActive: false,
  tapLines: [],
  tapIndex: 0,
};

const $ = (id) => document.getElementById(id);

async function safeJson(r) {
  const txt = await r.text();
  try {
    return JSON.parse(txt);
  } catch {
    throw new Error(`Máy chủ trả về phản hồi không hợp lệ (HTTP ${r.status}). Vui lòng thử lại.`);
  }
}

async function waitForJob(jobId, onProgress) {
  for (let i = 0; i < 500; i++) {
    await new Promise((res) => setTimeout(res, 2500));
    const r = await fetch(`/api/jobs/${jobId}`);
    const data = await safeJson(r);
    if (!r.ok) throw new Error(data.detail || "Lỗi kiểm tra tiến trình");
    if (onProgress) onProgress(data);
    if (data.status === "done") return data.result;
    if (data.status === "error") throw new Error(data.error || "Xử lý thất bại");
  }
  throw new Error("Quá thời gian chờ xử lý (25 phút).");
}

const FALLBACK_THUMB =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="480" height="270"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#1e3a5f"/><stop offset="100%" stop-color="#2d5a27"/></linearGradient></defs><rect width="480" height="270" fill="url(#g)"/><text x="50%" y="52%" fill="#fff" font-family="sans-serif" font-size="22" text-anchor="middle">Video Nền</text></svg>'
  );

function updateColabUI(data) {
  const dot = $("statusDot");
  const title = $("statusTitle");
  const msg = $("statusMsg");
  const gpuPill = $("gpuPill");
  const logs = $("colabLogs");

  dot.className = "dot";
  if (data.ready) {
    dot.classList.add("ready");
    title.textContent = "Máy tạo nhạc đã sẵn sàng";
  } else if (data.status === "error" || data.status === "awaiting_colab") {
    dot.classList.add("error");
    title.textContent = "Chưa kết nối máy tạo nhạc";
  } else {
    title.textContent = "Đang khởi động máy tạo nhạc...";
  }

  gpuPill.textContent = data.gpu_type ? `GPU: ${data.gpu_type}` : "GPU: --";
  msg.textContent = data.message || "";
  if (data.comfyui_url && !$("manualComfyUrl").value) {
    $("manualComfyUrl").value = data.comfyui_url;
  }
  if (data.logs && data.logs.length) {
    logs.textContent = data.logs.join("\n");
    logs.scrollTop = logs.scrollHeight;
  }
}

let _isReady = false;
async function pollColabStatus() {
  try {
    const r = await fetch("/api/colab/status");
    const data = await safeJson(r);
    _isReady = Boolean(data.ready);
    updateColabUI(data);
  } catch (e) {
    console.error("Status poll failed:", e);
  }
}

async function triggerProvision() {
  try {
    const r = await fetch("/api/colab/provision", { method: "POST" });
    updateColabUI(await r.json());
  } catch (e) {
    console.error("Provision failed:", e);
  }
}

function uploadMedia(file, kind, onProgress) {
  return new Promise((resolve, reject) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("kind", kind);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload/file");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) {
        onProgress(Math.round((e.loaded / e.total) * 100));
      }
    };
    xhr.onload = () => {
      let data = {};
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        return reject(new Error(`Lỗi máy chủ (HTTP ${xhr.status})`));
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new Error(data.detail || `Tải file thất bại (${xhr.status})`));
    };
    xhr.onerror = () => reject(new Error("Mất kết nối mạng khi tải file"));
    xhr.send(fd);
  });
}

async function loadStockVideos(query = "") {
  const r = await fetch(`/api/stock-videos?q=${encodeURIComponent(query)}`);
  const data = await r.json();
  const grid = $("stockGrid");
  grid.innerHTML = "";

  data.videos.forEach((v, idx) => {
    const div = document.createElement("div");
    div.className = "stock-item";
    if (!state.bgValue && idx === 0) {
      state.bgType = "stock";
      state.bgValue = v.url;
      div.classList.add("active");
      $("selectedBgInfo").innerHTML = `Đang chọn: <strong>${v.title}</strong>`;
    } else if (state.bgType === "stock" && state.bgValue === v.url) {
      div.classList.add("active");
    }

    const img = document.createElement("img");
    img.src = v.thumbnail || FALLBACK_THUMB;
    img.alt = v.title;
    img.loading = "lazy";
    img.onerror = () => {
      img.onerror = null;
      img.src = FALLBACK_THUMB;
    };

    const meta = document.createElement("div");
    meta.className = "meta";
    meta.innerHTML = `<strong>${v.title}</strong><span>${v.category} • ${v.duration}s</span>`;

    div.appendChild(img);
    div.appendChild(meta);
    div.onclick = () => {
      document.querySelectorAll(".stock-item").forEach((el) => el.classList.remove("active"));
      div.classList.add("active");
      state.bgType = "stock";
      state.bgValue = v.url;
      $("selectedBgInfo").innerHTML = `Đang chọn: <strong>${v.title}</strong>`;
    };
    grid.appendChild(div);
  });
}

async function refreshBannerPreview() {
  const payload = {
    title: $("songTitle").value,
    singers: $("songSingers").value,
    beat_credit: $("beatCredit").value,
  };
  try {
    const r = await fetch("/api/karaoke/preview-banner", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await r.json();
    $("bannerPreviewImg").src = data.url;
  } catch (e) {
    console.error(e);
  }
}

function formatLrcTime(sec) {
  const m = Math.floor(sec / 60);
  const s = (sec % 60).toFixed(2).padStart(5, "0");
  return `${String(m).padStart(2, "0")}:${s}`;
}

function initEvents() {
  $("btnToggleTech").onclick = () => $("techDrawer").classList.toggle("hidden");
  $("btnToggleLogs").onclick = () => $("colabLogs").classList.toggle("hidden");
  $("btnProvision").onclick = triggerProvision;

  $("btnConnectUrl").onclick = async () => {
    const url = $("manualComfyUrl").value.trim();
    if (!url) return;
    const r = await fetch("/api/colab/connect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    updateColabUI(await r.json());
  };

  document.querySelectorAll(".style-card").forEach((btn) => {
    btn.onclick = () => {
      document.querySelectorAll(".style-card").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      $("stylePrompt").value = btn.dataset.style;
    };
  });

  document.querySelectorAll(".color-chip").forEach((btn) => {
    btn.onclick = () => {
      document.querySelectorAll(".color-chip").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      $("highlightColor").value = btn.dataset.color;
    };
  });

  $("refAudioInput").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    $("refAudioStatus").textContent = "Đang tải lên...";
    try {
      const res = await uploadMedia(file, "ref_audio", (pct) => {
        $("refAudioStatus").textContent = pct < 100 ? `Đang tải lên: ${pct}%...` : "Đang xử lý file trên Colab...";
      });
      state.refAudioFilename = res.filename;
      $("refAudioStatus").textContent = `Đã chọn: ${file.name} (${Math.round(res.duration || 0)} giây)`;
    } catch (err) {
      $("refAudioStatus").textContent = `Lỗi: ${err.message}`;
    }
  };

  $("directBeatInput").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    $("directBeatStatus").textContent = "Đang tải Beat lên...";
    try {
      const res = await uploadMedia(file, "beat_audio", (pct) => {
        $("directBeatStatus").textContent = pct < 100 ? `Đang tải lên: ${pct}%...` : "Đang xử lý Beat trên Colab...";
      });
      state.activeBeatFilename = res.filename;
      state.activeBeatSource = "uploads";
      $("directBeatStatus").textContent = `Đã chọn Beat: ${file.name}`;
      $("activeBeatName").textContent = file.name;
      $("beatAudioPlayer").src = res.url;
      $("beatPreviewBox").classList.remove("hidden");
    } catch (err) {
      $("directBeatStatus").textContent = `Lỗi: ${err.message}`;
    }
  };

  $("btnGenerateBeat").onclick = async () => {
    if (!state.refAudioFilename) {
      alert("Vui lòng bấm 'Chọn Bài Hát Gốc' ở Bước 1 trước nhé!");
      return;
    }
    const btn = $("btnGenerateBeat");
    btn.disabled = true;
    $("beatGenStatus").textContent = "Đang gửi yêu cầu tạo Beat lên Colab GPU...";
    $("beatGenLogs").textContent = "";
    $("beatGenLogs").classList.remove("hidden");

    const fd = new FormData();
    fd.append("ref_audio_filename", state.refAudioFilename);
    fd.append("style", $("stylePrompt").value);
    fd.append("lyrics", $("lyricsInput").value);
    fd.append("max_duration", $("maxDuration").value);
    fd.append("seed", $("seedInput").value);
    fd.append("use_lora", $("useLora").checked ? "true" : "false");
    fd.append("lora_strength", $("loraStrength").value);

    try {
      const r = await fetch("/api/beat/generate", { method: "POST", body: fd });
      const job = await safeJson(r);
      if (!r.ok) throw new Error(job.detail || "Tạo beat thất bại");

      const data = job.job_id
        ? await waitForJob(job.job_id, (j) => {
            if (j.message) $("beatGenStatus").textContent = j.message;
            if (j.logs && j.logs.length) {
              $("beatGenLogs").textContent = j.logs.join("\n");
              $("beatGenLogs").scrollTop = $("beatGenLogs").scrollHeight;
            }
          })
        : job;
      state.activeBeatFilename = data.filename;
      state.activeBeatSource = "outputs";
      $("activeBeatName").textContent = data.filename;
      $("beatAudioPlayer").src = data.url;
      $("beatPreviewBox").classList.remove("hidden");
      $("beatGenStatus").textContent = `Đã tạo xong Beat (${Math.round(data.duration || 0)} giây)!`;
    } catch (err) {
      $("beatGenStatus").textContent = `Có lỗi: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  };

  $("btnSearchStock").onclick = () => loadStockVideos($("stockSearchInput").value);
  $("stockSearchInput").onkeydown = (e) => {
    if (e.key === "Enter") loadStockVideos($("stockSearchInput").value);
  };

  $("bgUploadInput").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    $("selectedBgInfo").textContent = "Đang tải video lên...";
    try {
      const res = await uploadMedia(file, "bg_video", (pct) => {
        $("selectedBgInfo").textContent = pct < 100 ? `Đang tải video lên: ${pct}%...` : "Đang xử lý video trên Colab...";
      });
      state.bgType = "upload";
      state.bgValue = res.filename;
      document.querySelectorAll(".stock-item").forEach((el) => el.classList.remove("active"));
      $("selectedBgInfo").innerHTML = `Đã chọn video của bạn: <strong>${file.name}</strong>`;
    } catch (err) {
      $("selectedBgInfo").textContent = `Lỗi tải video: ${err.message}`;
    }
  };

  $("watermarkInput").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    $("watermarkStatus").textContent = "Đang tải logo...";
    try {
      const res = await uploadMedia(file, "watermark");
      state.watermarkFilename = res.filename;
      $("watermarkStatus").textContent = `Đã chọn: ${file.name}`;
    } catch (err) {
      $("watermarkStatus").textContent = `Lỗi: ${err.message}`;
    }
  };

  $("wmOpacity").oninput = () => ($("wmOpacityVal").textContent = $("wmOpacity").value);
  $("wmWidth").oninput = () => ($("wmWidthVal").textContent = $("wmWidth").value);

  $("btnRefreshBanner").onclick = refreshBannerPreview;
  ["songTitle", "songSingers", "beatCredit"].forEach((id) => {
    $(id).addEventListener("change", refreshBannerPreview);
  });

  $("btnStartTapSync").onclick = () => {
    const player = $("beatAudioPlayer");
    if (!player.src) {
      alert("Hãy tạo Beat hoặc chọn sẵn Beat ở Bước 1 trước!");
      return;
    }
    const lines = $("lyricsInput")
      .value.split("\n")
      .map((s) => s.trim())
      .filter((s) => s && !/^\[.*\]$/.test(s));
    if (!lines.length) {
      alert("Chưa có lời bài hát!");
      return;
    }
    state.tapSyncActive = true;
    state.tapLines = lines.map((t) => ({
      text: t.replace(/^\[\d{1,2}:\d{2}(?:\.\d{1,3})?\]\s*/, ""),
      start: null,
    }));
    state.tapIndex = 0;
    $("tapSyncPanel").classList.remove("hidden");
    $("tapCurrentLine").textContent = state.tapLines[0].text;
    $("tapProgress").textContent = `0 / ${state.tapLines.length}`;
    player.currentTime = 0;
    player.play();
  };

  const markCurrentTap = () => {
    if (!state.tapSyncActive || state.tapIndex >= state.tapLines.length) return;
    state.tapLines[state.tapIndex].start = $("beatAudioPlayer").currentTime;
    state.tapIndex += 1;
    $("tapProgress").textContent = `${state.tapIndex} / ${state.tapLines.length}`;
    if (state.tapIndex < state.tapLines.length) {
      $("tapCurrentLine").textContent = state.tapLines[state.tapIndex].text;
    } else {
      finishTapSync();
    }
  };

  const finishTapSync = () => {
    state.tapSyncActive = false;
    $("tapSyncPanel").classList.add("hidden");
    const stamped = state.tapLines.filter((x) => x.start !== null);
    if (!stamped.length) return;
    $("lyricsInput").value = stamped.map((x) => `[${formatLrcTime(x.start)}] ${x.text}`).join("\n");
  };

  $("btnTapMark").onclick = markCurrentTap;
  $("btnStopTapSync").onclick = finishTapSync;
  $("btnClearSync").onclick = () => {
    $("lyricsInput").value = $("lyricsInput").value.replace(/^\[\d{1,2}:\d{2}(?:\.\d{1,3})?\]\s*/gm, "");
  };

  $("btnRenderVideo").onclick = async () => {
    if (!state.activeBeatFilename) {
      alert("Bạn cần tạo Beat hoặc chọn sẵn file Beat ở Bước 1 trước!");
      return;
    }
    if (!state.bgValue) {
      alert("Vui lòng chọn 1 hình nền video ở Bước 2!");
      return;
    }

    const btn = $("btnRenderVideo");
    btn.disabled = true;
    $("renderStatus").textContent = "Đang ghép video, lời hát và nhạc Beat... vui lòng đợi chút nhé!";

    const fd = new FormData();
    fd.append("beat_filename", state.activeBeatFilename);
    fd.append("beat_source", state.activeBeatSource);
    fd.append("bg_type", state.bgType);
    fd.append("bg_value", state.bgValue);
    fd.append("title", $("songTitle").value);
    fd.append("singers", $("songSingers").value);
    fd.append("beat_credit", $("beatCredit").value);
    fd.append("intro_duration", $("introDuration").value);
    fd.append("lyrics_raw", $("lyricsInput").value);
    fd.append("highlight_color", $("highlightColor").value);
    fd.append("watermark_filename", state.watermarkFilename);
    fd.append("watermark_position", $("wmPosition").value);
    fd.append("watermark_opacity", $("wmOpacity").value);
    fd.append("watermark_width", $("wmWidth").value);

    try {
      const r = await fetch("/api/karaoke/render", { method: "POST", body: fd });
      const job = await safeJson(r);
      if (!r.ok) throw new Error(job.detail || "Xuất video thất bại");

      const data = job.job_id ? await waitForJob(job.job_id) : job;
      $("finalVideoPlayer").src = data.video_url;
      $("downloadVideoLink").href = data.video_url;
      $("downloadVideoLink").download = data.video_filename;
      $("finalVideoBox").classList.remove("hidden");
      $("renderStatus").textContent = "🎉 Đã xuất xong Video Karaoke! Bấm nút bên dưới để tải về máy.";
    } catch (err) {
      $("renderStatus").textContent = `Có lỗi khi xuất video: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  };
}

window.addEventListener("DOMContentLoaded", () => {
  initEvents();
  loadStockVideos();
  refreshBannerPreview();
  triggerProvision();
  setInterval(() => {
    if (!_isReady) pollColabStatus();
  }, 5000);
  setInterval(() => {
    if (_isReady) pollColabStatus();
  }, 30000);
});
