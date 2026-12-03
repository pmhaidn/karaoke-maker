import asyncio
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import httpx

from .config import COLAB_GPU_TIERS, DEFAULT_LORA_PATH

IDLE_TIMEOUT_SECONDS = int(os.environ.get("IDLE_TIMEOUT_SECONDS", "900"))  # 15 minutes
LORA_DOWNLOAD_URL = os.environ.get("LORA_DOWNLOAD_URL", "").strip()
LORA_DOWNLOAD_SECRET = os.environ.get("LORA_DOWNLOAD_SECRET", "").strip()

# Persist Google ADC credentials if provided via Coolify env var
_ADC_JSON = os.environ.get("GOOGLE_ADC_JSON", "").strip()
_ADC_PATH = Path.home() / ".config" / "gcloud" / "application_default_credentials.json"
if _ADC_JSON:
    _ADC_PATH.parent.mkdir(parents=True, exist_ok=True)
    _ADC_PATH.write_text(_ADC_JSON, encoding="utf-8")
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(_ADC_PATH)


COMFYUI_BOOTSTRAP_SH = r'''#!/usr/bin/env bash
set -euo pipefail

COMFY_DIR="/content/ComfyUI"
echo "[1/4] Checking GPU..."
nvidia-smi || true

if [ ! -d "$COMFY_DIR" ]; then
  echo "[2/4] Installing ComfyUI..."
  git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git "$COMFY_DIR"
  pip install -q -r "$COMFY_DIR/requirements.txt"
fi

echo "[3/4] Installing rgthree-comfy & YuE2 models..."
mkdir -p "$COMFY_DIR/custom_nodes" "$COMFY_DIR/models/checkpoints" "$COMFY_DIR/models/audio_encoders" "$COMFY_DIR/models/loras"
if [ ! -d "$COMFY_DIR/custom_nodes/rgthree-comfy" ]; then
  git clone --depth 1 https://github.com/rgthree/rgthree-comfy.git "$COMFY_DIR/custom_nodes/rgthree-comfy"
fi

if [ ! -f "$COMFY_DIR/models/checkpoints/yue2_3b_int8_convrot.safetensors" ]; then
  wget -q -O "$COMFY_DIR/models/checkpoints/yue2_3b_int8_convrot.safetensors" \
    "https://huggingface.co/Comfy-Org/YuE2/resolve/main/checkpoints/yue2_3b_int8_convrot.safetensors"
fi

if [ ! -f "$COMFY_DIR/models/audio_encoders/sheetsage2_bf16.safetensors" ]; then
  wget -q -O "$COMFY_DIR/models/audio_encoders/sheetsage2_bf16.safetensors" \
    "https://huggingface.co/Comfy-Org/YuE2/resolve/main/audio_encoders/sheetsage2_bf16.safetensors"
fi

LORA="$COMFY_DIR/models/loras/ar_lora_inst_v3abc_comfyui.safetensors"
if [ ! -s "$LORA" ] && [ -n "__LORA_URL__" ]; then
  echo "Downloading LoRA..."
  curl -fsSL -H "X-Worker-Secret: __LORA_SECRET__" -o "$LORA" "__LORA_URL__" || echo "WARN: LoRA download failed"
fi

echo "[4/4] Starting ComfyUI (port 8188) + HTTPS Tunnel..."
pkill -f "main.py --listen" || true
nohup bash -c "while true; do python $COMFY_DIR/main.py --listen 127.0.0.1 --port 8188 --enable-cors-header >> /tmp/comfyui.log 2>&1; sleep 2; done" >/dev/null 2>&1 &
sleep 8

if ! command -v cloudflared >/dev/null 2>&1; then
  wget -q -O /usr/local/bin/cloudflared \
    "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
  chmod +x /usr/local/bin/cloudflared
fi

pkill -f "cloudflared tunnel" || true
pkill -f "localhost.run" || true
pkill -f "pinggy.io" || true

# 1. Try cloudflared quick tunnel (fail fast on 429)
nohup cloudflared tunnel --url http://127.0.0.1:8188 --no-autoupdate > /tmp/cloudflared.log 2>&1 &
for i in $(seq 1 12); do
  if grep -q "status 429" /tmp/cloudflared.log 2>/dev/null; then
    echo "cloudflared returned 429, switching to SSH tunnel..."
    pkill -f "cloudflared tunnel" || true
    break
  fi
  URL=$(grep -oE 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' /tmp/cloudflared.log | grep -v 'https://api\.trycloudflare\.com' | head -n 1 || true)
  if [ -n "$URL" ]; then
    echo "COMFYUI_READY_URL=$URL"
    exit 0
  fi
  sleep 2
done

# 2. Fallback: pinggy.io (more stable than localhost.run free tier)
nohup ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ServerAliveInterval=15 -p 443 -R0:127.0.0.1:8188 a.pinggy.io > /tmp/pinggy.log 2>&1 &
for i in $(seq 1 15); do
  URL=$(grep -oE 'https://[a-zA-Z0-9.-]+\.(free\.pinggy\.net|pinggy-free\.link|a\.free\.pinggy\.link)' /tmp/pinggy.log | head -n 1 || true)
  if [ -n "$URL" ]; then
    echo "COMFYUI_READY_URL=$URL"
    exit 0
  fi
  sleep 2
done

# 3. Fallback: localhost.run
nohup ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ServerAliveInterval=15 -R 80:127.0.0.1:8188 nokey@localhost.run > /tmp/lhr.log 2>&1 &
for i in $(seq 1 15); do
  URL=$(grep -oE 'https://[a-zA-Z0-9.-]+\.lhr\.life' /tmp/lhr.log | head -n 1 || true)
  if [ -n "$URL" ]; then
    echo "COMFYUI_READY_URL=$URL"
    exit 0
  fi
  sleep 2
done

echo "Failed to get any HTTPS tunnel URL" >&2
exit 1
'''


@dataclass
class ColabState:
    status: str = "idle"
    ready: bool = False
    progress: int = 0
    message: str = "Chưa khởi tạo Colab runtime"
    gpu_type: Optional[str] = None
    comfyui_url: Optional[str] = None
    cli_available: bool = False
    cli_runner: Optional[str] = None
    lora_exists: bool = False
    lora_path: str = str(DEFAULT_LORA_PATH)
    logs: List[str] = field(default_factory=list)
    error: Optional[str] = None
    last_activity: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "ready": self.ready,
            "progress": self.progress,
            "message": self.message,
            "gpu_type": self.gpu_type,
            "comfyui_url": self.comfyui_url,
            "cli_available": self.cli_available,
            "cli_runner": self.cli_runner,
            "lora_exists": self.lora_exists,
            "lora_path": self.lora_path,
            "idle_seconds": int(max(0, time.time() - self.last_activity)),
            "idle_timeout_seconds": IDLE_TIMEOUT_SECONDS,
            "logs": self.logs[-40:],
            "error": self.error,
        }


class ColabManager:
    def __init__(self) -> None:
        self.state = ColabState()
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None
        self._watchdog_task: Optional[asyncio.Task] = None
        env_url = os.environ.get("COMFYUI_URL", "").strip()
        if env_url:
            self.state.comfyui_url = env_url.rstrip("/")
        self._refresh_local_checks()

    def touch(self) -> None:
        self.state.last_activity = time.time()

    def _log(self, line: str) -> None:
        self.state.logs.append(line)
        if len(self.state.logs) > 200:
            self.state.logs = self.state.logs[-200:]

    def _refresh_local_checks(self) -> None:
        self.state.lora_exists = DEFAULT_LORA_PATH.exists() or bool(LORA_DOWNLOAD_URL)
        if shutil.which("colab"):
            self.state.cli_available = True
            self.state.cli_runner = "native"
        elif shutil.which("wsl"):
            try:
                res = subprocess.run(
                    ["wsl", "which", "colab"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if res.returncode == 0 and res.stdout.strip():
                    self.state.cli_available = True
                    self.state.cli_runner = "wsl"
            except Exception:
                pass

    def start_idle_watchdog(self) -> None:
        if self._watchdog_task is None or self._watchdog_task.done():
            self._watchdog_task = asyncio.create_task(self._idle_watchdog())

    async def _idle_watchdog(self) -> None:
        while True:
            await asyncio.sleep(60)
            try:
                if not self.state.ready:
                    continue
                idle_for = time.time() - self.state.last_activity
                if idle_for < IDLE_TIMEOUT_SECONDS:
                    continue
                self._log(f"Không có hoạt động trong {int(idle_for)}s. Tự động tắt Colab...")
                await self._cleanup_orphan_sessions()
                self.state.ready = False
                self.state.status = "idle"
                self.state.progress = 0
                self.state.comfyui_url = None
                self.state.gpu_type = None
                self.state.message = "Đã tự tắt Colab sau 15 phút không sử dụng để tiết kiệm compute unit."
            except Exception as exc:
                self._log(f"Watchdog error: {exc}")

    async def check_comfyui_health(self, url: Optional[str] = None) -> bool:
        target = (url or self.state.comfyui_url or "").rstrip("/")
        if not target:
            return False
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                r = await client.get(f"{target}/system_stats")
                if r.status_code == 200:
                    data = r.json()
                    devices = data.get("devices", [])
                    if devices:
                        self.state.gpu_type = devices[0].get("name", self.state.gpu_type or "GPU")
                    self.state.comfyui_url = target
                    self.state.ready = True
                    self.state.status = "ready"
                    self.state.progress = 100
                    self.state.error = None
                    self.state.message = f"ComfyUI sẵn sàng ({self.state.gpu_type or 'GPU'})"
                    return True
        except Exception:
            pass
        if self.state.ready:
            self.state.ready = False
            self.state.status = "idle"
            self.state.progress = 0
            self.state.message = "Kết nối Colab vừa bị ngắt. Bấm Bật lại Colab để kết nối lại."
        return False

    async def set_manual_url(self, url: str) -> dict:
        clean = url.strip().rstrip("/")
        if not clean.startswith("http"):
            clean = "https://" + clean
        self.state.comfyui_url = clean
        self.state.status = "checking"
        self.state.message = f"Đang kiểm tra kết nối tới {clean}..."
        ok = await self.check_comfyui_health(clean)
        if not ok:
            self.state.ready = False
            self.state.status = "error"
            self.state.error = f"Không kết nối được ComfyUI tại {clean}"
            self.state.message = self.state.error
        else:
            self.touch()
        return self.state.to_dict()

    async def start_auto_provision(self) -> dict:
        async with self._lock:
            self._refresh_local_checks()
            if self.state.comfyui_url and await self.check_comfyui_health():
                self.touch()
                return self.state.to_dict()
            if self._task and not self._task.done():
                return self.state.to_dict()
            self._task = asyncio.create_task(self._provision_pipeline())
            return self.state.to_dict()

    def _build_cmd(self, args: List[str]) -> List[str]:
        base = ["wsl", "colab"] if self.state.cli_runner == "wsl" else ["colab"]
        if _ADC_PATH.exists():
            return [*base, "--auth", "adc", *args]
        return [*base, *args]

    async def _run_cli(
        self, args: List[str], timeout: int = 120, stream: bool = False
    ) -> tuple[int, str, str]:
        cmd = self._build_cmd(args)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT if stream else asyncio.subprocess.PIPE,
        )
        if not stream:
            try:
                out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            except asyncio.TimeoutError:
                proc.kill()
                return 124, "", "Timed out"
            return (
                proc.returncode or 0,
                out_b.decode("utf-8", errors="replace"),
                err_b.decode("utf-8", errors="replace"),
            )

        lines: List[str] = []

        async def _read():
            assert proc.stdout is not None
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                ln = raw.decode("utf-8", errors="replace").rstrip()
                if ln:
                    lines.append(ln)
                    self._log(ln)
            await proc.wait()

        try:
            await asyncio.wait_for(_read(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            return 124, "\n".join(lines), "Timed out"
        return proc.returncode or 0, "\n".join(lines), ""

    async def _cleanup_orphan_sessions(self) -> None:
        try:
            import google.auth
            import google.auth.transport.requests
            import colab_cli.client as cl

            creds, _ = google.auth.default(
                scopes=[
                    "https://www.googleapis.com/auth/colaboratory",
                    "https://www.googleapis.com/auth/cloud-platform",
                ]
            )
            sess = google.auth.transport.requests.AuthorizedSession(creds)
            c = cl.Client(cl.Prod, sess)
            for a in c.list_assignments():
                self._log(f"Dọn phiên Colab cũ: {a.endpoint} ({a.accelerator.value})")
                c.unassign(a.endpoint)
        except Exception as exc:
            self._log(f"Bỏ qua dọn phiên cũ: {exc}")

    async def _provision_pipeline(self) -> None:
        self.state.ready = False
        self.state.error = None
        self.state.status = "checking"
        self.state.progress = 10
        self.state.message = "Đang kiểm tra Google Colab CLI..."
        self._log("[1/4] Kiểm tra Google Colab CLI...")

        if not self.state.cli_available:
            self.state.status = "awaiting_colab"
            self.state.progress = 15
            self.state.message = (
                "Chưa phát hiện `colab` CLI. Hãy mở Notebook Colab hoặc dán Tunnel URL."
            )
            return

        await self._cleanup_orphan_sessions()

        self.state.status = "searching_gpu"
        self.state.progress = 25
        allocated_gpu = None
        session_name = "karaoke_yue2"

        for gpu in COLAB_GPU_TIERS:
            self.state.message = f"Đang tìm & bật GPU trên Colab ({gpu})..."
            self._log(f"[2/4] Thử `colab new -s {session_name} --gpu {gpu}`...")
            code, out, err = await self._run_cli(
                ["new", "-s", session_name, "--gpu", gpu], timeout=120
            )
            if out.strip():
                self._log(out.strip())
            if code == 0 or "already exists" in (out + err).lower():
                allocated_gpu = gpu
                self.state.gpu_type = gpu
                break
            self._log(f"GPU {gpu} thất bại: {err.strip() or 'unknown error'}")

        if not allocated_gpu:
            self.state.status = "error"
            self.state.error = "Không thể cấp phát GPU trên Colab."
            self.state.message = self.state.error
            return

        self.state.status = "installing_comfyui"
        self.state.progress = 55
        self.state.message = f"Đã bật GPU {allocated_gpu}. Đang cài ComfyUI & tải model YuE2..."
        self._log(f"[3/4] Chạy bootstrap ComfyUI + YuE2 trên {allocated_gpu}...")

        bash_script = COMFYUI_BOOTSTRAP_SH.replace("__LORA_URL__", LORA_DOWNLOAD_URL).replace(
            "__LORA_SECRET__", LORA_DOWNLOAD_SECRET
        )
        wrapper = (
            "import subprocess, pathlib\n"
            f"pathlib.Path('/tmp/bootstrap.sh').write_text({bash_script!r})\n"
            "p = subprocess.Popen(['bash', '/tmp/bootstrap.sh'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)\n"
            "for line in p.stdout:\n"
            "    print(line, end='', flush=True)\n"
            "rc = p.wait()\n"
            "if rc != 0:\n"
            "    raise RuntimeError(f'bootstrap exited with {rc}')\n"
        )
        py_path = Path("/tmp/bootstrap_comfy.py")
        py_path.write_text(wrapper, encoding="utf-8")

        for exec_try in (1, 2):
            code, out, err = await self._run_cli(
                ["exec", "--timeout", "600", "-s", session_name, "-f", str(py_path)],
                timeout=1500,
                stream=True,
            )
            combined = out + "\n" + err
            if code == 0 or "COMFYUI_READY_URL=" in combined:
                break
            if "Connection was lost" in combined and exec_try == 1:
                self._log("Mất kết nối WebSocket Colab giữa chừng, đang thử nối lại lần 2...")
                await asyncio.sleep(3)
                continue
            break
        match = re.search(r"COMFYUI_READY_URL=(https://(?!api\.)[^\s]+)", combined)
        if not match:
            self.state.status = "error"
            self.state.error = "Không lấy được Tunnel URL từ Colab."
            self.state.message = self.state.error
            return

        tunnel_url = match.group(1).strip().rstrip("/")
        self.state.comfyui_url = tunnel_url
        self._log(f"[4/4] ComfyUI Tunnel URL: {tunnel_url}")

        if DEFAULT_LORA_PATH.exists():
            self.state.status = "uploading_lora"
            self.state.progress = 85
            self.state.message = f"Đang đẩy LoRA {DEFAULT_LORA_PATH.name} lên Colab..."
            await self._run_cli(
                [
                    "upload",
                    "-s",
                    session_name,
                    str(DEFAULT_LORA_PATH),
                    f"/content/ComfyUI/models/loras/{DEFAULT_LORA_PATH.name}",
                ],
                timeout=300,
            )

        self.state.progress = 95
        self.state.message = "Đang xác nhận ComfyUI sẵn sàng..."
        for _ in range(10):
            if await self.check_comfyui_health(tunnel_url):
                self.touch()
                self._log("ComfyUI đã sẵn sàng!")
                return
            await asyncio.sleep(3)

        self.state.status = "error"
        self.state.error = "Đã mở Tunnel nhưng ComfyUI chưa phản hồi."
        self.state.message = self.state.error


colab_manager = ColabManager()
