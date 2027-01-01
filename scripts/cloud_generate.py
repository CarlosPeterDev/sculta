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
) -> list[str]:
    preview_dir.mkdir(parents=True, exist_ok=True)
    views = {
        "quad": "quad",
        "front": "front",
        "side": "right",
        "rear": "back",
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


def run_blender_generation(
    req: dict[str, Any],
    args: argparse.Namespace,
    script_file: Path,
    dest_rel: Path,
    out_model_path: Path,
    asset_dir: Path,
    preview_dir: Path,
) -> int:
    """Generate a Blender-authored asset and mobile-first studio previews."""
    asset_dir.mkdir(parents=True, exist_ok=True)
    preview_dir.mkdir(parents=True, exist_ok=True)
    saved_script = asset_dir / f"{out_model_path.stem}_blender.py"
    saved_script.write_text(script_file.read_text(encoding="utf-8"), encoding="utf-8")

    blender = os.environ.get("BLENDER_BIN", "blender")
    cmd = [
        blender, "--background", "--factory-startup",
        "--python", str(script_file),
        "--",
        "--output", str(out_model_path),
        "--preview-dir", str(preview_dir),
        "--quality", req["quality"],
    ]
    proc = run_cmd(cmd)
    if proc.returncode != 0 or not out_model_path.exists():
        raise RuntimeError(
            f"Blender generation failed (exit {proc.returncode}); GLB was not produced."
        )

    previews = [
        f"preview/{name}.png"
        for name in ("phone", "iso", "front", "side", "rear")
        if (preview_dir / f"{name}.png").is_file()
    ]
    required_previews = {"phone.png", "iso.png", "front.png", "side.png", "rear.png"}
    missing_previews = sorted(name for name in required_previews if not (preview_dir / name).is_file())
    if missing_previews:
        raise RuntimeError(f"Blender preview generation incomplete: {missing_previews}")

    validation = validate_glb(out_model_path)
    validation["path"] = str(dest_rel).replace("\\", "/")
    # A syntactically valid but visually empty GLB is not acceptable for this vehicle asset.
    if validation.get("meshes", 0) < 35:
        validation.setdefault("errors", []).append("Vehicle mesh count below the Cybertruck quality gate")
    if validation.get("triangles", 0) < 20000:
        validation.setdefault("errors", []).append("Triangle count below the Cybertruck detail gate")
    if validation.get("textures", 0) < 1 or validation.get("images", 0) < 1:
        validation.setdefault("errors", []).append("Expected embedded image-based PBR textures are missing")
    validation["valid"] = not validation.get("errors")

    validation_path = asset_dir / "validation.json"
    validation_path.write_text(json.dumps(validation, indent=2) + "\n", encoding="utf-8")

    viewer_html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#090d13"><title>Cybertruck · Interactive 3D</title>
<script type="module" src="https://unpkg.com/@google/model-viewer/dist/model-viewer.min.js"></script>
<style>
*{{box-sizing:border-box}}html,body{{margin:0;width:100%;height:100%;background:#090d13;color:#eef3f8;font-family:system-ui,-apple-system,sans-serif;overflow:hidden}}
main{{height:100dvh;display:flex;flex-direction:column;background:radial-gradient(ellipse at 50% 42%,#283544 0%,#111a25 48%,#090d13 100%);padding:env(safe-area-inset-top) 0 env(safe-area-inset-bottom)}}
header{{padding:20px 20px 10px;z-index:2}}.eyebrow{{font-size:10px;letter-spacing:.25em;color:#9fb2c7}}h1{{font-size:23px;letter-spacing:.08em;margin:5px 0 0;font-weight:650}}.sub{{font-size:12px;color:#9aa9b8;margin-top:4px}}
model-viewer{{width:100%;height:100%;flex:1;--poster-color:transparent;background:transparent;touch-action:pan-y}}
footer{{padding:12px 20px 22px;text-align:center;color:#9aa9b8;font-size:11px;letter-spacing:.06em}}
</style></head>
<body><main><header><div class="eyebrow">ELECTRIC PICKUP · DIGITAL MODEL</div><h1>CYBERTRUCK</h1><div class="sub">Drag to orbit · Pinch to zoom · Two fingers to pan</div></header>
<model-viewer src="{out_model_path.name}" camera-controls auto-rotate rotation-per-second="12deg" shadow-intensity="1.1" exposure="1.05" environment-image="neutral" interaction-prompt="none" camera-orbit="35deg 72deg 7.5m" min-camera-orbit="auto auto 4m" max-camera-orbit="auto auto 14m" alt="Interactive Cybertruck-inspired 3D vehicle model"></model-viewer>
<footer>INTERACTIVE 3D VIEW · OPTIMIZED FOR MOBILE</footer></main></body></html>
"""
    (asset_dir / "viewer.html").write_text(viewer_html, encoding="utf-8")

    metadata = {
        "schema_version": "1.1",
        "name": out_model_path.stem.replace("-", " ").title(),
        "category": req["metadata"].get("category", "uncategorized"),
        "subcategory": req["metadata"].get("subcategory"),
        "license": "See package README; asset-specific license must be confirmed.",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "engine": "blender-procedural",
        "prompt": req["prompt"],
        "format": req["format"],
        "quality": req["quality"],
        "source_script": req["script_path"],
        "destination": str(dest_rel).replace("\\", "/"),
        "previews": previews,
        "viewer": str(dest_rel.parent / "viewer.html").replace("\\", "/"),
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
    (asset_dir / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    package_readme = f"""# {out_model_path.stem.replace('-', ' ').title()}

A high-detail, Cybertruck-inspired electric pickup model generated by the Sculta cloud creator.

## Files

- `{out_model_path.name}` — GLB model with embedded PBR textures.
- `viewer.html` — interactive mobile-friendly 3D viewer.
- `preview/phone.png` — portrait hero render for phone screens.
- `preview/iso.png`, `front.png`, `side.png`, `rear.png` — studio views.
- `metadata.json` — model metadata and generation details.
- `validation.json` — automated geometry and asset validation.

## Technical details

- Units: meters
- Format: GLB / glTF 2.0
- Intended use: real-time 3D viewing and game-asset workflows
- Design reference: Tesla Cybertruck; independent fan-made 3D interpretation, not an official Tesla asset.

## License and attribution

Generated asset. Review the repository's asset-specific license and attribution policy before redistribution or commercial use.
"""
    (asset_dir / "README.md").write_text(package_readme, encoding="utf-8")

    summary = {
        "status": "success" if validation.get("valid") else "validation_failed",
        "destination": str(dest_rel).replace("\\", "/"),
        "asset_dir": str(dest_rel.parent).replace("\\", "/"),
        "metadata_path": str(dest_rel.parent / "metadata.json").replace("\\", "/"),
        "validation_path": str(dest_rel.parent / "validation.json").replace("\\", "/"),
        "previews": [str(dest_rel.parent / p).replace("\\", "/") for p in previews],
        "validation": validation,
    }
    if args.summary_json:
        args.summary_json.parent.mkdir(parents=True, exist_ok=True)
        args.summary_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0 if validation.get("valid") else 1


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

    if req["metadata"].get("engine") == "blender":
        if req["format"] != "glb":
            raise ValueError("The Blender vehicle generator currently exports GLB only.")
        return run_blender_generation(
            req, args, script_file, dest_rel, out_model_path, asset_dir, preview_dir
        )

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
    )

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
        "schema_version": "1.0",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "engine": "sculta",
        "sculta_command": " ".join(sculta_cmd),
        "prompt": req["prompt"],
        "format": req["format"],
        "quality": req["quality"],
        "source_script": req["script_path"],
        "destination": str(dest_rel).replace("\\", "/"),
        "previews": previews,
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
    metadata_path = asset_dir / "metadata.json"
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    summary = {
        "status": "success" if validation.get("valid") else "validation_failed",
        "destination": str(dest_rel).replace("\\", "/"),
        "asset_dir": str(dest_rel.parent).replace("\\", "/"),
        "metadata_path": str(dest_rel.parent / "metadata.json").replace("\\", "/"),
        "validation_path": str(dest_rel.parent / "validation.json").replace("\\", "/"),
        "previews": [str(dest_rel.parent / p).replace("\\", "/") for p in previews],
        "validation": validation,
    }
    if args.summary_json:
        args.summary_json.parent.mkdir(parents=True, exist_ok=True)
        args.summary_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(summary, indent=2))
    return 0 if validation.get("valid") else 1


if __name__ == "__main__":
    sys.exit(main())
