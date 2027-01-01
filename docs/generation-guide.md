# Cloud 3D Generation Guide

This guide explains how to generate 3D models completely in the cloud using GitHub Actions—no local PC, Blender, or GPU required.

## One-Time Activation (Zero Local Setup)

Because OAuth tokens without the `workflow` scope cannot write directly to `.github/workflows/`, the workflow file is staged at:

`cloud/workflows/generate-3d-model.yml`

To activate it in GitHub web UI:
1. Open `https://github.com/CarlosPeterDev/sculta/new/main`
2. Set the filename to `.github/workflows/generate-3d-model.yml`
3. Paste the exact contents of `cloud/workflows/generate-3d-model.yml` and commit to `main`.
4. Confirm **Settings → Actions → General → Workflow permissions** is set to **Read and write permissions**.

## Triggering Generation On-Demand

### Option A: GitHub Actions `workflow_dispatch` (Manual or API)
Open the **Actions** tab → **Generate 3D Model (On-Demand)** → **Run workflow** and provide:
- `prompt`: Natural-language description of the asset
- `format`: `glb` (default), `obj`, `stl`, `3mf`, or `step`
- `quality`: `draft` (512px, no PBR textures), `standard` (768px, 256px PBR maps), or `high` (1024px, 256px PBR maps + clearcoat)
- `destination`: e.g. `models/cars/premium-electric-sedan/premium-electric-sedan.glb`
- `script_path`: e.g. `models/cars/premium-electric-sedan/premium-electric-sedan.sculta`

### Option B: Push a Structured Request JSON
Commit a JSON file under `requests/**/*.json` on `main` (see `requests/cars/premium-electric-sedan.json`). GitHub Actions triggers **only** for changes under `requests/**/*.json` and commits the output strictly to the `generated-assets` branch with `[skip ci]`.

## Accessing Generated Models

All generated files live on the dedicated `generated-assets` branch:
- Model GLB: `https://raw.githubusercontent.com/CarlosPeterDev/sculta/generated-assets/models/<category>/<name>/<name>.glb`
- Metadata: `https://raw.githubusercontent.com/CarlosPeterDev/sculta/generated-assets/models/<category>/<name>/metadata.json`
- Validation Report: `https://raw.githubusercontent.com/CarlosPeterDev/sculta/generated-assets/models/<category>/<name>/validation.json`
- Preview PNGs: `.../preview/{quad,front,side,rear,iso}.png`

## PBR Material Enrichment Profiles

`scripts/enrich_glb_pbr.py` synthesizes seamless tileable PNG maps (`baseColor`, `metallicRoughness`, `normal`, `occlusion`) matched by material name:
- `metallic_paint` / `body` / `hood` / `door` / `fender` → metallic flake + `KHR_materials_clearcoat`
- `rubber_tire` / `tread` → circumferential tread ribs, matte roughness, cavity AO
- `alloy_rim` / `spoke` → radial brushed alloy metal
- `brake_disc` / `rotor` → concentric lathe grooves + cross-drilled dimples
- `brake_caliper` → anodized satin crimson finish
- `glass` / `windshield` / `roof` → low-roughness tinted glazing (preserves transmission)
- `headlight` / `taillight` / `led` → lens micro-ribs (preserves emissive glow)
- `dark_trim` / `diffuser` / `skirt` / `seam` → subtle stipple/carbon weave
