#!/usr/bin/env bash
set -euo pipefail

COMFY_DIR="/content/ComfyUI"
echo "[1/5] Checking GPU..."
nvidia-smi || true

if [ ! -d "$COMFY_DIR" ]; then
  echo "[2/5] Cloning ComfyUI..."
  git clone https://github.com/comfyanonymous/ComfyUI.git "$COMFY_DIR"
  cd "$COMFY_DIR"
  pip install -q -r requirements.txt
else
  echo "[2/5] Updating ComfyUI..."
  cd "$COMFY_DIR"
  git pull || true
fi

echo "[3/5] Installing rgthree-comfy (Power Lora Loader)..."
mkdir -p "$COMFY_DIR/custom_nodes"
if [ ! -d "$COMFY_DIR/custom_nodes/rgthree-comfy" ]; then
  git clone https://github.com/rgthree/rgthree-comfy.git "$COMFY_DIR/custom_nodes/rgthree-comfy"
fi

echo "[4/5] Downloading YuE2 + SheetSage2 models..."
mkdir -p "$COMFY_DIR/models/checkpoints" "$COMFY_DIR/models/audio_encoders" "$COMFY_DIR/models/loras"

if [ ! -f "$COMFY_DIR/models/checkpoints/yue2_3b_int8_convrot.safetensors" ]; then
  wget -q --show-progress -O "$COMFY_DIR/models/checkpoints/yue2_3b_int8_convrot.safetensors" \
    "https://huggingface.co/Comfy-Org/YuE2/resolve/main/checkpoints/yue2_3b_int8_convrot.safetensors"
fi

if [ ! -f "$COMFY_DIR/models/audio_encoders/sheetsage2_bf16.safetensors" ]; then
  wget -q --show-progress -O "$COMFY_DIR/models/audio_encoders/sheetsage2_bf16.safetensors" \
    "https://huggingface.co/Comfy-Org/YuE2/resolve/main/audio_encoders/sheetsage2_bf16.safetensors"
fi

echo "[5/5] Starting ComfyUI + Cloudflare Quick Tunnel..."
if ! command -v cloudflared >/dev/null 2>&1; then
  wget -q -O /usr/local/bin/cloudflared \
    "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
  chmod +x /usr/local/bin/cloudflared
fi

pkill -f "main.py --listen" || true
pkill -f "cloudflared tunnel" || true

nohup python "$COMFY_DIR/main.py" --listen 0.0.0.0 --port 8188 --enable-cors-header > /tmp/comfyui.log 2>&1 &
sleep 8

nohup cloudflared tunnel --url http://127.0.0.1:8188 --no-autoupdate > /tmp/cloudflared.log 2>&1 &

for i in $(seq 1 30); do
  URL=$(grep -oE 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' /tmp/cloudflared.log | head -n 1 || true)
  if [ -n "$URL" ]; then
    echo "COMFYUI_READY_URL=$URL"
    exit 0
  fi
  sleep 2
done

echo "Failed to obtain trycloudflare URL" >&2
cat /tmp/cloudflared.log >&2
exit 1
