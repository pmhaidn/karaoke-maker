import asyncio
import json
import uuid
from pathlib import Path
from typing import Dict, List, Optional

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .colab_manager import colab_manager
from .comfyui_client import generate_beat_on_comfyui
from .config import (
    CURATED_STOCK_VIDEOS,
    DEFAULT_LORA_NAME,
    OUTPUT_DIR,
    PEXELS_API_KEY,
    STATIC_DIR,
    TEMP_DIR,
    UPLOAD_DIR,
)
from .karaoke_engine import (
    build_karaoke_ass,
    download_stock_video,
    generate_intro_banner_png,
    parse_lrc_or_plain_lyrics,
    probe_audio_duration,
    render_karaoke_video,
)

app = FastAPI(title="YuE2 Karaoke Studio", version="1.0.0")
JOBS: Dict[str, dict] = {}


@app.on_event("startup")
async def _on_startup():
    colab_manager.start_idle_watchdog()


class ConnectUrlRequest(BaseModel):
    url: str


class BannerPreviewRequest(BaseModel):
    title: str = "Mưa Đêm Tỉnh Nhỏ"
    singers: str = "Hà Phương &\nAnh Việt Thanh"
    beat_credit: str = "Trọng Hiếu - Hiếu Organ"
    label_left: str = "KARAOKE"
    beat_prefix: str = "Beat :"


class UploadFromUrlRequest(BaseModel):
    url: str
    original_name: str = "file.bin"
    kind: str = "general"


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/colab/status")
async def colab_status():
    if colab_manager.state.comfyui_url:
        await colab_manager.check_comfyui_health()
    return colab_manager.state.to_dict()


@app.post("/api/colab/provision")
async def colab_provision():
    return await colab_manager.start_auto_provision()


@app.post("/api/colab/connect")
async def colab_connect(req: ConnectUrlRequest):
    return await colab_manager.set_manual_url(req.url)


@app.get("/api/stock-videos")
async def get_stock_videos(q: str = ""):
    if q.strip() and PEXELS_API_KEY:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get(
                    "https://api.pexels.com/videos/search",
                    params={"query": q.strip(), "per_page": 8, "orientation": "landscape"},
                    headers={"Authorization": PEXELS_API_KEY},
                )
                if r.status_code == 200:
                    videos = []
                    for v in r.json().get("videos", []):
                        files = sorted(
                            v.get("video_files", []),
                            key=lambda x: x.get("width", 0),
                            reverse=True,
                        )
                        hd = next((f for f in files if f.get("width", 0) <= 1920), files[0] if files else None)
                        if hd:
                            videos.append(
                                {
                                    "id": f"pexels_{v['id']}",
                                    "title": f"Pexels #{v['id']} ({q})",
                                    "category": "Pexels Search",
                                    "duration": v.get("duration", 15),
                                    "thumbnail": v.get("image", ""),
                                    "url": hd["link"],
                                }
                            )
                    if videos:
                        return {"videos": videos, "source": "pexels"}
        except Exception:
            pass

    if q.strip():
        ql = q.strip().lower()
        filtered = [
            v for v in CURATED_STOCK_VIDEOS
            if ql in v["title"].lower() or ql in v["category"].lower()
        ]
        return {"videos": filtered or CURATED_STOCK_VIDEOS, "source": "curated"}

    return {"videos": CURATED_STOCK_VIDEOS, "source": "curated"}


@app.post("/api/upload/file")
async def upload_file(
    file: UploadFile = File(...),
    kind: str = Form("general"),
):
    colab_manager.touch()
    ext = Path(file.filename or "file.bin").suffix or ".bin"
    safe_name = f"{kind}_{uuid.uuid4().hex[:10]}{ext}"
    dest = UPLOAD_DIR / safe_name
    content = await file.read()
    dest.write_bytes(content)

    duration = None
    if kind in ("ref_audio", "beat_audio"):
        duration = await probe_audio_duration(dest)

    return {
        "filename": safe_name,
        "original_name": file.filename,
        "url": f"/files/uploads/{safe_name}",
        "duration": duration,
    }


@app.post("/api/upload/from-url")
async def upload_from_url(req: UploadFromUrlRequest):
    ext = Path(req.original_name or "file.bin").suffix or ".bin"
    safe_name = f"{req.kind}_{uuid.uuid4().hex[:10]}{ext}"
    dest = UPLOAD_DIR / safe_name
    async with httpx.AsyncClient(follow_redirects=True, timeout=180.0) as client:
        async with client.stream("GET", req.url) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                async for chunk in r.aiter_bytes(chunk_size=65536):
                    f.write(chunk)

    duration = None
    if req.kind in ("ref_audio", "beat_audio"):
        duration = await probe_audio_duration(dest)

    return {
        "filename": safe_name,
        "original_name": req.original_name,
        "url": f"/files/uploads/{safe_name}",
        "duration": duration,
    }


@app.get("/api/jobs/{job_id}")
async def get_job_status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình.")
    if job.get("status") == "running":
        colab_manager.touch()
    return job


@app.post("/api/beat/generate")
async def generate_beat(
    ref_audio_filename: str = Form(...),
    style: str = Form(...),
    lyrics: str = Form(...),
    max_duration: int = Form(240),
    seed: int = Form(0),
    use_lora: bool = Form(True),
    lora_strength: float = Form(1.0),
):
    if not colab_manager.state.ready or not colab_manager.state.comfyui_url:
        raise HTTPException(
            status_code=400,
            detail="Colab / ComfyUI chưa sẵn sàng. Vui lòng chờ hoặc kết nối ComfyUI URL trước.",
        )

    colab_manager.touch()
    ref_path = UPLOAD_DIR / ref_audio_filename
    if not ref_path.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy file nhạc mẫu đã upload.")

    job_id = uuid.uuid4().hex[:10]
    JOBS[job_id] = {
        "job_id": job_id,
        "status": "running",
        "message": "Đang bắt đầu tạo Beat...",
        "logs": [],
        "result": None,
        "error": None,
    }
    comfy_url = colab_manager.state.comfyui_url

    def _on_progress(msg: str) -> None:
        JOBS[job_id]["message"] = msg
        JOBS[job_id]["logs"].append(msg)
        if len(JOBS[job_id]["logs"]) > 60:
            JOBS[job_id]["logs"] = JOBS[job_id]["logs"][-60:]

    async def _run():
        try:
            out_path = await generate_beat_on_comfyui(
                comfyui_url=comfy_url,
                ref_audio_path=ref_path,
                style=style,
                lyrics=lyrics,
                max_duration=max_duration,
                seed=seed,
                use_lora=use_lora,
                lora_strength=lora_strength,
                on_progress=_on_progress,
            )
            duration = await probe_audio_duration(out_path)
            JOBS[job_id] = {
                "job_id": job_id,
                "status": "done",
                "message": "Hoàn tất tạo Beat!",
                "logs": JOBS[job_id]["logs"],
                "result": {
                    "filename": out_path.name,
                    "url": f"/files/outputs/{out_path.name}",
                    "duration": duration,
                    "lora_used": DEFAULT_LORA_NAME if use_lora else None,
                },
                "error": None,
            }
        except Exception as exc:
            JOBS[job_id] = {
                "job_id": job_id,
                "status": "error",
                "message": f"Lỗi: {exc}",
                "logs": JOBS[job_id]["logs"],
                "result": None,
                "error": f"Lỗi tạo beat YuE2: {exc}",
            }

    asyncio.create_task(_run())
    return JOBS[job_id]


@app.post("/api/karaoke/preview-banner")
async def preview_banner(req: BannerPreviewRequest):
    out_png = TEMP_DIR / "preview_banner.png"
    generate_intro_banner_png(
        output_path=out_png,
        title=req.title,
        singers=req.singers,
        beat_credit=req.beat_credit,
        label_left=req.label_left,
        beat_prefix=req.beat_prefix,
    )
    return {"url": f"/files/temp/{out_png.name}?t={uuid.uuid4().hex[:6]}"}


@app.post("/api/karaoke/render")
async def render_karaoke(
    beat_filename: str = Form(...),
    beat_source: str = Form("outputs"),  # outputs | uploads
    bg_type: str = Form("stock"),        # stock | upload
    bg_value: str = Form(...),           # stock video URL or uploaded filename
    title: str = Form("Mưa Đêm Tỉnh Nhỏ"),
    singers: str = Form("Hà Phương &\nAnh Việt Thanh"),
    beat_credit: str = Form("Trọng Hiếu - Hiếu Organ"),
    intro_duration: float = Form(9.0),
    lyrics_raw: str = Form(""),
    timed_lines_json: str = Form("[]"),
    highlight_color: str = Form("gold"),
    watermark_filename: str = Form(""),
    watermark_position: str = Form("top_right"),
    watermark_opacity: float = Form(0.75),
    watermark_width: int = Form(180),
):
    audio_dir = OUTPUT_DIR if beat_source == "outputs" else UPLOAD_DIR
    colab_manager.touch()
    audio_path = audio_dir / beat_filename
    if not audio_path.exists():
        raise HTTPException(status_code=404, detail=f"Không tìm thấy file beat: {beat_filename}")

    if bg_type == "upload":
        bg_path = UPLOAD_DIR / bg_value
        if not bg_path.exists():
            raise HTTPException(status_code=404, detail=f"Không tìm thấy video nền: {bg_value}")
    else:
        stock_id = uuid.uuid5(uuid.NAMESPACE_URL, bg_value).hex[:12]
        bg_path = TEMP_DIR / f"stock_{stock_id}.mp4"
        try:
            await download_stock_video(bg_value, bg_path)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Không tải được video stock: {exc}")

    job_id = uuid.uuid4().hex[:8]
    banner_png = TEMP_DIR / f"banner_{job_id}.png"
    generate_intro_banner_png(
        output_path=banner_png,
        title=title,
        singers=singers,
        beat_credit=beat_credit,
    )

    duration = await probe_audio_duration(audio_path)

    timed_lines: List[dict] = []
    try:
        parsed = json.loads(timed_lines_json)
        if isinstance(parsed, list) and len(parsed) > 0:
            timed_lines = parsed
    except Exception:
        pass

    if not timed_lines and lyrics_raw.strip():
        timed_lines = parse_lrc_or_plain_lyrics(
            lyrics_raw, total_duration=duration, intro_offset=max(2.0, intro_duration - 1.0)
        )

    ass_path: Optional[Path] = None
    if timed_lines:
        ass_path = TEMP_DIR / f"karaoke_{job_id}.ass"
        build_karaoke_ass(timed_lines, ass_path, highlight_color=highlight_color)

    wm_path = (UPLOAD_DIR / watermark_filename) if watermark_filename.strip() else None
    if wm_path and not wm_path.exists():
        wm_path = None

    output_mp4 = OUTPUT_DIR / f"karaoke_{job_id}.mp4"
    JOBS[job_id] = {"job_id": job_id, "status": "running", "result": None, "error": None}

    async def _run_render():
        try:
            await render_karaoke_video(
                bg_video_path=bg_path,
                audio_path=audio_path,
                output_mp4_path=output_mp4,
                intro_banner_png=banner_png,
                intro_duration=intro_duration,
                ass_subtitle_path=ass_path,
                watermark_path=wm_path,
                watermark_position=watermark_position,
                watermark_opacity=watermark_opacity,
                watermark_width=watermark_width,
            )
            JOBS[job_id] = {
                "job_id": job_id,
                "status": "done",
                "result": {
                    "video_filename": output_mp4.name,
                    "video_url": f"/files/outputs/{output_mp4.name}",
                    "duration": duration,
                },
                "error": None,
            }
        except Exception as exc:
            JOBS[job_id] = {
                "job_id": job_id,
                "status": "error",
                "result": None,
                "error": str(exc),
            }

    asyncio.create_task(_run_render())
    return JOBS[job_id]


app.mount("/files/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")
app.mount("/files/outputs", StaticFiles(directory=str(OUTPUT_DIR)), name="outputs")
app.mount("/files/temp", StaticFiles(directory=str(TEMP_DIR)), name="temp")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
