const state = {
  refAudioFilename: null,
  activeBeatFilename: null,
  activeBeatSource: "outputs", // "outputs" | "uploads"
  bgType: "stock",             // "stock" | "upload"
  bgValue: "",
  watermarkFilename: "",
  timedLines: [],
  tapSyncActive: false,
  tapLines: [],
  tapIndex: 0,
};

const $ = (id) => document.getElementById(id);

function updateColabUI(data) {
  const dot = $("statusDot");
  const title = $("statusTitle");
  const msg = $("statusMsg");
  const gpuPill = $("gpuPill");
  const logs = $("colabLogs");

  dot.className = "dot";
  if (data.ready) {
    dot.classList.add("ready");
    title.textContent = "Colab & ComfyUI Sẵn Sàng";
  } else if (data.status === "error" || data.status === "awaiting_colab") {
    dot.classList.add("error");
    title.textContent = data.status === "awaiting_colab" ? "Chờ kết nối Colab" : "Lỗi Colab";
  } else {
    title.textContent = "Đang khởi tạo Colab...";
  }

  gpuPill.textContent = data.gpu_type ? `GPU: ${data.gpu_type}` : "Chưa có GPU";
  msg.textContent = data.message || "";
  if (data.comfyui_url && !$("manualComfyUrl").value) {
    $("manualComfyUrl").value = data.comfyui_url;
  }
  if (data.logs && data.logs.length) {
    logs.textContent = data.logs.join("\n");
    logs.scrollTop = logs.scrollHeight;
  }
}

async function pollColabStatus() {
  try {
    const r = await fetch("/api/colab/status");
    const data = await r.json();
    updateColabUI(data);
  } catch (e) {
    console.error("Status poll failed:", e);
  }
}

async function triggerProvision() {
  try {
    const r = await fetch("/api/colab/provision", { method: "POST" });
    const data = await r.json();
    updateColabUI(data);
  } catch (e) {
    console.error("Provision failed:", e);
  }
}

async function uploadMedia(file, kind) {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("kind", kind);
  const r = await fetch("/api/upload/file", { method: "POST", body: fd });
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    throw new Error(err.detail || "Upload thất bại");
  }
  return r.json();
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
      $("selectedBgInfo").innerHTML = `Đã chọn: <strong>${v.title}</strong>`;
    } else if (state.bgType === "stock" && state.bgValue === v.url) {
      div.classList.add("active");
    }

    div.innerHTML = `
      <img src="${v.thumbnail}" alt="${v.title}" loading="lazy" />
      <div class="meta">
        <strong>${v.title}</strong>
        <span>${v.category} • ${v.duration}s</span>
      </div>
    `;
    div.onclick = () => {
      document.querySelectorAll(".stock-item").forEach((el) => el.classList.remove("active"));
      div.classList.add("active");
      state.bgType = "stock";
      state.bgValue = v.url;
      $("selectedBgInfo").innerHTML = `Đã chọn: <strong>${v.title}</strong>`;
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
  const r = await fetch("/api/karaoke/preview-banner", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await r.json();
  $("bannerPreviewImg").src = data.url;
}

function formatLrcTime(sec) {
  const m = Math.floor(sec / 60);
  const s = (sec % 60).toFixed(2).padStart(5, "0");
  return `${String(m).padStart(2, "0")}:${s}`;
}

function initEvents() {
  $("btnProvision").onclick = triggerProvision;

  $("btnToggleLogs").onclick = () => {
    $("colabLogs").classList.toggle("hidden");
  };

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

  document.querySelectorAll(".chip").forEach((btn) => {
    btn.onclick = () => {
      $("stylePrompt").value = btn.dataset.style;
    };
  });

  $("refAudioInput").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    $("refAudioStatus").textContent = "Đang upload nhạc mẫu...";
    try {
      const res = await uploadMedia(file, "ref_audio");
      state.refAudioFilename = res.filename;
      $("refAudioStatus").textContent = `Đã upload: ${file.name} (${Math.round(res.duration || 0)}s)`;
    } catch (err) {
      $("refAudioStatus").textContent = `Lỗi: ${err.message}`;
    }
  };

  $("directBeatInput").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    $("directBeatStatus").textContent = "Đang upload beat...";
    try {
      const res = await uploadMedia(file, "beat_audio");
      state.activeBeatFilename = res.filename;
      state.activeBeatSource = "uploads";
      $("directBeatStatus").textContent = `Đã chọn beat: ${file.name} (${Math.round(res.duration || 0)}s)`;
      $("activeBeatName").textContent = file.name;
      $("beatAudioPlayer").src = res.url;
      $("beatPreviewBox").classList.remove("hidden");
    } catch (err) {
      $("directBeatStatus").textContent = `Lỗi: ${err.message}`;
    }
  };

  $("btnGenerateBeat").onclick = async () => {
    if (!state.refAudioFilename) {
      alert("Vui lòng chọn file nhạc mẫu (Reference Audio) trước!");
      return;
    }
    const btn = $("btnGenerateBeat");
    btn.disabled = true;
    $("beatGenStatus").textContent = "Đang gửi workflow YuE2 + LoRA lên Colab GPU...";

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
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || "Tạo beat thất bại");

      state.activeBeatFilename = data.filename;
      state.activeBeatSource = "outputs";
      $("activeBeatName").textContent = data.filename;
      $("beatAudioPlayer").src = data.url;
      $("beatPreviewBox").classList.remove("hidden");
      $("beatGenStatus").textContent = `Hoàn tất! Thời lượng: ${Math.round(data.duration || 0)}s`;
    } catch (err) {
      $("beatGenStatus").textContent = `Lỗi: ${err.message}`;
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
    $("selectedBgInfo").textContent = "Đang upload video nền...";
    try {
      const res = await uploadMedia(file, "bg_video");
      state.bgType = "upload";
      state.bgValue = res.filename;
      document.querySelectorAll(".stock-item").forEach((el) => el.classList.remove("active"));
      $("selectedBgInfo").innerHTML = `Đã upload video nền: <strong>${file.name}</strong>`;
    } catch (err) {
      $("selectedBgInfo").textContent = `Lỗi upload video: ${err.message}`;
    }
  };

  $("watermarkInput").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    $("watermarkStatus").textContent = "Đang upload watermark...";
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

  // Tap-to-Sync logic
  $("btnStartTapSync").onclick = () => {
    const player = $("beatAudioPlayer");
    if (!player.src) {
      alert("Hãy tạo beat hoặc upload beat trước khi Tap-to-Sync!");
      return;
    }
    const lines = $("lyricsInput")
      .value.split("\n")
      .map((s) => s.trim())
      .filter((s) => s && !/^\[.*\]$/.test(s));
    if (!lines.length) {
      alert("Chưa có lời bài hát để đồng bộ!");
      return;
    }
    state.tapSyncActive = true;
    state.tapLines = lines.map((t) => ({ text: t.replace(/^\[\d{1,2}:\d{2}(?:\.\d{1,3})?\]\s*/, ""), start: null }));
    state.tapIndex = 0;
    $("tapSyncPanel").classList.remove("hidden");
    $("tapCurrentLine").textContent = state.tapLines[0].text;
    $("tapProgress").textContent = `0 / ${state.tapLines.length}`;
    player.currentTime = 0;
    player.play();
  };

  const markCurrentTap = () => {
    if (!state.tapSyncActive || state.tapIndex >= state.tapLines.length) return;
    const t = $("beatAudioPlayer").currentTime;
    state.tapLines[state.tapIndex].start = t;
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
    const lrcText = stamped.map((x) => `[${formatLrcTime(x.start)}] ${x.text}`).join("\n");
    $("lyricsInput").value = lrcText;
  };

  $("btnTapMark").onclick = markCurrentTap;
  $("btnStopTapSync").onclick = finishTapSync;
  $("btnClearSync").onclick = () => {
    $("lyricsInput").value = $("lyricsInput").value.replace(/^\[\d{1,2}:\d{2}(?:\.\d{1,3})?\]\s*/gm, "");
  };

  document.addEventListener("keydown", (e) => {
    if (state.tapSyncActive && e.code === "Space" && document.activeElement.tagName !== "TEXTAREA" && document.activeElement.tagName !== "INPUT") {
      e.preventDefault();
      markCurrentTap();
    }
  });

  // Render Final MP4
  $("btnRenderVideo").onclick = async () => {
    if (!state.activeBeatFilename) {
      alert("Vui lòng tạo beat bằng YuE2 hoặc upload file beat trước!");
      return;
    }
    if (!state.bgValue) {
      alert("Vui lòng chọn video nền!");
      return;
    }

    const btn = $("btnRenderVideo");
    btn.disabled = true;
    $("renderStatus").textContent = "Đang tải video nền & render FFmpeg (Intro + Sub Karaoke + Watermark)...";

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
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || "Render thất bại");

      $("finalVideoPlayer").src = data.video_url;
      $("downloadVideoLink").href = data.video_url;
      $("downloadVideoLink").download = data.video_filename;
      $("finalVideoBox").classList.remove("hidden");
      $("renderStatus").textContent = `Xuất video thành công: ${data.video_filename}`;
    } catch (err) {
      $("renderStatus").textContent = `Lỗi render: ${err.message}`;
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
  setInterval(pollColabStatus, 4000);
});
