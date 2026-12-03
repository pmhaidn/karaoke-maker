import asyncio
import json
import re
from pathlib import Path
from typing import List, Optional, Tuple

import httpx
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .config import OUTPUT_DIR, TEMP_DIR


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    candidates = (
        [
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\tahomabd.ttf",
            r"C:\Windows\Fonts\calibrib.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\tahoma.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _draw_slanted_box(
    draw: ImageDraw.ImageDraw,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    slant: int = 38,
    fill=(28, 28, 30, 238),
    accent=(225, 16, 24, 255),
    border_w: int = 6,
) -> None:
    """Draw a slanted parallelogram with a red bottom + right accent edge."""
    # Top-left, Top-right, Bottom-right, Bottom-left
    poly = [
        (x1 + slant, y1),
        (x2 + slant, y1),
        (x2, y2),
        (x1, y2),
    ]
    draw.polygon(poly, fill=fill)

    # Red bottom edge + right slanted edge
    draw.line([(x1, y2), (x2, y2)], fill=accent, width=border_w)
    draw.line([(x2, y2), (x2 + slant, y1)], fill=accent, width=border_w)


def _draw_red_stripes(
    draw: ImageDraw.ImageDraw,
    start_x: int,
    y1: int,
    y2: int,
    count: int = 4,
    slant: int = 38,
    stripe_w: int = 16,
    gap: int = 28,
    accent=(225, 16, 24, 255),
) -> None:
    for i in range(count):
        bx = start_x + i * (stripe_w + gap)
        poly = [
            (bx + slant, y1),
            (bx + slant + stripe_w, y1),
            (bx + stripe_w, y2),
            (bx, y2),
        ]
        draw.polygon(poly, fill=accent)


def generate_intro_banner_png(
    output_path: Path,
    title: str,
    singers: str,
    beat_credit: str,
    label_left: str = "KARAOKE",
    beat_prefix: str = "Beat :",
) -> Path:
    """
    Generate a 1920x1080 transparent PNG lower-third banner matching the
    classic Vietnamese karaoke slanted black/red style.
    """
    width, height = 1920, 1080
    shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow_layer)

    # Draw shadow silhouettes first
    _draw_slanted_box(sdraw, 54, 792, 394, 882, slant=38, fill=(0, 0, 0, 150), accent=(0, 0, 0, 150))
    _draw_slanted_box(sdraw, 422, 792, 1528, 882, slant=38, fill=(0, 0, 0, 150), accent=(0, 0, 0, 150))
    _draw_red_stripes(sdraw, 1554, 792, 882, count=4, slant=38, accent=(0, 0, 0, 130))
    _draw_slanted_box(sdraw, 344, 904, 734, 984, slant=34, fill=(0, 0, 0, 150), accent=(0, 0, 0, 150))
    _draw_red_stripes(sdraw, 754, 904, 984, count=2, slant=34, accent=(0, 0, 0, 130))
    _draw_slanted_box(sdraw, 834, 904, 1834, 984, slant=34, fill=(0, 0, 0, 150), accent=(0, 0, 0, 150))
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=8))

    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    canvas.alpha_composite(shadow_layer)
    draw = ImageDraw.Draw(canvas)

    # Row 1: KARAOKE badge + Song Title + 4 red stripes
    _draw_slanted_box(draw, 48, 784, 388, 874, slant=38)
    _draw_slanted_box(draw, 416, 784, 1520, 874, slant=38)
    _draw_red_stripes(draw, 1546, 784, 874, count=4, slant=38)

    # Row 2: Singers + 2 red stripes + Beat credit
    _draw_slanted_box(draw, 338, 896, 728, 976, slant=34)
    _draw_red_stripes(draw, 748, 896, 976, count=2, slant=34)
    _draw_slanted_box(draw, 828, 896, 1828, 976, slant=34)

    # Text rendering
    font_label = _load_font(46, bold=True)
    font_title = _load_font(50, bold=True)
    font_beat = _load_font(42, bold=True)

    # Left badge text
    draw.text((236, 829), label_left.strip() or "KARAOKE", font=font_label, fill=(255, 255, 255, 255), anchor="mm")

    # Song title (auto-shrink if very long)
    title_text = title.strip() or "Tên Bài Hát"
    t_size = 50
    while t_size > 28:
        font_title = _load_font(t_size, bold=True)
        bbox = draw.textbbox((0, 0), title_text, font=font_title)
        if (bbox[2] - bbox[0]) <= 1020:
            break
        t_size -= 2
    draw.text((986, 829), title_text, font=font_title, fill=(255, 255, 255, 255), anchor="mm")

    # Singers (1 or 2 lines)
    singer_lines = [ln.strip() for ln in singers.strip().splitlines() if ln.strip()]
    if not singer_lines:
        singer_lines = ["Ca Sĩ"]
    if len(singer_lines) == 1:
        f_s = _load_font(30, bold=True)
        draw.text((550, 936), singer_lines[0], font=f_s, fill=(255, 255, 255, 255), anchor="mm")
    else:
        f_s = _load_font(24, bold=True)
        draw.text((490, 920), singer_lines[0], font=f_s, fill=(255, 255, 255, 255), anchor="mm")
        draw.text((585, 952), singer_lines[1], font=f_s, fill=(255, 255, 255, 255), anchor="mm")

    # Beat credit
    beat_full = f"{beat_prefix.strip()} {beat_credit.strip()}".strip() if beat_credit.strip() else f"{beat_prefix.strip()} YuE2 AI"
    b_size = 42
    while b_size > 24:
        font_beat = _load_font(b_size, bold=True)
        bbox = draw.textbbox((0, 0), beat_full, font=font_beat)
        if (bbox[2] - bbox[0]) <= 920:
            break
        b_size -= 2
    draw.text((1345, 936), beat_full, font=font_beat, fill=(255, 255, 255, 255), anchor="mm")

    canvas.save(output_path, "PNG")
    return output_path


def _format_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def parse_lrc_or_plain_lyrics(
    raw_lyrics: str,
    total_duration: float,
    intro_offset: float = 8.0,
) -> List[dict]:
    """
    Parse either timed LRC (`[mm:ss.xx] text`) or plain lyrics (ignoring `[Verse]`, `[Chorus]` tags).
    Returns list of {"start": float, "end": float, "text": str}.
    """
    lrc_pattern = re.compile(r"^\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]\s*(.+)$")
    timed: List[dict] = []
    plain_lines: List[str] = []

    for line in raw_lyrics.splitlines():
        s = line.strip()
        if not s:
            continue
        m = lrc_pattern.match(s)
        if m:
            mins = int(m.group(1))
            secs = int(m.group(2))
            frac = m.group(3) or "0"
            ms = int(frac.ljust(3, "0")[:3])
            t = mins * 60 + secs + ms / 1000.0
            timed.append({"start": t, "end": t + 4.0, "text": m.group(4).strip()})
        else:
            # Skip section markers like [Verse], [Chorus], [Bridge], [Outro]
            if re.match(r"^\[.*\]$", s):
                continue
            plain_lines.append(s)

    if timed:
        timed.sort(key=lambda x: x["start"])
        for i in range(len(timed) - 1):
            timed[i]["end"] = max(timed[i]["start"] + 0.8, min(timed[i]["start"] + 8.0, timed[i + 1]["start"] - 0.1))
        if timed:
            timed[-1]["end"] = max(timed[-1]["start"] + 1.5, min(total_duration - 0.5, timed[-1]["start"] + 6.0))
        return timed

    if not plain_lines:
        return []

    start_at = min(intro_offset, max(1.0, total_duration * 0.12))
    usable = max(4.0, total_duration - start_at - 2.0)
    per_line = usable / len(plain_lines)
    result = []
    for i, text in enumerate(plain_lines):
        st = start_at + i * per_line
        en = st + max(1.2, per_line - 0.15)
        result.append({"start": round(st, 2), "end": round(en, 2), "text": text})
    return result


def build_karaoke_ass(
    lines: List[dict],
    output_ass_path: Path,
    highlight_color: str = "gold",
) -> Path:
    """
    Generate an ASS subtitle file with smooth word-by-word \\kf karaoke sweep
    and alternating 2-line bottom display.
    """
    # ASS colors are &HAABBGGRR
    secondary_map = {
        "gold": "&H0000D7FF",   # Vibrant Gold/Yellow
        "cyan": "&H00FFE600",   # Electric Cyan
        "pink": "&H009314FF",   # Karaoke Pink
        "green": "&H0050FF50",  # Bright Green
    }
    # In ASS karaoke: PrimaryColour = highlighted/swept color, SecondaryColour = unswept base color
    hi = secondary_map.get(highlight_color, "&H0000D7FF")

    header = f"""[Script Info]
Title: YuE2 Karaoke Studio
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: KaraTop,Arial,64,{hi},&H00FFFFFF,&H00121212,&H90000000,-1,0,0,0,100,100,1,0,1,4.5,2.5,2,80,80,155,1
Style: KaraBot,Arial,64,{hi},&H00FFFFFF,&H00121212,&H90000000,-1,0,0,0,100,100,1,0,1,4.5,2.5,2,80,80,75,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    events: List[str] = []
    for idx, item in enumerate(lines):
        st = float(item["start"])
        en = float(item["end"])
        text = str(item["text"]).strip()
        if not text or en <= st:
            continue

        words = text.split()
        total_cs = max(10, int(round((en - st) * 100)))
        total_chars = sum(len(w) for w in words) or 1

        k_parts = []
        used_cs = 0
        for wi, w in enumerate(words):
            if wi == len(words) - 1:
                w_cs = max(5, total_cs - used_cs)
            else:
                w_cs = max(5, int(round(total_cs * (len(w) / total_chars))))
                used_cs += w_cs
            k_parts.append(f"{{\\kf{w_cs}}}{w}")

        kara_line = " ".join(k_parts)
        style_name = "KaraTop" if idx % 2 == 0 else "KaraBot"
        # Show line slightly ahead (0.6s) so singer can read before singing
        pre_st = max(0.0, st - 0.6)
        lead_cs = int(round((st - pre_st) * 100))
        prefix = f"{{\\k{lead_cs}}}" if lead_cs > 0 else ""
        events.append(
            f"Dialogue: 0,{_format_ass_time(pre_st)},{_format_ass_time(en)},{style_name},,0,0,0,,{prefix}{kara_line}"
        )

    output_ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8-sig")
    return output_ass_path


async def probe_audio_duration(audio_path: Path) -> float:
    proc = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        str(audio_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate()
    try:
        info = json.loads(out.decode("utf-8"))
        return float(info["format"]["duration"])
    except Exception:
        return 180.0


async def download_stock_video(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 100_000:
        return dest
    async with httpx.AsyncClient(follow_redirects=True, timeout=180.0) as client:
        async with client.stream("GET", url) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                async for chunk in r.aiter_bytes(chunk_size=65536):
                    f.write(chunk)
    return dest


def _escape_ffmpeg_filter_path(path: Path) -> str:
    # Escape backslashes and colons for FFmpeg filtergraph on Windows
    s = path.resolve().as_posix()
    return s.replace(":", r"\:")


async def render_karaoke_video(
    bg_video_path: Path,
    audio_path: Path,
    output_mp4_path: Path,
    intro_banner_png: Optional[Path] = None,
    intro_duration: float = 9.0,
    ass_subtitle_path: Optional[Path] = None,
    watermark_path: Optional[Path] = None,
    watermark_position: str = "top_right",
    watermark_opacity: float = 0.75,
    watermark_width: int = 180,
) -> Path:
    duration = await probe_audio_duration(audio_path)

    inputs = [
        "-stream_loop", "-1", "-i", str(bg_video_path),
        "-i", str(audio_path),
    ]

    next_idx = 2
    banner_idx = None
    wm_idx = None

    if intro_banner_png and intro_banner_png.exists():
        inputs += ["-loop", "1", "-t", str(intro_duration + 0.5), "-i", str(intro_banner_png)]
        banner_idx = next_idx
        next_idx += 1

    if watermark_path and watermark_path.exists():
        inputs += ["-i", str(watermark_path)]
        wm_idx = next_idx
        next_idx += 1

    filters: List[str] = [
        "[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1,fps=30[v0]"
    ]
    current_v = "v0"

    if banner_idx is not None:
        fade_out_st = max(1.0, intro_duration - 0.6)
        filters.append(
            f"[{banner_idx}:v]format=rgba,fade=t=in:st=0.2:d=0.5:alpha=1,fade=t=out:st={fade_out_st:.2f}:d=0.6:alpha=1[banner]"
        )
        filters.append(
            f"[{current_v}][banner]overlay=0:0:enable='between(t,0.2,{intro_duration:.2f})'[v_banner]"
        )
        current_v = "v_banner"

    if wm_idx is not None:
        pos_map = {
            "top_left": "36:36",
            "top_right": "W-w-36:36",
            "bottom_left": "36:H-h-36",
            "bottom_right": "W-w-36:H-h-36",
        }
        xy = pos_map.get(watermark_position, "W-w-36:36")
        op = max(0.1, min(1.0, watermark_opacity))
        filters.append(
            f"[{wm_idx}:v]scale={watermark_width}:-1,format=rgba,colorchannelmixer=aa={op:.2f}[wm]"
        )
        filters.append(f"[{current_v}][wm]overlay={xy}[v_wm]")
        current_v = "v_wm"

    if ass_subtitle_path and ass_subtitle_path.exists():
        escaped_ass = _escape_ffmpeg_filter_path(ass_subtitle_path)
        filters.append(f"[{current_v}]ass='{escaped_ass}'[v_sub]")
        current_v = "v_sub"

    filter_complex = ";".join(filters)

    cmd = [
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        filter_complex,
        "-map",
        f"[{current_v}]",
        "-map",
        "1:a",
        "-t",
        f"{duration:.2f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output_mp4_path),
    ]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg render failed: {err.decode('utf-8', errors='replace')[-1500:]}")
    return output_mp4_path
