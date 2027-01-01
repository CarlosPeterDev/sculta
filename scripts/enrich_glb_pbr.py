#!/usr/bin/env python3
"""Procedural PBR texture synthesis & glTF 2.0 GLB enrichment (zero GPU).

Sculta exports clean glTF 2.0 PBR materials (color, metallic, roughness, alpha,
emissive, KHR_materials_transmission) and optional UVs. This post-processor:
1. Ensures every mesh primitive has valid box-projected TEXCOORD_0 UVs.
2. Generates seamless tileable PNG texture maps (baseColor, metallicRoughness,
   tangent-space normal, and ambient occlusion) tailored to each material's role.
3. Embeds textures directly inside the GLB binary chunk (self-contained asset).
4. Adds KHR_materials_clearcoat on automotive metallic paint materials.

Requires: numpy, Pillow (pure CPU, works on standard GitHub-hosted Linux runners).
"""

from __future__ import annotations

import argparse
import io
import json
import struct
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

GLB_MAGIC = b"glTF"
GLB_VERSION = 2
CHUNK_TYPE_JSON = 0x4E4F534A  # b"JSON"
CHUNK_TYPE_BIN = 0x004E4942   # b"BIN\x00"


def _pad4(data: bytes, pad_byte: bytes = b"\x00") -> bytes:
    rem = len(data) % 4
    if rem == 0:
        return data
    return data + pad_byte * (4 - rem)


def _read_glb(path: Path) -> tuple[dict[str, Any], bytearray]:
    raw = path.read_bytes()
    magic, version, total_len = struct.unpack_from("<4sII", raw, 0)
    if magic != GLB_MAGIC or version != GLB_VERSION:
        raise ValueError(f"Invalid GLB header in {path}")
    if total_len != len(raw):
        raise ValueError(f"GLB length mismatch in {path}")

    offset = 12
    gltf: dict[str, Any] = {}
    bin_buf = bytearray()
    while offset < len(raw):
        chunk_len, chunk_type = struct.unpack_from("<II", raw, offset)
        offset += 8
        payload = raw[offset : offset + chunk_len]
        offset += chunk_len
        if chunk_type == CHUNK_TYPE_JSON:
            gltf = json.loads(payload.decode("utf-8").rstrip(" \x00"))
        elif chunk_type == CHUNK_TYPE_BIN:
            bin_buf = bytearray(payload)
    return gltf, bin_buf


def _write_glb(path: Path, gltf: dict[str, Any], bin_buf: bytearray) -> None:
    json_bytes = _pad4(
        json.dumps(gltf, separators=(",", ":")).encode("utf-8"), pad_byte=b" "
    )
    bin_bytes = _pad4(bytes(bin_buf), pad_byte=b"\x00")

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    header = struct.pack("<4sII", GLB_MAGIC, GLB_VERSION, total_len)
    json_hdr = struct.pack("<II", len(json_bytes), CHUNK_TYPE_JSON)
    bin_hdr = struct.pack("<II", len(bin_bytes), CHUNK_TYPE_BIN)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + json_hdr + json_bytes + bin_hdr + bin_bytes)


def _append_bytes(gltf: dict[str, Any], bin_buf: bytearray, data: bytes) -> int:
    while len(bin_buf) % 4 != 0:
        bin_buf.append(0)
    offset = len(bin_buf)
    bin_buf.extend(data)

    bvs = gltf.setdefault("bufferViews", [])
    bv_idx = len(bvs)
    bvs.append({
        "buffer": 0,
        "byteOffset": offset,
        "byteLength": len(data),
    })

    buffers = gltf.setdefault("buffers", [{"byteLength": len(bin_buf)}])
    buffers[0]["byteLength"] = len(bin_buf)
    return bv_idx


def _encode_png(arr: np.ndarray, mode: str = "RGB") -> bytes:
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode=mode)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _height_to_normal(height: np.ndarray, strength: float = 2.0) -> np.ndarray:
    dx = (np.roll(height, -1, axis=1) - np.roll(height, 1, axis=1)) * 0.5 * strength
    dy = (np.roll(height, -1, axis=0) - np.roll(height, 1, axis=0)) * 0.5 * strength
    nx = -dx
    ny = dy
    nz = np.ones_like(height)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    rgb = np.stack([(nx / norm) * 0.5 + 0.5, (ny / norm) * 0.5 + 0.5, (nz / norm) * 0.5 + 0.5], axis=-1)
    return (rgb * 255.0).astype(np.uint8)


def _linear_to_srgb_u8(val: float) -> int:
    val = max(0.0, min(1.0, float(val)))
    if val <= 0.0031308:
        srgb = 12.92 * val
    else:
        srgb = 1.055 * (val ** (1.0 / 2.4)) - 0.055
    return int(round(srgb * 255.0))


def _ensure_box_uvs(gltf: dict[str, Any], bin_buf: bytearray) -> int:
    accessors = gltf.setdefault("accessors", [])
    buffer_views = gltf.setdefault("bufferViews", [])
    added = 0

    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.setdefault("attributes", {})
            if "TEXCOORD_0" in attrs or "POSITION" not in attrs:
                continue

            pos_acc = accessors[attrs["POSITION"]]
            pos_bv = buffer_views[pos_acc["bufferView"]]
            count = int(pos_acc["count"])
            pos_off = int(pos_bv.get("byteOffset", 0)) + int(pos_acc.get("byteOffset", 0))
            pos_stride = int(pos_bv.get("byteStride") or 12)

            positions = np.empty((count, 3), dtype=np.float32)
            for i in range(count):
                positions[i] = struct.unpack_from("<fff", bin_buf, pos_off + i * pos_stride)

            if "NORMAL" in attrs:
                n_acc = accessors[attrs["NORMAL"]]
                n_bv = buffer_views[n_acc["bufferView"]]
                n_off = int(n_bv.get("byteOffset", 0)) + int(n_acc.get("byteOffset", 0))
                n_stride = int(n_bv.get("byteStride") or 12)
                normals = np.empty((count, 3), dtype=np.float32)
                for i in range(count):
                    normals[i] = struct.unpack_from("<fff", bin_buf, n_off + i * n_stride)
            else:
                normals = np.zeros_like(positions)
                normals[:, 1] = 1.0

            abs_n = np.abs(normals)
            uvs = np.empty((count, 2), dtype=np.float32)
            scale = 1.5
            mask_x = (abs_n[:, 0] >= abs_n[:, 1]) & (abs_n[:, 0] >= abs_n[:, 2])
            mask_y = (~mask_x) & (abs_n[:, 1] >= abs_n[:, 2])
            mask_z = (~mask_x) & (~mask_y)

            uvs[mask_x, 0] = positions[mask_x, 2] * scale
            uvs[mask_x, 1] = positions[mask_x, 1] * scale
            uvs[mask_y, 0] = positions[mask_y, 0] * scale
            uvs[mask_y, 1] = positions[mask_y, 2] * scale
            uvs[mask_z, 0] = positions[mask_z, 0] * scale
            uvs[mask_z, 1] = positions[mask_z, 1] * scale

            uv_bytes = uvs.tobytes()
            bv_idx = _append_bytes(gltf, bin_buf, uv_bytes)
            acc_idx = len(accessors)
            accessors.append({
                "bufferView": bv_idx,
                "componentType": 5126,
                "count": count,
                "type": "VEC2",
                "min": [float(uvs[:, 0].min()), float(uvs[:, 1].min())],
                "max": [float(uvs[:, 0].max()), float(uvs[:, 1].max())],
            })
            attrs["TEXCOORD_0"] = acc_idx
            added += 1

    return added


def _classify_material(name: str) -> str:
    n = name.lower()
    if any(k in n for k in ("tire", "tyre", "rubber", "tread")):
        return "rubber_tire"
    if any(k in n for k in ("brake_disc", "rotor", "disc")):
        return "brake_disc"
    if "caliper" in n:
        return "brake_caliper"
    if any(k in n for k in ("headlight", "drl", "taillight", "led", "lamp", "light")):
        return "lamp"
    if any(k in n for k in ("glass", "windshield", "window", "sunroof", "glazing", "lens")):
        return "glass"
    if any(k in n for k in ("paint", "body", "hood", "door", "fender", "bumper", "spoiler", "mirror_cap", "roof_arch", "stainless", "cabin", "frame", "titanium", "anodized", "button", "metal")):
        return "metallic_paint"
    if any(k in n for k in ("rim", "alloy", "wheel", "spoke", "hub", "lug")):
        return "alloy_rim"
    return "dark_trim"


def _synthesize_maps(
    profile: str,
    base_rgba: list[float],
    metallic_factor: float,
    roughness_factor: float,
    size: int = 256,
    seed: int = 42,
) -> tuple[bytes, bytes, bytes, bytes]:
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:size, 0:size].astype(np.float32) / size
    base_rgb = np.array(
        [_linear_to_srgb_u8(base_rgba[0]), _linear_to_srgb_u8(base_rgba[1]), _linear_to_srgb_u8(base_rgba[2])],
        dtype=np.float32,
    )

    height = np.zeros((size, size), dtype=np.float32)
    ao = np.ones((size, size), dtype=np.float32) * 0.96
    albedo_mod = np.ones((size, size, 1), dtype=np.float32)
    rough = np.full((size, size), roughness_factor, dtype=np.float32)
    metal = np.full((size, size), metallic_factor, dtype=np.float32)
    normal_strength = 1.5

    if profile == "metallic_paint":
        flake = rng.normal(0.0, 1.0, (size, size)).astype(np.float32)
        swirl = 0.5 + 0.5 * np.sin(2.0 * np.pi * (x * 2.0 + y * 2.0))
        albedo_mod = (0.96 + 0.04 * swirl + 0.025 * flake)[..., None]
        height = 0.15 * flake
        rough = np.clip(roughness_factor + 0.03 * flake + 0.015 * swirl, 0.08, 0.35)
        metal = np.clip(metallic_factor + 0.04 * (flake > 1.2).astype(np.float32), 0.0, 1.0)
        ao = np.clip(0.95 + 0.05 * swirl, 0.85, 1.0)
        normal_strength = 0.55

    elif profile == "rubber_tire":
        ribs = np.sin(2.0 * np.pi * x * 6.0)
        blocks = np.sin(2.0 * np.pi * (y * 20.0 + np.sign(ribs) * x * 3.0))
        groove = ((ribs > 0.72) | (blocks > 0.78)).astype(np.float32)
        grain = rng.normal(0.0, 0.08, (size, size)).astype(np.float32)
        height = (1.0 - groove * 0.85) + grain
        albedo_mod = (0.92 - 0.25 * groove + 0.06 * grain)[..., None]
        rough = np.clip(0.76 + 0.14 * groove + 0.05 * grain, 0.58, 0.96)
        metal = np.full((size, size), 0.02, dtype=np.float32)
        ao = np.clip(0.98 - 0.42 * groove, 0.45, 1.0)
        normal_strength = 4.2

    elif profile == "alloy_rim":
        dx = x - 0.5
        dy = y - 0.5
        angle = np.arctan2(dy, dx)
        radius = np.sqrt(dx * dx + dy * dy)
        brush = np.sin(radius * 220.0) * 0.5 + np.sin(angle * 36.0) * 0.25
        grain = rng.normal(0.0, 0.15, (size, size)).astype(np.float32)
        height = 0.45 * brush + 0.15 * grain
        albedo_mod = (0.96 + 0.06 * brush + 0.03 * grain)[..., None]
        rough = np.clip(roughness_factor + 0.05 * np.abs(brush) + 0.03 * grain, 0.10, 0.42)
        metal = np.full((size, size), np.clip(metallic_factor, 0.85, 1.0), dtype=np.float32)
        ao = np.clip(0.94 + 0.06 * brush, 0.82, 1.0)
        normal_strength = 1.1

    elif profile == "brake_disc":
        dx = x - 0.5
        dy = y - 0.5
        radius = np.sqrt(dx * dx + dy * dy)
        angle = np.arctan2(dy, dx)
        grooves = 0.5 + 0.5 * np.sin(radius * 320.0)
        hole_r = (np.abs((radius * 18.0) % 1.0 - 0.5) < 0.12)
        hole_a = (np.abs(((angle + np.pi) / (2.0 * np.pi) * 24.0 + radius * 4.0) % 1.0 - 0.5) < 0.10)
        holes = (hole_r & hole_a & (radius > 0.18) & (radius < 0.47)).astype(np.float32)
        height = 0.35 * grooves - 0.9 * holes
        albedo_mod = (0.95 + 0.08 * grooves - 0.55 * holes)[..., None]
        rough = np.clip(0.22 + 0.12 * grooves + 0.45 * holes, 0.12, 0.85)
        metal = np.clip(0.95 - 0.35 * holes, 0.5, 1.0)
        ao = np.clip(0.96 - 0.65 * holes - 0.06 * (1.0 - grooves), 0.25, 1.0)
        normal_strength = 3.2

    elif profile == "brake_caliper":
        grain = rng.normal(0.0, 0.35, (size, size)).astype(np.float32)
        height = 0.2 * grain
        albedo_mod = (0.97 + 0.04 * grain)[..., None]
        rough = np.clip(0.28 + 0.05 * grain, 0.18, 0.45)
        metal = np.full((size, size), 0.65, dtype=np.float32)
        ao = np.clip(0.95 + 0.03 * grain, 0.88, 1.0)
        normal_strength = 0.8

    elif profile == "glass":
        wave = 0.5 + 0.5 * np.sin(2.0 * np.pi * (x * 1.0 + y * 1.0))
        height = 0.04 * wave
        albedo_mod = (0.98 + 0.02 * wave)[..., None]
        rough = np.full((size, size), 0.04, dtype=np.float32)
        metal = np.full((size, size), 0.08, dtype=np.float32)
        ao = np.ones((size, size), dtype=np.float32)
        normal_strength = 0.15

    elif profile == "lamp":
        lens = np.sin(2.0 * np.pi * x * 18.0) * 0.5 + np.sin(2.0 * np.pi * y * 10.0) * 0.25
        height = 0.3 * lens
        albedo_mod = (0.96 + 0.06 * lens)[..., None]
        rough = np.clip(0.08 + 0.04 * np.abs(lens), 0.04, 0.22)
        metal = np.full((size, size), 0.1, dtype=np.float32)
        ao = np.clip(0.95 + 0.05 * lens, 0.85, 1.0)
        normal_strength = 1.4

    else:
        stipple = rng.normal(0.0, 0.5, (size, size)).astype(np.float32)
        weave = np.sin(2.0 * np.pi * x * 32.0) * np.sin(2.0 * np.pi * y * 32.0)
        height = 0.22 * stipple + 0.18 * weave
        albedo_mod = (0.95 + 0.06 * weave + 0.03 * stipple)[..., None]
        rough = np.clip(roughness_factor + 0.06 * stipple + 0.04 * weave, 0.35, 0.92)
        metal = np.full((size, size), np.clip(metallic_factor, 0.0, 0.4), dtype=np.float32)
        ao = np.clip(0.92 + 0.06 * weave, 0.78, 1.0)
        normal_strength = 1.4

    base_color_rgb = np.clip(base_rgb[None, None, :] * albedo_mod, 0, 255).astype(np.uint8)
    mr_rgb = np.stack([
        (np.clip(ao, 0.0, 1.0) * 255.0).astype(np.uint8),
        (np.clip(rough, 0.0, 1.0) * 255.0).astype(np.uint8),
        (np.clip(metal, 0.0, 1.0) * 255.0).astype(np.uint8),
    ], axis=-1)
    normal_rgb = _height_to_normal(height, strength=normal_strength)
    ao_rgb = np.repeat((np.clip(ao, 0.0, 1.0) * 255.0).astype(np.uint8)[..., None], 3, axis=-1)

    return (
        _encode_png(base_color_rgb),
        _encode_png(mr_rgb),
        _encode_png(normal_rgb),
        _encode_png(ao_rgb),
    )


def enrich_glb(
    input_path: Path,
    output_path: Path,
    texture_size: int = 256,
) -> dict[str, Any]:
    gltf, bin_buf = _read_glb(input_path)
    uvs_added = _ensure_box_uvs(gltf, bin_buf)

    samplers = gltf.setdefault("samplers", [])
    sampler_idx = len(samplers)
    samplers.append({
        "magFilter": 9729,
        "minFilter": 9987,
        "wrapS": 10497,
        "wrapT": 10497,
    })

    images = gltf.setdefault("images", [])
    textures = gltf.setdefault("textures", [])
    materials = gltf.get("materials", [])
    ext_used = gltf.setdefault("extensionsUsed", [])

    def add_texture(png_bytes: bytes, label: str) -> int:
        bv_idx = _append_bytes(gltf, bin_buf, png_bytes)
        img_idx = len(images)
        images.append({
            "bufferView": bv_idx,
            "mimeType": "image/png",
            "name": label,
        })
        tex_idx = len(textures)
        textures.append({
            "sampler": sampler_idx,
            "source": img_idx,
            "name": label,
        })
        return tex_idx

    enriched_materials: list[dict[str, str]] = []
    for idx, mat in enumerate(materials):
        mat_name = mat.get("name", f"material_{idx}")
        profile = _classify_material(mat_name)
        pbr = mat.setdefault("pbrMetallicRoughness", {})

        if "baseColorTexture" in pbr:
            continue

        base_rgba = pbr.get("baseColorFactor", [0.7, 0.7, 0.7, 1.0])
        metallic_f = float(pbr.get("metallicFactor", 0.0))
        roughness_f = float(pbr.get("roughnessFactor", 0.5))

        bc_png, mr_png, norm_png, ao_png = _synthesize_maps(
            profile=profile,
            base_rgba=base_rgba,
            metallic_factor=metallic_f,
            roughness_factor=roughness_f,
            size=texture_size,
            seed=100 + idx * 17,
        )

        if len(base_rgba) == 4 and base_rgba[3] < 0.999:
            pbr["baseColorFactor"] = [1.0, 1.0, 1.0, float(base_rgba[3])]
        else:
            pbr["baseColorFactor"] = [1.0, 1.0, 1.0, 1.0]

        pbr["baseColorTexture"] = {"index": add_texture(bc_png, f"{mat_name}_baseColor")}
        pbr["metallicRoughnessTexture"] = {"index": add_texture(mr_png, f"{mat_name}_metallicRoughness")}
        pbr["metallicFactor"] = 1.0
        pbr["roughnessFactor"] = 1.0

        mat["normalTexture"] = {
            "index": add_texture(norm_png, f"{mat_name}_normal"),
            "scale": 1.0 if profile != "metallic_paint" else 0.35,
        }
        mat["occlusionTexture"] = {
            "index": add_texture(ao_png, f"{mat_name}_ao"),
            "strength": 0.85,
        }

        if profile == "metallic_paint":
            exts = mat.setdefault("extensions", {})
            exts["KHR_materials_clearcoat"] = {
                "clearcoatFactor": 1.0,
                "clearcoatRoughnessFactor": 0.04,
            }
            if "KHR_materials_clearcoat" not in ext_used:
                ext_used.append("KHR_materials_clearcoat")

        enriched_materials.append({"name": mat_name, "profile": profile})

    _write_glb(output_path, gltf, bin_buf)
    return {
        "input": str(input_path),
        "output": str(output_path),
        "texture_size": texture_size,
        "uvs_added": uvs_added,
        "materials_enriched": len(enriched_materials),
        "total_textures": len(textures),
        "total_images": len(images),
        "profiles": enriched_materials,
        "extensions_used": ext_used,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Embed procedural PBR texture maps into a GLB file")
    parser.add_argument("input_glb", type=Path)
    parser.add_argument("output_glb", type=Path)
    parser.add_argument("--size", type=int, default=256)
    args = parser.parse_args()

    result = enrich_glb(args.input_glb, args.output_glb, texture_size=args.size)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
