# Sculta Cloud 3D Generation Platform

This public fork of [wrong-nebula/sculta](https://github.com/wrong-nebula/sculta) preserves the entire upstream pure-Rust Sculta core and adds an **on-demand, cloud-based 3D generation platform for AI agents** powered by GitHub Actions.

## What Was Added

| Path | Purpose |
| --- | --- |
| `cloud/workflows/generate-3d-model.yml` | On-demand GitHub Actions workflow (`workflow_dispatch` + `requests/**/*.json` push trigger). Move to `.github/workflows/generate-3d-model.yml` to activate. |
| `scripts/cloud_generate.py` | Orchestrates Sculta headless CLI export, PBR enrichment, multi-view rendering, validation, and `metadata.json` output. |
| `scripts/enrich_glb_pbr.py` | Pure-CPU procedural PBR texture generator (baseColor, metallicRoughness, normal, AO + `KHR_materials_clearcoat`) embedded directly in GLB. |
| `scripts/validate_glb.py` | Strict binary glTF 2.0 / GLB validator (magic, chunks, bounds, NaN/Inf, materials, textures, GitHub file-size limits). |
| `scripts/tests/test_pipeline.py` | Unit tests for validation, PBR enrichment, and path sanitization. |
| `integrations/agent_client.py` | Zero-dependency Python AI-agent client exposing `generate_3d_model(...)`. |
| `models/cars/premium-electric-sedan/premium-electric-sedan.sculta` | First production asset: Tesla-inspired aerodynamic electric sports sedan in Sculta-Pipe. |
| `requests/cars/premium-electric-sedan.json` | Structured generation request JSON for the electric sports sedan. |
| `docs/architecture.md` | Verified Sculta architecture, cloud pipeline diagram, storage strategy, and real GitHub limits. |
| `docs/generation-guide.md` | Step-by-step cloud activation and generation guide (no local PC required). |
| `docs/agent-integration.md` | AI-agent API contract, `sculta-mcp` stdio clarification, and security model. |

## Dedicated Asset Storage Branch

Generated `.glb` files, `metadata.json`, `validation.json`, and preview PNGs are committed directly to the **`generated-assets`** branch (`[skip ci]`)—never stored permanently in GitHub Actions Artifacts.
