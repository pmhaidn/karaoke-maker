from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = BASE_DIR / "workspace" / "uploads"
OUTPUT_DIR = BASE_DIR / "workspace" / "outputs"
TEMP_DIR = BASE_DIR / "workspace" / "temp"
STATIC_DIR = BASE_DIR / "static"
COLAB_WORKER_DIR = BASE_DIR / "colab_worker"

for d in (UPLOAD_DIR, OUTPUT_DIR, TEMP_DIR, STATIC_DIR, COLAB_WORKER_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Local LoRA file specified by the user
DEFAULT_LORA_PATH = Path(
    os.environ.get(
        "KARAOKE_LORA_PATH",
        r"D:\comfyUI_model\loras\ar_lora_inst_v3abc_comfyui.safetensors",
    )
)
DEFAULT_LORA_NAME = DEFAULT_LORA_PATH.name

# YuE2 models from audio_yue2_music_cover.json
YUE2_CHECKPOINT = os.environ.get("YUE2_CHECKPOINT", "yue2_3b_int8_convrot.safetensors")
SHEETSAGE2_ENCODER = os.environ.get("SHEETSAGE2_ENCODER", "sheetsage2_bf16.safetensors")

# Minimum GPU tiers to try in order with google-colab-cli
COLAB_GPU_TIERS = ["T4", "L4", "A100"]

# Optional Pexels API key for searching thousands of free stock videos
PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY", "")

# Curated royalty-free stock videos (CC0 / Pexels / Mixkit direct MP4 links)
CURATED_STOCK_VIDEOS = [
    {
        "id": "rice_field_aerial",
        "title": "Cánh Đồng Lúa Xanh (Flycam)",
        "category": "Quê hương / Bolero",
        "duration": 18,
        "thumbnail": "https://images.pexels.com/videos/4114797/free-video-4114797.jpg?auto=compress&cs=tinysrgb&w=480",
        "url": "https://videos.pexels.com/video-files/4114797/4114797-hd_1920_1080_30fps.mp4",
    },
    {
        "id": "rain_window_night",
        "title": "Mưa Đêm Trên Cửa Kính",
        "category": "Tâm trạng / Ballad",
        "duration": 15,
        "thumbnail": "https://images.pexels.com/videos/2491284/free-video-2491284.jpg?auto=compress&cs=tinysrgb&w=480",
        "url": "https://videos.pexels.com/video-files/2491284/2491284-uhd_2560_1440_24fps.mp4",
    },
    {
        "id": "sunset_river",
        "title": "Hoàng Hôn Trên Sông",
        "category": "Trữ tình",
        "duration": 20,
        "thumbnail": "https://images.pexels.com/videos/856973/free-video-856973.jpg?auto=compress&cs=tinysrgb&w=480",
        "url": "https://videos.pexels.com/video-files/856973/856973-hd_1920_1080_25fps.mp4",
    },
    {
        "id": "city_night_lights",
        "title": "Đèn Đêm Thành Phố Bokeh",
        "category": "Nhạc trẻ / Remix",
        "duration": 16,
        "thumbnail": "https://images.pexels.com/videos/3121459/free-video-3121459.jpg?auto=compress&cs=tinysrgb&w=480",
        "url": "https://videos.pexels.com/video-files/3121459/3121459-uhd_2560_1440_24fps.mp4",
    },
    {
        "id": "ocean_waves",
        "title": "Sóng Biển Chiều Tà",
        "category": "Thư giãn / Acoustic",
        "duration": 14,
        "thumbnail": "https://images.pexels.com/videos/1093662/free-video-1093662.jpg?auto=compress&cs=tinysrgb&w=480",
        "url": "https://videos.pexels.com/video-files/1093662/1093662-hd_1920_1080_30fps.mp4",
    },
]
