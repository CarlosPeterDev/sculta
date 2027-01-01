# Scult Headless 3D Production Engine — Source-Mapped Upgrade Plan

This document maps the approved Scult production-engine upgrade onto the existing Rust workspace (`CarlosPeterDev/sculta`) without introducing unnecessary new crates, replacing Scult with Blender, or breaking the two-repository architecture with `CarlosPeterDev/3D_Models`.

## Status Summary

- **Repository A (Engine):** `CarlosPeterDev/sculta` (pure-Rust headless 3D modeling engine)
- **Repository B (Marketplace):** `CarlosPeterDev/3D_Models` (catalog schema, CI validation, published packages)
- **Protected branches (do not delete):** `main`, `generated-assets`, `cybertruck-realism-qa`
- **Dev environment added on this branch:** `.devcontainer/devcontainer.json` (GitHub Codespaces / VS Code Dev Containers) and `.github/workflows/production-upgrade-check.yml` (Rust CI verification on `feat/**` branches and PRs)

> **Important Note on Source Reads & Verification:** This plan is mapped to the live repository directory tree, crate layout, and file sizes/SHAs verified via GitHub API. Existing `.rs` file bodies must be read in full inside the Rust environment (Codespaces / local clone) before editing any existing file. No Rust compilation or test run has been claimed in this commit; CI runs automatically on this pull request.

## Asset Protection Audit (`sculta/models/` vs. `3D_Models/models/`)

Do **not** delete anything under `models/cars/` yet:

| Asset Path in `sculta` | Size & Blob SHA | Status in `CarlosPeterDev/3D_Models` | Action Required |
| :--- | :--- | :--- | :--- |
| `models/cars/cybertruck/cybertruck.sculta` | `8,779 bytes` (`f3052eb0...`) | `models/vehicles/pickups/cybertruck/cybertruck.sculta` is `8,115 bytes` (`c9e32829...`, matching `scripts/cybertruck.sculta`) | **Diff and reconcile first.** The two `.sculta` files are not identical. |
| `models/cars/premium-electric-sedan/premium-electric-sedan.sculta` | `8,953 bytes` (`5a454008...`) | **Missing** from `3D_Models/models/vehicles/` | **Preserve.** Build, validate, and publish to `3D_Models` before removing from `sculta`. |

`3D_Models/models/vehicles/pickups/cybertruck/` currently contains: `cybertruck.glb` (`4,342,092 bytes`), `cybertruck.sculta` (`8,115 bytes`), `metadata.json`, `validation.json`, `viewer.html`, `README.md`, and `preview/{front,iso,phone,quad,rear,side}.png`.

## Existing Workspace Crates

Reuse the existing crates; avoid adding unnecessary new crates:

1. `crates/sculta-core` — Geometry, B-rep/boolean, curves, deform, remesh, repair, UV, BVH/spatial, instancing, op_cache, invariants, rendering, scene, and format import/export.
2. `crates/sculta-cad` — Parametric CAD workflows.
3. `crates/sculta-cli` — Headless CLI (`main.rs`, `camera.rs`, `convert_cmd.rs`, `ledger.rs`).
4. `crates/sculta-mcp` — Agent-facing MCP server (`main.rs`).
5. `crates/sculta-server` — Remote/cloud execution server.
6. `crates/sculta-fem` — Finite-element / physics analysis foundation.

## Source-Mapped Implementation Milestones

### Milestone A — Native PBR Material System (`sculta-core`)
- **Existing modules:** `crates/sculta-core/src/scene.rs`, `crates/sculta-core/src/export.rs`, `crates/sculta-core/src/formats/usd.rs`, `scripts/enrich_glb_pbr.py` (reference workflow only)
- **New modules:** `crates/sculta-core/src/material.rs` (PBR parameters: base color, metallic, roughness, normal, height/displacement, AO, opacity, transmission, IOR, clearcoat, anisotropy, SSS, emission, thin-film; real-world preset catalog)
- **CLI / MCP:** Material assign/inspect/preset subcommands in `sculta-cli/src/main.rs` and typed JSON tools in `sculta-mcp/src/main.rs`
- **Tests:** Round-trip serialization in native scene format, glTF/GLB PBR export invariants, physical bounds validation

### Milestone B — Procedural Material & Texture Generation (`sculta-core`)
- **Existing modules:** `crates/sculta-core/src/op_cache.rs`, `crates/sculta-core/src/render/jpeg.rs`
- **New modules:** `crates/sculta-core/src/material_graph.rs` (reusable node graph: noise, fBM, Voronoi, brushed, triplanar, blend, weathering/wetness masks), `crates/sculta-core/src/texture.rs` (CPU procedural baking, mipmap chain, UV/atlas helpers)
- **Dependencies:** Pure-Rust math/hash utilities (reuse `fasthash.rs` and `math.rs`); zero paid AI APIs required
- **Tests:** Deterministic hash-verified texture outputs across metals, wet/dry asphalt, concrete, wood, glass, rubber, and stone

### Milestone C & D — Lighting, Path Tracing & Real-Time Preview (`sculta-core`)
- **Existing modules:** `crates/sculta-core/src/render.rs`, `crates/sculta-core/src/render/{blend,camera,checksum,projection}.rs`, `crates/sculta-core/src/scene/preview.rs`, `crates/sculta-core/src/bvh4.rs`
- **New modules:**
  - `crates/sculta-core/src/render/lighting.rs` (physically based sun/moon, area lights, HDRI environment sampling, atmospheric scattering, volumetric fog toggles)
  - `crates/sculta-core/src/render/pathtrace.rs` (optional CPU path tracer over existing `bvh4.rs` with adaptive sampling, multiple bounces, soft shadows, basic denoiser hook, and hardware capability reporting with CPU fallback)
  - `crates/sculta-core/src/render/passes.rs` (beauty, normal, depth, AO, albedo, metallic/roughness multi-pass outputs)
- **CI:** Deterministic low-resolution CPU rendering smoke fixtures (no GPU required on runners)

### Milestone E — Geometry Details & Mesh Refinement (`sculta-core`)
- **Existing modules:** `crates/sculta-core/src/{mesh,bevel_pro,boolean,curves,deform,primitives,remesh,repair,sdf_blend,edge_split,quad_ring,uv,uv_policy,instancing}.rs`
- **New modules:** `crates/sculta-core/src/lod.rs` (quadric error decimation / LOD chain generation preserving seams and UV boundaries) and `crates/sculta-core/src/modifier_stack.rs` (non-destructive procedural modifier pipeline wired to `op_cache.rs`)
- **Tests:** Watertightness, manifoldness, tangent generation, bevel/seam detail preservation, LOD triangle budget verification

### Milestone F — Native Asset Quality Validation (`sculta-core`, `sculta-cli`, `sculta-mcp`)
- **Existing modules:** `crates/sculta-core/src/invariants.rs`, `crates/sculta-core/src/repair.rs`, `scripts/validate_glb.py`
- **New modules:** `crates/sculta-core/src/qa.rs` (machine-readable `quality-report.json`: non-manifold edges, degenerate triangles, UV validity, normal orientation, missing material/texture refs, polygon budget, file size, export compatibility)
- **CLI / MCP:** `sculta qa` / MCP validation tool emitting structured pass/fail metrics aligned with `CarlosPeterDev/3D_Models/catalog/model.schema.json`

### Milestone G — Production Job Orchestration (`sculta-cli`, `sculta-mcp`, `sculta-server`)
- **Existing modules:** `crates/sculta-cli/src/ledger.rs`, `crates/sculta-server`, `integrations/agent_client.py`
- **Scope:** Job IDs, progress state, cancellation, resumable multi-stage pipelines (generate -> material -> light -> QA -> render -> export -> package), resource telemetry, and safe publishing handoff to `CarlosPeterDev/3D_Models` using scoped GitHub auth without ever writing secrets to source or logs

## Next Step to Execute Milestone A

Open this branch in **GitHub Codespaces** (uses `.devcontainer/devcontainer.json`) or clone `feat/production-engine-foundation` locally with Rust installed, inspect `crates/sculta-core/src/lib.rs`, `scene.rs`, and `render.rs` in full, and begin Milestone A (`material.rs`) with `cargo test -p sculta-core`.
