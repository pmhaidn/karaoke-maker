import asyncio
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import List, Optional

import httpx

from .config import COLAB_GPU_TIERS, COLAB_WORKER_DIR, DEFAULT_LORA_PATH


@dataclass
class ColabState:
    status: str = "idle"  # idle | checking | searching_gpu | installing_comfyui | uploading_lora | ready | awaiting_colab | error
    ready: bool = False
    progress: int = 0
    message: str = "Chưa khởi tạo Colab runtime"
    gpu_type: Optional[str] = None
    comfyui_url: Optional[str] = None
    cli_available: bool = False
    cli_runner: Optional[str] = None  # "native" | "wsl" | None
    lora_exists: bool = False
    lora_path: str = str(DEFAULT_LORA_PATH)
    logs: List[str] = field(default_factory=list)
    error: Optional[str] = None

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
            "logs": self.logs[-40:],
            "error": self.error,
        }


class ColabManager:
    def __init__(self) -> None:
        self.state = ColabState()
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None
        env_url = os.environ.get("COMFYUI_URL", "").strip()
        if env_url:
            self.state.comfyui_url = env_url.rstrip("/")
        self._refresh_local_checks()

    def _log(self, line: str) -> None:
        self.state.logs.append(line)
        if len(self.state.logs) > 200:
            self.state.logs = self.logs[-200:] if hasattr(self, "logs") else self.state.logs[-200:]

    def _refresh_local_checks(self) -> None:
        self.state.lora_exists = DEFAULT_LORA_PATH.exists()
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
            return False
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
        return self.state.to_dict()

    async def start_auto_provision(self) -> dict:
        async with self._lock:
            self._refresh_local_checks()
            # 1. If already connected, verify and return
            if self.state.comfyui_url and await self.check_comfyui_health():
                return self.state.to_dict()

            # 2. Check local ComfyUI default port 8188 first? Only if user configured it,
            #    otherwise proceed to Colab CLI provisioning.
            if self._task and not self._task.done():
                return self.state.to_dict()

            self._task = asyncio.create_task(self._provision_pipeline())
            return self.state.to_dict()

    def _build_cmd(self, args: List[str]) -> List[str]:
        if self.state.cli_runner == "wsl":
            return ["wsl", "colab", *args]
        return ["colab", *args]

    async def _run_cli(self, args: List[str], timeout: int = 120) -> tuple[int, str, str]:
        cmd = self._build_cmd(args)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            return 124, "", "Command timed out"
        return (
            proc.returncode or 0,
            out_b.decode("utf-8", errors="replace"),
            err_b.decode("utf-8", errors="replace"),
        )

    async def _provision_pipeline(self) -> None:
        self.state.ready = False
        self.state.error = None
        self.state.status = "checking"
        self.state.progress = 10
        self.state.message = "Đang kiểm tra Google Colab CLI..."
        self._log("[1/5] Kiểm tra Google Colab CLI...")

        if not self.state.cli_available:
            self.state.status = "awaiting_colab"
            self.state.progress = 15
            self.state.message = (
                "Chưa phát hiện `colab` CLI (google-colab-cli) trên máy Windows. "
                "Hãy mở Notebook Colab đính kèm (hoặc cài google-colab-cli trong WSL2) rồi dán Tunnel URL vào đây."
            )
            self._log("Không tìm thấy `colab` CLI (native hoặc WSL).")
            self._log("Hướng dẫn nhanh: Mở colab_worker/Karaoke_YuE2_Colab.ipynb trên Google Colab -> Run All -> Dán URL vào ô kết nối.")
            return

        # Step 2: Find minimum GPU tier supporting YuE2 (T4 -> L4 -> A100)
        self.state.status = "searching_gpu"
        self.state.progress = 25
        allocated_gpu = None
        session_name = "karaoke_yue2"

        for gpu in COLAB_GPU_TIERS:
            self.state.message = f"Đang tìm & cấp phát GPU tối thiểu trên Colab ({gpu})..."
            self._log(f"[2/5] Thử cấp phát Colab runtime với GPU {gpu}...")
            code, out, err = await self._run_cli(
                ["new", "-s", session_name, "--gpu", gpu], timeout=120
            )
            if out.strip():
                self._log(out.strip())
            if code == 0:
                allocated_gpu = gpu
                self.state.gpu_type = gpu
                break
            self._log(f"GPU {gpu} chưa khả dụng: {err.strip() or 'lỗi không xác định'}")

        if not allocated_gpu:
            self.state.status = "error"
            self.state.error = "Không thể cấp phát GPU trên Colab qua CLI (kiểm tra đăng nhập `colab auth` hoặc quota)."
            self.state.message = self.state.error
            return

        # Step 3: Install ComfyUI, rgthree-comfy, download YuE2 + SheetSage2, start tunnel
        self.state.status = "installing_comfyui"
        self.state.progress = 50
        self.state.message = f"Đã bật GPU {allocated_gpu}. Đang cài ComfyUI & tải model YuE2..."
        self._log(f"[3/5] Đang chạy script cài đặt ComfyUI + YuE2 trên {allocated_gpu}...")

        setup_script = COLAB_WORKER_DIR / "setup_comfyui_yue2.sh"
        script_arg = str(setup_script)
        if self.state.cli_runner == "wsl":
            # Convert Windows path D:\... to /mnt/d/...
            drive = setup_script.drive.rstrip(":").lower()
            rel = setup_script.as_posix().split(":", 1)[-1]
            script_arg = f"/mnt/{drive}{rel}"

        code, out, err = await self._run_cli(
            ["exec", "-s", session_name, "-f", script_arg], timeout=900
        )
        for line in (out + "\n" + err).splitlines():
            if line.strip():
                self._log(line.strip())

        match = re.search(r"COMFYUI_READY_URL=(https://[^\s]+)", out + "\n" + err)
        if not match:
            self.state.status = "error"
            self.state.error = "Cài đặt ComfyUI trên Colab thất bại hoặc không lấy được Tunnel URL."
            self.state.message = self.state.error
            return

        tunnel_url = match.group(1).strip().rstrip("/")
        self.state.comfyui_url = tunnel_url
        self._log(f"[4/5] ComfyUI Tunnel URL: {tunnel_url}")

        # Step 4: Upload LoRA if present locally
        if DEFAULT_LORA_PATH.exists():
            self.state.status = "uploading_lora"
            self.state.progress = 80
            self.state.message = f"Đang đẩy LoRA {DEFAULT_LORA_PATH.name} lên Colab..."
            self._log(f"[4/5] Upload LoRA: {DEFAULT_LORA_PATH}")
            lora_arg = str(DEFAULT_LORA_PATH)
            if self.state.cli_runner == "wsl":
                drive = DEFAULT_LORA_PATH.drive.rstrip(":").lower()
                rel = DEFAULT_LORA_PATH.as_posix().split(":", 1)[-1]
                lora_arg = f"/mnt/{drive}{rel}"
            await self._run_cli(
                [
                    "cp",
                    "-s",
                    session_name,
                    lora_arg,
                    f"/content/ComfyUI/models/loras/{DEFAULT_LORA_PATH.name}",
                ],
                timeout=300,
            )

        # Step 5: Health check
        self.state.progress = 95
        self.state.message = "Đang xác nhận ComfyUI sẵn sàng..."
        for _ in range(10):
            if await self.check_comfyui_health(tunnel_url):
                self._log("[5/5] ComfyUI đã sẵn sàng nhận lệnh tạo beat!")
                return
            await asyncio.sleep(3)

        self.state.status = "error"
        self.state.error = "Đã bật Colab nhưng chưa kết nối được tới ComfyUI API."
        self.state.message = self.state.error


colab_manager = ColabManager()
