import asyncio
import json
import random
import uuid
from pathlib import Path
from typing import Callable, Optional

import httpx
import websockets

from .config import DEFAULT_LORA_NAME, OUTPUT_DIR, SHEETSAGE2_ENCODER, YUE2_CHECKPOINT


def build_yue2_api_prompt(
    ref_audio_filename: str,
    style: str,
    lyrics: str,
    max_duration: int = 240,
    seed: int = 0,
    use_lora: bool = True,
    lora_name: str = DEFAULT_LORA_NAME,
    lora_strength: float = 1.0,
) -> dict:
    """
    Build ComfyUI API-format prompt equivalent to audio_yue2_music_cover.json
    (flattened from subgraph 59dddde1-2d83-4b6e-9c71-1e5cb2d823d6).
    """
    actual_seed = seed if seed > 0 else random.randint(1, 2**31 - 1)

    prompt = {
        "45": {
            "class_type": "LoadAudio",
            "inputs": {
                "audio": ref_audio_filename,
            },
        },
        "15": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {
                "ckpt_name": YUE2_CHECKPOINT,
            },
        },
        "43": {
            "class_type": "AudioEncoderLoader",
            "inputs": {
                "audio_encoder_name": SHEETSAGE2_ENCODER,
            },
        },
        "41": {
            "class_type": "SheetSage2AudioToABC",
            "inputs": {
                "audio_encoder": ["43", 0],
                "audio": ["45", 0],
                "mode": "melody",
            },
        },
        "25": {
            "class_type": "YuE2GenerateMusic",
            "inputs": {
                "clip": ["15", 1],
                "style": style,
                "lyrics": lyrics,
                "abc": ["41", 0],
                "seed": actual_seed,
                "mode": "melody",
                "max_duration": max_duration,
                "repetition_penalty": 1.0,
                "top_p": 0.95,
                "top_k": 100,
                "temperature": 1.2,
                "cfg_scale": 1.0,
            },
        },
        "18": {
            "class_type": "ConditioningZeroOut",
            "inputs": {
                "conditioning": ["25", 0],
            },
        },
        "5": {
            "class_type": "EmptyYuE2LatentAudio",
            "inputs": {
                "seconds": ["25", 1],
                "batch_size": 1,
            },
        },
        "8": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["47", 0] if use_lora else ["15", 0],
                "positive": ["25", 0],
                "negative": ["18", 0],
                "latent_image": ["5", 0],
                "seed": actual_seed,
                "steps": 32,
                "cfg": 1.0,
                "sampler_name": "dpm_2",
                "scheduler": "sgm_uniform",
                "denoise": 1.0,
            },
        },
        "9": {
            "class_type": "VAEDecodeAudio",
            "inputs": {
                "samples": ["8", 0],
                "vae": ["15", 2],
            },
        },
        "10": {
            "class_type": "SaveAudioAdvanced",
            "inputs": {
                "audio": ["9", 0],
                "filename_prefix": "audio/YuE2_karaoke_beat",
                "format": "flac",
            },
        },
    }

    if use_lora:
        prompt["47"] = {
            "class_type": "Power Lora Loader (rgthree)",
            "inputs": {
                "model": ["15", 0],
                "lora_1": {
                    "on": True,
                    "lora": lora_name,
                    "strength": lora_strength,
                    "strengthTwo": None,
                },
            },
        }

    return prompt


async def upload_audio_to_comfyui(comfyui_url: str, local_audio_path: Path) -> str:
    url = f"{comfyui_url.rstrip('/')}/upload/image"
    async with httpx.AsyncClient(timeout=120.0) as client:
        with open(local_audio_path, "rb") as f:
            files = {"image": (local_audio_path.name, f, "application/octet-stream")}
            data = {"overwrite": "true"}
            r = await client.post(url, files=files, data=data)
            r.raise_for_status()
            res = r.json()
            return res.get("name", local_audio_path.name)


async def _watch_comfy_ws(
    base_url: str,
    client_id: str,
    prompt_map: dict,
    on_progress: Callable[[str], None],
    stop_event: asyncio.Event,
) -> None:
    ws_url = base_url.replace("https://", "wss://").replace("http://", "ws://") + f"/ws?clientId={client_id}"
    last_step_log = -1
    try:
        async with websockets.connect(ws_url, open_timeout=10, ping_interval=20) as ws:
            while not stop_event.is_set():
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=2.0)
                except asyncio.TimeoutError:
                    continue
                if isinstance(raw, bytes):
                    continue
                msg = json.loads(raw)
                mtype = msg.get("type")
                data = msg.get("data", {})
                if mtype == "executing":
                    node_id = data.get("node")
                    if node_id is None:
                        on_progress("ComfyUI: Hoàn tất xử lý workflow!")
                    else:
                        cls = prompt_map.get(str(node_id), {}).get("class_type", f"Node {node_id}")
                        on_progress(f"ComfyUI đang chạy: {cls}")
                elif mtype == "progress":
                    val = int(data.get("value", 0))
                    mx = int(data.get("max", 1)) or 1
                    pct = int(val * 100 / mx)
                    if val == mx or val - last_step_log >= 4 or last_step_log == -1:
                        last_step_log = val
                        on_progress(f"Đang render âm thanh: bước {val}/{mx} ({pct}%)")
    except Exception:
        pass


async def generate_beat_on_comfyui(
    comfyui_url: str,
    ref_audio_path: Path,
    style: str,
    lyrics: str,
    max_duration: int = 240,
    seed: int = 0,
    use_lora: bool = True,
    lora_strength: float = 1.0,
    on_progress: Optional[Callable[[str], None]] = None,
) -> Path:
    def log(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    base = comfyui_url.rstrip("/")
    log(f"1/4 Đang tải nhạc mẫu ({ref_audio_path.name}) lên ComfyUI...")
    uploaded_name = await upload_audio_to_comfyui(base, ref_audio_path)

    prompt = build_yue2_api_prompt(
        ref_audio_filename=uploaded_name,
        style=style,
        lyrics=lyrics,
        max_duration=max_duration,
        seed=seed,
        use_lora=use_lora,
        lora_strength=lora_strength,
    )

    client_id = str(uuid.uuid4())
    stop_ws = asyncio.Event()
    ws_task = asyncio.create_task(_watch_comfy_ws(base, client_id, prompt, log, stop_ws))

    try:
        log("2/4 Đang gửi workflow YuE2 + LoRA vào ComfyUI...")
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(
                f"{base}/prompt",
                json={"prompt": prompt, "client_id": client_id},
            )
            r.raise_for_status()
            prompt_id = r.json()["prompt_id"]
            log(f"3/4 Đã nhận job ({prompt_id[:8]}), đang chờ GPU xử lý...")

            # Poll /history/{prompt_id} and /queue until output audio is ready
            consecutive_net_err = 0
            for step in range(500):  # up to ~25 minutes
                await asyncio.sleep(3)
                try:
                    hr = await client.get(f"{base}/history/{prompt_id}")
                    consecutive_net_err = 0
                except Exception as net_exc:
                    consecutive_net_err += 1
                    log(f"Cảnh báo mạng ({consecutive_net_err}/10): {net_exc}")
                    if consecutive_net_err >= 10:
                        raise RuntimeError(f"Mất kết nối tới ComfyUI trên Colab: {net_exc}")
                    continue

                if hr.status_code != 200:
                    continue
                hist = hr.json()
                if prompt_id not in hist:
                    if step > 5 and step % 5 == 0:
                        try:
                            qr = await client.get(f"{base}/queue")
                            if qr.status_code == 200:
                                q = qr.json()
                                active_ids = [item[1] for item in q.get("queue_running", []) + q.get("queue_pending", [])]
                                if prompt_id not in active_ids:
                                    hr2 = await client.get(f"{base}/history/{prompt_id}")
                                    if prompt_id not in hr2.json():
                                        raise RuntimeError("Job không còn trong hàng đợi ComfyUI (có thể ComfyUI bị crash hoặc hết VRAM).")
                        except RuntimeError:
                            raise
                        except Exception:
                            pass
                    continue

                entry = hist[prompt_id]
                status_info = entry.get("status", {})
                if status_info.get("status_str") == "error":
                    raise RuntimeError(f"ComfyUI execution error: {json.dumps(status_info)}")

                outputs = entry.get("outputs", {})
                audio_meta = None
                if "10" in outputs and "audio" in outputs["10"]:
                    audio_meta = outputs["10"]["audio"][0]
                else:
                    for node_out in outputs.values():
                        if isinstance(node_out, dict) and node_out.get("audio"):
                            audio_meta = node_out["audio"][0]
                            break
                if audio_meta:
                    log("4/4 Đang tải file nhạc Beat từ Colab về server...")
                    filename = audio_meta["filename"]
                    subfolder = audio_meta.get("subfolder", "")
                    ftype = audio_meta.get("type", "output")
                    dl = await client.get(
                        f"{base}/view",
                        params={"filename": filename, "subfolder": subfolder, "type": ftype},
                        timeout=120.0,
                    )
                    dl.raise_for_status()
                    out_path = OUTPUT_DIR / f"beat_{prompt_id[:8]}_{filename}"
                    out_path.write_bytes(dl.content)
                    log("Hoàn tất tạo nhạc Beat!")
                    return out_path

        raise TimeoutError("Hết thời gian chờ ComfyUI render beat (25 phút).")
    finally:
        stop_ws.set()
        ws_task.cancel()
