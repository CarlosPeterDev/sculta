# Sculta Cloud 3D Generation Platform Architecture

This fork (`CarlosPeterDev/sculta`) transforms the upstream pure-Rust headless **Sculta** 3D modeling engine into an **on-demand, cloud-based 3D asset generation platform for AI agents** powered by GitHub Actions.

## Upstream Sculta Core (Preserved)

Sculta v0.6.0 (MIT licensed) is organized as a 10-crate Rust workspace under `crates/`:

- `sculta-core` — Double-precision polyhedral mesh kernel, strict manifold booleans, `loft`/`sweep`/`revolve`/`extrude2d`/`fillet2d`, LSCM UVs, glTF 2.0 `.glb` export, analytic B-Rep `.step`, CPU software rasterizer PNG previews.
- `sculta-lang` — Compact declarative **Sculta-Pipe** parser & evaluator.
- `sculta-cli` — Native headless CLI (`sculta eval`, `render`, `draw`, `lint`, `inspect`, `convert`).
- `sculta-mcp` — Local **stdio JSON-RPC 2.0** MCP server exposing `eval`, `inspect`, `tx`, and `export`. (**Important:** it is *not* a remote HTTP MCP server.)
- `sculta-server` — Optional standalone HTTP microservice (`POST /v1/eval`, `POST /v1/process`).
- `sculta-wasm` — Zero-dependency WebAssembly build (~3 MB) for Node.js, browsers, and edge workers.
- `sculta-cad`, `sculta-fem`, `sculta-print`, `sculta-sheet` — Domain-specific crates.

## Cloud Generation Pipeline

```
AI Agent / User
      │
      ▼  (authenticated GitHub API: workflow_dispatch OR push to requests/**/*.json)
GitHub Actions (ubuntu-latest, CPU-only, on-demand)
      │
      ├── 1. Build/Run Sculta CLI (`--strict --scene`)
      ├── 2. Export base GLB + multi-view PNG previews (quad, front, side, rear, iso)
      ├── 3. Procedural PBR enrichment (`scripts/enrich_glb_pbr.py`)
      │       • Box-projected TEXCOORD_0 UVs if missing
      │       • Seamless tileable PNG maps: baseColor, metallicRoughness, normal, AO
      │       • `KHR_materials_clearcoat` on automotive metallic paint
      ├── 4. Strict GLB validation (`scripts/validate_glb.py`)
      │       • Binary magic/length, chunks, meshes, bounds, NaN/Inf, textures
      └── 5. Direct commit to dedicated `generated-assets` branch (`[skip ci]`)
```

## Storage Strategy & Limits

- **Dedicated Branch (`generated-assets`)**: Generated `.glb` files, `metadata.json`, `validation.json`, reproducible `.sculta` source scripts, and preview PNGs are committed directly to `generated-assets`—never stored permanently in GitHub Actions Artifacts.
- **No Infinite Loops**: The workflow triggers only via `workflow_dispatch` or pushes to `main` under `requests/**/*.json`. Commits go strictly to `generated-assets` with `[skip ci]`.
- **Real GitHub Limits**:
  - Single-file push hard limit: **100 MB** (warning at **50 MB**) without Git LFS.
  - GitHub LFS free tier: **1 GB storage / 1 GB monthly bandwidth** — impractical for high-frequency large assets, so keeping optimized GLBs (1–5 MB) directly in git is preferred.
  - GitHub Actions job timeout cap: **20 minutes** configured (`timeout-minutes: 20`).
  - Public repository safety: Anyone can read public models, but only authenticated accounts with write scope (`actions:write` / `contents:write`) can trigger generation.
