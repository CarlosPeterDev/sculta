#!/usr/bin/env python3
"""On-demand cloud 3D asset generation orchestrator for Sculta.

Reads a structured generation request (from CLI flags or a JSON file in requests/),
runs the Sculta CLI headlessly on CPU, optionally enriches GLB exports with
procedural PBR texture maps & clearcoat, renders multi-angle preview PNGs,
validates the output, and writes metadata.json + validation.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from validate_glb import validate_glb

ALLOWED_FORMATS = {"glb", "obj", "stl", "3mf", "step"}
ALLOWED_QUALITIES = {"draft", "standard", "high"}
QUALITY_PRESETS = {
    "draft": {"render_size": 512, "texture_size": 128, "enrich_pbr": False},
    "standard": {"render_size": 768, "texture_size": 256, "enrich_pbr": True},
    "high": {"render_size": 1024, "texture_size": 256, "enrich_pbr": True},
}


def sanitize_destination(dest: str) -> Path:
    cleaned = dest.strip().replace("\\", "/")
    if not cleaned:
        raise ValueError("Destination path cannot be empty")
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise ValueError(f"Destination must be relative, got: {dest}")
    parts = [p for p in cleaned.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError(f"Invalid destination path traversal: {dest}")
    if parts[0] != "models":
        parts = ["models"] + parts
    return Path(*parts)


def run_cmd(cmd: list[str], stdin_text: str | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    print(f"$ {' '.join(cmd)}", flush=True)
    proc = subprocess.run(
        cmd,
        input=stdin_text,
        text=True,
        capture_output=True,
        cwd=str(cwd) if cwd else None,
        check=False,
    )
    if proc.stdout:
        print(proc.stdout.rstrip(), flush=True)
    if proc.stderr:
        print(proc.stderr.rstrip(), file=sys.stderr, flush=True)
    return proc


def load_request(args: argparse.Namespace) -> dict[str, Any]:
    req: dict[str, Any] = {}
    if args.request_file:
        req = json.loads(Path(args.request_file).read_text(encoding="utf-8"))

    prompt = (args.prompt or req.get("prompt") or "").strip()
    fmt = (args.format or req.get("format") or "glb").strip().lower().lstrip(".")
    quality = (args.quality or req.get("quality") or "high").strip().lower()
    destination = (args.destination or req.get("destination") or "").strip()
    script_path = (args.script_path or req.get("script_path") or "").strip()
    enrich_pbr = req.get("enrich_pbr", None)
    metadata = req.get("metadata", {})
    if args.metadata_json:
        metadata.update(json.loads(args.metadata_json))

    if fmt not in ALLOWED_FORMATS:
        raise ValueError(f"Unsupported format {fmt!r}. Allowed: {sorted(ALLOWED_FORMATS)}")
    if quality not in ALLOWED_QUALITIES:
        raise ValueError(f"Unsupported quality {quality!r}. Allowed: {sorted(ALLOWED_QUALITIES)}")
    if not destination:
        slug = re.sub(r"[^a-z0-9]+", "-", prompt.lower()).strip("-")[:48] or "asset"
        destination = f"models/generated/{slug}/{slug}.{fmt}"

    dest_path = sanitize_destination(destination)
    return {
        "prompt": prompt,
        "format": fmt,
        "quality": quality,
        "destination": dest_path,
        "script_path": script_path,
        "enrich_pbr": enrich_pbr,
        "metadata": metadata if isinstance(metadata, dict) else {},
        "strict": bool(req.get("strict", True)),
        "scene": bool(req.get("scene", True)),
    }


def resolve_sculta_bin(explicit: str | None) -> list[str]:
    if explicit and Path(explicit).exists():
        return [explicit]
    for candidate in ("sculta", "./target/release/sculta"):
        found = subprocess.run(["which", candidate], capture_output=True, text=True)
        if found.returncode == 0 and found.stdout.strip():
            return [found.stdout.strip()]
    return ["npx", "-y", "sculta-3d@0.6.0"]


def render_previews(
    sculta_cmd: list[str],
    script_text: str,
    preview_dir: Path,
    size: int,
    strict: bool,
    scene: bool,
    view_map: dict[str, str] | None = None,
) -> list[str]:
    preview_dir.mkdir(parents=True, exist_ok=True)
    # Keep vehicle labels compatible; phone assets use the display/back faces.
    views = view_map or {
        "quad": "quad",
        "front": "left",
        "side": "front",
        "rear": "right",
        "iso": "iso",
    }
    generated: list[str] = []
    for filename_stem, sculta_view in views.items():
        out_png = preview_dir / f"{filename_stem}.png"
        cmd = [
            *sculta_cmd,
            "eval",
            *(["--strict"] if strict else []),
            *(["--scene"] if scene else []),
            "--render",
            str(out_png),
            "--view",
            sculta_view,
            "--size",
            str(size),
        ]
        proc = run_cmd(cmd, stdin_text=script_text)
        if proc.returncode == 0 and out_png.exists() and out_png.stat().st_size > 0:
            generated.append(f"preview/{filename_stem}.png")
        else:
            print(f"WARNING: preview render failed for view={sculta_view}", file=sys.stderr)
    return generated


def render_turntable_video(sculta_cmd: list[str], script_text: str, preview_dir: Path, size: int, strict: bool, scene: bool, frames: int = 72) -> Path:
    """Render a native Sculta camera orbit and encode it as an MP4 video."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required to encode the Sculta turntable video")
    frame_dir = preview_dir / "turntable_frames"
    cmd = [*sculta_cmd, "render", *(["--strict"] if strict else []), *(["--scene"] if scene else []),
           "--turntable", str(frames), "--size", str(min(size, 768)), "--out", str(frame_dir)]
    result = run_cmd(cmd, stdin_text=script_text)
    if result.returncode != 0 or not (frame_dir / "frame_0000.png").is_file() or not (frame_dir / f"frame_{frames-1:04d}.png").is_file():
        raise RuntimeError("Sculta turntable rendering failed or produced an incomplete frame sequence")
    video_path = preview_dir / "turntable.mp4"
    encode = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-framerate", "24",
              "-start_number", "0", "-i", str(frame_dir / "frame_%04d.png"), "-frames:v", str(frames),
              "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
              "-movflags", "+faststart", "-metadata", "title=Sculta native 3D turntable", str(video_path)]
    encoded = run_cmd(encode)
    if encoded.returncode != 0 or not video_path.is_file() or video_path.stat().st_size == 0:
        raise RuntimeError("FFmpeg failed to encode the Sculta turntable video")
    shutil.rmtree(frame_dir, ignore_errors=True)
    return video_path


def create_mobile_preview(preview_dir: Path, size: int) -> str | None:
    """Compose a portrait marketplace hero image from Sculta native ISO render."""
    source = preview_dir / "iso.png"
    if not source.is_file():
        return None
    from PIL import Image, ImageDraw, ImageFont
    width, height = 1080, 1350
    canvas = Image.new("RGB", (width, height))
    pixels = canvas.load()
    for y in range(height):
        t = y / max(1, height - 1)
        color = (int(8 + 13*t), int(13 + 18*t), int(21 + 27*t))
        for x in range(width):
            pixels[x, y] = color
    art = Image.open(source).convert("RGBA")
    # Remove the connected background and the disconnected white floor plane.
    # Keep the phone's silver highlights and warm camera flash.
    ImageDraw.floodfill(art, (0, 0), (8, 14, 22, 0), thresh=30)
    art_pixels = art.load()
    for y in range(art.height):
        for x in range(art.width):
            red, green, blue, alpha = art_pixels[x, y]
            if alpha and red > 230 and green > 230 and blue > 230:
                art_pixels[x, y] = (red, green, blue, 0)
    art = art.crop((36, 36, art.width - 24, art.height - 24))
    alpha_bounds = art.getchannel("A").getbbox()
    if alpha_bounds:
        art = art.crop(alpha_bounds)
    art.thumbnail((1000, 970), Image.Resampling.LANCZOS)
    canvas_rgba = canvas.convert("RGBA")
    canvas_rgba.alpha_composite(art, ((width-art.width)//2, 215+(970-art.height)//2))
    canvas = canvas_rgba.convert("RGB")
    draw = ImageDraw.Draw(canvas)
    try:
        title_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 46)
        sub_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 18)
    except OSError:
        title_font, sub_font = ImageFont.load_default(), ImageFont.load_default()
    draw.text((64, 66), "SCULTA REFERENCE PHONE", font=title_font, fill=(238,244,250))
    draw.text((68, 132), "NATIVE 3D MODEL / SMARTPHONE", font=sub_font, fill=(142,165,188))
    draw.line((68, 174, width-68, 174), fill=(64,82,101), width=2)
    draw.text((68, height-78), "GLB / METRIC SCALE / MOBILE PREVIEW", font=sub_font, fill=(142,165,188))
    canvas.save(preview_dir / "phone.png", format="PNG", optimize=True)
    return "preview/phone.png"

def main() -> int:
    parser = argparse.ArgumentParser(description="Sculta cloud 3D model generator")
    parser.add_argument("--request-file", default=None)
    parser.add_argument("--prompt", default=None)
    parser.add_argument("--format", default=None)
    parser.add_argument("--quality", default=None)
    parser.add_argument("--destination", default=None)
    parser.add_argument("--script-path", default=None)
    parser.add_argument("--metadata-json", default=None)
    parser.add_argument("--sculta-bin", default=None)
    parser.add_argument("--output-root", type=Path, default=Path("out"))
    parser.add_argument("--summary-json", type=Path, default=None)
    args = parser.parse_args()

    req = load_request(args)
    preset = QUALITY_PRESETS[req["quality"]]
    do_enrich = preset["enrich_pbr"] if req["enrich_pbr"] is None else bool(req["enrich_pbr"])

    if not req["script_path"]:
        raise ValueError(
            "No script_path provided. Provide a Sculta-Pipe script path in the request JSON "
            "or via workflow_dispatch 'script_path'."
        )

    script_file = Path(req["script_path"])
    if not script_file.exists():
        raise FileNotFoundError(f"Sculta script not found: {script_file}")
    dest_rel: Path = req["destination"]
    out_model_path = args.output_root / dest_rel
    asset_dir = out_model_path.parent
    preview_dir = asset_dir / "preview"
    asset_dir.mkdir(parents=True, exist_ok=True)

    script_text = script_file.read_text(encoding="utf-8")
    sculta_cmd = resolve_sculta_bin(args.sculta_bin)
    raw_model_path = out_model_path.with_name(f".raw_{out_model_path.name}")

    eval_cmd = [
        *sculta_cmd,
        "eval",
        *(["--strict"] if req["strict"] else []),
        *(["--scene"] if req["scene"] else []),
        "--out",
        str(raw_model_path),
    ]
    eval_proc = run_cmd(eval_cmd, stdin_text=script_text)
    if eval_proc.returncode != 0 or not raw_model_path.exists():
        raise RuntimeError(
            f"Sculta evaluation failed (exit {eval_proc.returncode}). Check stderr above."
        )

    saved_script_path = asset_dir / f"{out_model_path.stem}.sculta"
    saved_script_path.write_text(script_text, encoding="utf-8")

    pbr_enrichment: dict[str, Any] | None = None
    if req["format"] == "glb" and do_enrich:
        try:
            from enrich_glb_pbr import enrich_glb

            pbr_enrichment = enrich_glb(
                raw_model_path,
                out_model_path,
                texture_size=int(preset["texture_size"]),
            )
            raw_model_path.unlink(missing_ok=True)
        except Exception as exc:
            print(f"WARNING: PBR enrichment skipped due to error: {exc}", file=sys.stderr)
            raw_model_path.replace(out_model_path)
    else:
        raw_model_path.replace(out_model_path)

    previews = render_previews(
        sculta_cmd=sculta_cmd,
        script_text=script_text,
        preview_dir=preview_dir,
        size=int(preset["render_size"]),
        strict=req["strict"],
        scene=req["scene"],
        view_map=(
            {"quad": "quad", "front": "front", "side": "right", "rear": "back", "iso": "iso"}
            if req["metadata"].get("subcategory") == "smartphones"
            else None
        ),
    )
    turntable_video = render_turntable_video(sculta_cmd, script_text, preview_dir, int(preset["render_size"]), req["strict"], req["scene"])
    phone_preview = create_mobile_preview(preview_dir, int(preset["render_size"]))
    if phone_preview:
        previews.append(phone_preview)


    if req["format"] == "glb":
        validation = validate_glb(out_model_path)
        validation["path"] = str(dest_rel).replace("\\", "/")
    else:
        exists = out_model_path.exists()
        size_bytes = out_model_path.stat().st_size if exists else 0
        validation = {
            "valid": exists and size_bytes > 0,
            "path": str(dest_rel).replace("\\", "/"),
            "size_bytes": size_bytes,
            "size_mb": round(size_bytes / (1024 * 1024), 3),
            "errors": [] if exists and size_bytes > 0 else ["Exported file missing or empty"],
            "warnings": [],
        }

    validation_path = asset_dir / "validation.json"
    validation_path.write_text(json.dumps(validation, indent=2) + "\n", encoding="utf-8")

    metadata = {
        "schema_version": "1.1",
        "name": out_model_path.stem.replace("-", " ").title(),
        "category": req["metadata"].get("category", "uncategorized"),
        "subcategory": req["metadata"].get("subcategory"),
        "license": req["metadata"].get("license", "See package README; asset-specific license must be confirmed."),
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "engine": "sculta",
        "sculta_command": " ".join(sculta_cmd),
        "prompt": req["prompt"],
        "format": req["format"],
        "quality": req["quality"],
        "source_script": req["script_path"],
        "destination": str(dest_rel).replace("\\", "/"),
        "previews": previews,
        "video": turntable_video.relative_to(asset_dir).as_posix(),
        "pbr_enrichment": pbr_enrichment,
        "validation_summary": {
            "valid": validation.get("valid", False),
            "size_bytes": validation.get("size_bytes", 0),
            "triangles": validation.get("triangles"),
            "vertices": validation.get("vertices"),
            "materials": validation.get("materials"),
            "textures": validation.get("textures"),
            "dimensions_m": validation.get("dimensions_m"),
        },
        "custom_metadata": req["metadata"],
        "github_run_id": os.environ.get("GITHUB_RUN_ID"),
        "github_sha": os.environ.get("GITHUB_SHA"),
    }
    metadata["viewer"] = "viewer.html"
    viewer_html = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>MODEL_NAME — 3D Viewer</title>
  <script type="module" src="https://ajax.googleapis.com/ajax/libs/model-viewer/4.0.0/model-viewer.min.js"></script>
  <style>
    * { box-sizing: border-box; }
    html, body { margin: 0; min-height: 100%; background: #0b111b; color: #eef4fa; font: 15px system-ui, sans-serif; }
    main { min-height: 100vh; display: grid; grid-template-rows: auto minmax(360px, 1fr) auto auto; padding: 20px; gap: 14px; }
    header, footer { max-width: 1100px; width: 100%; margin: auto; }
    h1 { margin: 0 0 6px; font-size: clamp(22px, 4vw, 34px); }
    p { margin: 0; color: #9eafc2; }
    model-viewer { width: 100%; height: min(62vh, 720px); min-height: 360px; background: radial-gradient(ellipse at center, #25364b, #0b111b 70%); border: 1px solid #26374a; border-radius: 18px; }\n    video { display: block; width: 100%; max-height: 420px; border: 1px solid #26374a; border-radius: 18px; background: #05080d; }
    footer { font-size: 13px; color: #9eafc2; }
  </style>
</head>
<body>
  <main>
    <header><h1>MODEL_NAME</h1><p>Native Sculta model · GLB · Metric units</p></header>
    <model-viewer src="./MODEL_FILE" camera-controls auto-rotate shadow-intensity="1" exposure="1" environment-image="neutral" interaction-prompt="auto" loading="eager" ar></model-viewer>
    <video controls loop muted playsinline preload="metadata" src="./preview/turntable.mp4"></video>
    <footer>Independent generic smartphone design created with Sculta.</footer>
  </main>
</body>
</html>
""".replace("MODEL_NAME", metadata["name"]).replace("MODEL_FILE", out_model_path.name)
    (asset_dir / "viewer.html").write_text(viewer_html, encoding="utf-8")

    metadata_path = asset_dir / "metadata.json"
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    package_readme = (
        "# " + metadata["name"] + "\n\n"
        "A procedural 3D asset authored and evaluated with the native Sculta engine.\n\n"
        "## Package contents\n\n"
        "- " + out_model_path.name + " — GLB model.\n"
        "- " + out_model_path.stem + ".sculta — editable native Sculta-Pipe source.\n"
        "- preview/phone.png — portrait marketplace preview.\n"
        "- preview/turntable.mp4 — 72-frame native Sculta orbit render.\n"
        "- preview/iso.png, front.png, side.png, rear.png — Sculta-rendered views.\n"
        "- metadata.json — generation metadata.\n"
        "- validation.json — automated export validation.\n\n"
        "## Technical details\n\n"
        "- Units: meters\n- Format: glTF 2.0 binary (GLB)\n- Creator: Sculta native Rust engine\n"
        "- Design: independent procedural model created with Sculta.\n\n"
        "## License\n\nReview the asset-specific license before redistribution or commercial use.\n"
    )
    (asset_dir / "README.md").write_text(package_readme, encoding="utf-8")
    summary = {
        "status": "success" if validation.get("valid") else "validation_failed",
        "destination": str(dest_rel).replace("\\", "/"),
        "asset_dir": str(dest_rel.parent).replace("\\", "/"),
        "metadata_path": str(dest_rel.parent / "metadata.json").replace("\\", "/"),
        "validation_path": str(dest_rel.parent / "validation.json").replace("\\", "/"),
        "previews": [str(dest_rel.parent / p).replace("\\", "/") for p in previews],
        "video": (dest_rel.parent / "preview" / "turntable.mp4").as_posix(),
        "validation": validation,
    }
    if args.summary_json:
        args.summary_json.parent.mkdir(parents=True, exist_ok=True)
        args.summary_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(summary, indent=2))
    return 0 if validation.get("valid") else 1


if __name__ == "__main__":
    sys.exit(main())
