#!/usr/bin/env python3
"""Unit tests for the Sculta cloud generation pipeline scripts."""

from __future__ import annotations

import json
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cloud_generate import render_turntable_video, sanitize_destination
from enrich_glb_pbr import _classify_material, _synthesize_maps, enrich_glb
from validate_glb import validate_glb


def _make_minimal_triangle_glb(path: Path) -> None:
    positions = struct.pack(
        "<9f",
        0.0, 0.0, 0.0,
        2.0, 0.0, 0.0,
        0.0, 1.0, 0.5,
    )
    normals = struct.pack(
        "<9f",
        0.0, 0.0, 1.0,
        0.0, 0.0, 1.0,
        0.0, 0.0, 1.0,
    )
    indices = struct.pack("<3H", 0, 1, 2) + b"\x00\x00"
    bin_data = positions + normals + indices

    gltf = {
        "asset": {"version": "2.0", "generator": "unit-test"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "materials": [
            {
                "name": "metallic_paint_pearl",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.85, 0.87, 0.90, 1.0],
                    "metallicFactor": 0.8,
                    "roughnessFactor": 0.2,
                },
            }
        ],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "NORMAL": 1},
                        "indices": 2,
                        "material": 0,
                    }
                ]
            }
        ],
        "buffers": [{"byteLength": len(bin_data)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(positions)},
            {"buffer": 0, "byteOffset": len(positions), "byteLength": len(normals)},
            {"buffer": 0, "byteOffset": len(positions) + len(normals), "byteLength": 6},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 2, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
    }
    json_bytes = json.dumps(gltf).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "
    total = 12 + 8 + len(json_bytes) + 8 + len(bin_data)
    header = struct.pack("<4sII", b"glTF", 2, total)
    j_hdr = struct.pack("<II", len(json_bytes), 0x4E4F534A)
    b_hdr = struct.pack("<II", len(bin_data), 0x004E4942)
    path.write_bytes(header + j_hdr + json_bytes + b_hdr + bin_data)


class TestPipeline(unittest.TestCase):
    def test_sanitize_destination_valid(self) -> None:
        self.assertEqual(
            sanitize_destination("models/cars/sedan.glb"),
            Path("models/cars/sedan.glb"),
        )
        self.assertEqual(
            sanitize_destination("cars/sedan.glb"),
            Path("models/cars/sedan.glb"),
        )

    def test_sanitize_destination_rejects_traversal(self) -> None:
        with self.assertRaises(ValueError):
            sanitize_destination("../secret.glb")
        with self.assertRaises(ValueError):
            sanitize_destination("/etc/passwd")

    def test_phone_material_names_map_to_physical_pbr_profiles(self) -> None:
        self.assertEqual(_classify_material("frame_titanium"), "metallic_paint")
        self.assertEqual(_classify_material("camera_ring_anodized"), "metallic_paint")
        self.assertEqual(_classify_material("camera_lens_glass"), "glass")
        self.assertEqual(_classify_material("front_camera_lens"), "glass")

    def test_all_pbr_profiles_generate_shape_consistent_maps(self) -> None:
        profiles = (
            "metallic_paint", "rubber_tire", "alloy_rim", "brake_disc",
            "brake_caliper", "glass", "lamp", "dark_trim",
        )
        for profile in profiles:
            with self.subTest(profile=profile):
                maps = _synthesize_maps(
                    profile=profile,
                    base_rgba=[0.65, 0.68, 0.72, 1.0],
                    metallic_factor=0.75,
                    roughness_factor=0.35,
                    size=32,
                    seed=7,
                )
                self.assertEqual(len(maps), 4)
                self.assertTrue(all(isinstance(item, bytes) and len(item) > 8 for item in maps))

    def test_turntable_video_uses_sculta_renderer_and_ffmpeg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview = Path(tmp) / "preview"
            def fake_run(cmd: list[str], stdin_text: str | None = None, cwd: Path | None = None):
                if cmd[0] == "sculta":
                    frames = Path(cmd[cmd.index("--out") + 1])
                    frames.mkdir(parents=True, exist_ok=True)
                    for i in range(4):
                        (frames / f"frame_{i:04d}.png").write_bytes(b"png")
                else:
                    Path(cmd[-1]).write_bytes(b"fake-mp4")
                return subprocess.CompletedProcess(cmd, 0, "", "")
            with patch("cloud_generate.shutil.which", return_value="/usr/bin/ffmpeg"), patch("cloud_generate.run_cmd", side_effect=fake_run) as run:
                video = render_turntable_video(["sculta"], "phone = box(1,1,1)", preview, 512, True, True, frames=4)
            self.assertEqual(video.read_bytes(), b"fake-mp4")
            self.assertIn("--turntable", run.call_args_list[0].args[0])
            self.assertFalse((preview / "turntable_frames").exists())

    def test_validate_and_enrich_glb(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw_glb = Path(tmp) / "raw.glb"
            out_glb = Path(tmp) / "enriched.glb"
            _make_minimal_triangle_glb(raw_glb)

            raw_report = validate_glb(raw_glb)
            self.assertTrue(raw_report["valid"], raw_report["errors"])
            self.assertEqual(raw_report["vertices"], 3)
            self.assertEqual(raw_report["triangles"], 1)
            self.assertEqual(raw_report["textures"], 0)

            enrich_info = enrich_glb(raw_glb, out_glb, texture_size=64)
            self.assertEqual(enrich_info["uvs_added"], 1)
            self.assertEqual(enrich_info["materials_enriched"], 1)
            self.assertEqual(enrich_info["total_textures"], 4)
            self.assertIn("KHR_materials_clearcoat", enrich_info["extensions_used"])

            enriched_report = validate_glb(out_glb)
            self.assertTrue(enriched_report["valid"], enriched_report["errors"])
            self.assertEqual(enriched_report["textures"], 4)
            self.assertEqual(enriched_report["images"], 4)
            self.assertEqual(enriched_report["missing_images"], 0)
            self.assertEqual(enriched_report["primitives_with_uvs"], 1)


if __name__ == "__main__":
    unittest.main()
