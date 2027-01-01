#!/usr/bin/env python3
"""Strict GLB (glTF 2.0 binary) validator for Sculta cloud generation pipeline.

Validates:
- File existence and non-empty size
- Binary GLB header magic ('glTF'), version (2), and exact length match
- JSON and BIN chunk alignment and integrity
- Mesh count, primitive count, vertex/triangle counts, NaN/Inf position checks
- Bounding box dimensions (meters) and scale sanity
- Material assignments, texture/image/bufferView references
- Extensions summary

Usage:
    python3 scripts/validate_glb.py path/to/model.glb [--out validation.json]
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from pathlib import Path
from typing import Any

GLB_MAGIC = b"glTF"
GLB_VERSION = 2
CHUNK_TYPE_JSON = 0x4E4F534A  # b"JSON"
CHUNK_TYPE_BIN = 0x004E4942   # b"BIN\x00"


def parse_glb(path: Path) -> tuple[dict[str, Any], bytes]:
    data = path.read_bytes()
    if len(data) < 20:
        raise ValueError(f"GLB file too small ({len(data)} bytes)")

    magic, version, total_length = struct.unpack_from("<4sII", data, 0)
    if magic != GLB_MAGIC:
        raise ValueError(f"Invalid GLB magic: {magic!r} (expected {GLB_MAGIC!r})")
    if version != GLB_VERSION:
        raise ValueError(f"Unsupported GLB version: {version} (expected {GLB_VERSION})")
    if total_length != len(data):
        raise ValueError(
            f"GLB header length mismatch: header={total_length}, actual={len(data)}"
        )

    offset = 12
    gltf: dict[str, Any] | None = None
    bin_blob = b""

    while offset < len(data):
        if offset + 8 > len(data):
            raise ValueError(f"Truncated GLB chunk header at offset {offset}")
        chunk_len, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        if offset + chunk_len > len(data):
            raise ValueError(
                f"Truncated GLB chunk payload at offset {offset} (len={chunk_len})"
            )
        payload = data[offset : offset + chunk_len]
        offset += chunk_len

        if chunk_type == CHUNK_TYPE_JSON:
            gltf = json.loads(payload.decode("utf-8").rstrip(" \x00"))
        elif chunk_type == CHUNK_TYPE_BIN:
            bin_blob = payload

    if gltf is None:
        raise ValueError("GLB missing JSON chunk")

    return gltf, bin_blob


def read_vec3_accessor(
    gltf: dict[str, Any], bin_blob: bytes, accessor_idx: int
) -> list[tuple[float, float, float]]:
    accessors = gltf.get("accessors", [])
    buffer_views = gltf.get("bufferViews", [])
    if accessor_idx < 0 or accessor_idx >= len(accessors):
        raise ValueError(f"Accessor index out of bounds: {accessor_idx}")

    acc = accessors[accessor_idx]
    bv_idx = acc.get("bufferView")
    if bv_idx is None or bv_idx >= len(buffer_views):
        raise ValueError(f"Accessor {accessor_idx} references invalid bufferView {bv_idx}")

    comp_type = acc.get("componentType")
    acc_type = acc.get("type")
    if comp_type != 5126 or acc_type != "VEC3":
        return []

    bv = buffer_views[bv_idx]
    count = int(acc.get("count", 0))
    base_offset = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    stride = int(bv.get("byteStride") or 12)

    out: list[tuple[float, float, float]] = []
    for i in range(count):
        pos = base_offset + i * stride
        if pos + 12 > len(bin_blob):
            raise ValueError(f"Accessor {accessor_idx} reads past BIN buffer at vertex {i}")
        out.append(struct.unpack_from("<fff", bin_blob, pos))
    return out


def validate_glb(
    path: Path,
    min_dim: float = 0.01,
    max_dim: float = 1000.0,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    if not path.exists():
        return {
            "valid": False,
            "path": str(path),
            "errors": [f"File does not exist: {path}"],
            "warnings": [],
        }

    file_size = path.stat().st_size
    if file_size == 0:
        return {
            "valid": False,
            "path": str(path),
            "size_bytes": 0,
            "errors": ["File is empty (0 bytes)"],
            "warnings": [],
        }

    try:
        gltf, bin_blob = parse_glb(path)
    except Exception as exc:
        return {
            "valid": False,
            "path": str(path),
            "size_bytes": file_size,
            "errors": [str(exc)],
            "warnings": [],
        }

    asset = gltf.get("asset", {})
    meshes = gltf.get("meshes", [])
    nodes = gltf.get("nodes", [])
    scenes = gltf.get("scenes", [])
    materials = gltf.get("materials", [])
    textures = gltf.get("textures", [])
    images = gltf.get("images", [])
    buffer_views = gltf.get("bufferViews", [])
    accessors = gltf.get("accessors", [])
    extensions_used = gltf.get("extensionsUsed", [])

    for idx, bv in enumerate(buffer_views):
        bv_off = int(bv.get("byteOffset", 0))
        bv_len = int(bv.get("byteLength", 0))
        if bv_off < 0 or bv_len < 0 or bv_off + bv_len > len(bin_blob):
            errors.append(
                f"bufferView[{idx}] out of bounds: offset={bv_off}, len={bv_len}, bin={len(bin_blob)}"
            )

    missing_images = 0
    for idx, img in enumerate(images):
        bv_idx = img.get("bufferView")
        uri = img.get("uri")
        if bv_idx is not None:
            if bv_idx < 0 or bv_idx >= len(buffer_views):
                errors.append(f"image[{idx}] references invalid bufferView {bv_idx}")
                missing_images += 1
        elif uri:
            if not uri.startswith("data:"):
                warnings.append(f"image[{idx}] uses external URI: {uri}")
        else:
            errors.append(f"image[{idx}] has neither bufferView nor uri")
            missing_images += 1

    for idx, tex in enumerate(textures):
        src = tex.get("source")
        if src is None or src < 0 or src >= len(images):
            errors.append(f"texture[{idx}] references invalid image index {src}")

    total_vertices = 0
    total_triangles = 0
    total_primitives = 0
    primitives_with_normals = 0
    primitives_with_uvs = 0
    primitives_with_material = 0
    nan_inf_count = 0

    bbox_min = [math.inf, math.inf, math.inf]
    bbox_max = [-math.inf, -math.inf, -math.inf]

    for m_idx, mesh in enumerate(meshes):
        for p_idx, prim in enumerate(mesh.get("primitives", [])):
            total_primitives += 1
            attrs = prim.get("attributes", {})
            pos_idx = attrs.get("POSITION")
            if pos_idx is None:
                errors.append(f"mesh[{m_idx}].primitive[{p_idx}] missing POSITION")
                continue

            pos_acc = accessors[pos_idx]
            v_count = int(pos_acc.get("count", 0))
            total_vertices += v_count

            if "NORMAL" in attrs:
                primitives_with_normals += 1
            if "TEXCOORD_0" in attrs:
                primitives_with_uvs += 1

            mat_idx = prim.get("material")
            if mat_idx is not None:
                if 0 <= mat_idx < len(materials):
                    primitives_with_material += 1
                else:
                    errors.append(
                        f"mesh[{m_idx}].primitive[{p_idx}] invalid material index {mat_idx}"
                    )

            indices_idx = prim.get("indices")
            if indices_idx is not None and 0 <= indices_idx < len(accessors):
                total_triangles += int(accessors[indices_idx].get("count", 0)) // 3
            else:
                total_triangles += v_count // 3

            try:
                pts = read_vec3_accessor(gltf, bin_blob, pos_idx)
                for x, y, z in pts:
                    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                        nan_inf_count += 1
                        continue
                    bbox_min[0] = min(bbox_min[0], x)
                    bbox_min[1] = min(bbox_min[1], y)
                    bbox_max[0] = max(bbox_max[0], x)
                    bbox_max[1] = max(bbox_max[1], y)
                    bbox_min[2] = min(bbox_min[2], z)
                    bbox_max[2] = max(bbox_max[2], z)
            except Exception as exc:
                errors.append(f"mesh[{m_idx}].primitive[{p_idx}] position read error: {exc}")

    if len(meshes) == 0:
        errors.append("GLB contains 0 meshes")
    if total_vertices == 0:
        errors.append("GLB contains 0 vertices")
    if nan_inf_count > 0:
        errors.append(f"GLB contains {nan_inf_count} NaN/Inf vertex coordinates")

    dimensions = None
    bounds = None
    if math.isfinite(bbox_min[0]):
        dims = [round(bbox_max[i] - bbox_min[i], 4) for i in range(3)]
        dimensions = {"x": dims[0], "y": dims[1], "z": dims[2]}
        bounds = {
            "min": [round(v, 4) for v in bbox_min],
            "max": [round(v, 4) for v in bbox_max],
        }
        longest = max(dims)
        if longest < min_dim:
            warnings.append(f"Model appears very small (longest dim = {longest:.4f} m)")
        if longest > max_dim:
            warnings.append(f"Model appears very large (longest dim = {longest:.4f} m)")

    if total_primitives > 0 and primitives_with_normals < total_primitives:
        warnings.append(
            f"{total_primitives - primitives_with_normals}/{total_primitives} primitives missing NORMAL attribute"
        )
    if total_primitives > 0 and primitives_with_uvs < total_primitives:
        warnings.append(
            f"{total_primitives - primitives_with_uvs}/{total_primitives} primitives missing TEXCOORD_0"
        )
    if len(materials) == 0:
        warnings.append("GLB defines 0 materials")
    if len(textures) == 0:
        warnings.append("GLB defines 0 embedded textures (flat factor-only PBR)")

    if file_size > 100 * 1024 * 1024:
        errors.append(f"GLB exceeds GitHub's 100 MB per-file hard limit ({file_size} bytes)")
    elif file_size > 50 * 1024 * 1024:
        warnings.append(
            f"GLB exceeds GitHub's 50 MB recommended file warning ({file_size} bytes)"
        )

    return {
        "valid": len(errors) == 0,
        "path": str(path),
        "size_bytes": file_size,
        "size_mb": round(file_size / (1024 * 1024), 3),
        "gltf_version": asset.get("version"),
        "generator": asset.get("generator"),
        "scenes": len(scenes),
        "nodes": len(nodes),
        "meshes": len(meshes),
        "primitives": total_primitives,
        "vertices": total_vertices,
        "triangles": total_triangles,
        "materials": len(materials),
        "material_names": [m.get("name", f"material_{i}") for i, m in enumerate(materials)],
        "textures": len(textures),
        "images": len(images),
        "missing_images": missing_images,
        "primitives_with_normals": primitives_with_normals,
        "primitives_with_uvs": primitives_with_uvs,
        "primitives_with_material": primitives_with_material,
        "extensions_used": extensions_used,
        "dimensions_m": dimensions,
        "bounds_m": bounds,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a glTF 2.0 binary (.glb) file")
    parser.add_argument("glb_path", type=Path, help="Path to GLB file")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON report path")
    parser.add_argument("--min-dim", type=float, default=0.01)
    parser.add_argument("--max-dim", type=float, default=1000.0)
    args = parser.parse_args()

    report = validate_glb(args.glb_path, min_dim=args.min_dim, max_dim=args.max_dim)
    rendered = json.dumps(report, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
