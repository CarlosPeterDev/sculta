# Sculta

<p align="center">
  <strong>Agent-native 3D creation, validation and cloud publishing.</strong><br/>
  Describe a real object, let an AI agent build it with Sculta, inspect the geometry, render previews, and publish the finished model to a repository you control.
</p>

<p align="center">
  <a href="https://github.com/CarlosPeterDev/sculta/actions/workflows/ci.yml"><img src="https://github.com/CarlosPeterDev/sculta/actions/workflows/ci.yml/badge.svg" alt="CI"/></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-7ae08c" alt="MIT License"/></a>
  <a href="https://www.npmjs.com/package/sculta-3d"><img src="https://img.shields.io/npm/v/sculta-3d?color=7ae08c&label=npm" alt="npm version"/></a>
</p>

<p align="center">
  <img src="assets/readme_quad_views.png" alt="Sculta-generated CAD model shown from four angles" width="100%"/>
</p>

## What is Sculta?

Sculta is a lightweight, headless 3D modeling engine designed to work with AI agents. Agents create models using the Sculta-Pipe language and MCP tools; Sculta builds geometry, checks modeling invariants, exports 3D files and renders previews. The core workflow does not require Blender or a GPU.

**This repository is the creator/engine.** Generated model packages belong in a separate model repository (for example, your own 3D_Models repository). Forking Sculta does not require forking the original marketplace.

## How the platform works

```mermaid
flowchart TD
    A["You describe a model"] --> B["AI agent"]
    B <-->|"MCP tools"| C["Your Sculta fork / engine"]
    C --> D["Build geometry"]
    D --> E["Validate mesh + invariants"]
    E --> F["Render preview + turntable"]
    F --> G["GitHub Actions artifact"]
    G --> H{"Marketplace configured?"}
    H -->|Yes| I["Your model repository"]
    H -->|No| J["Download artifact from Actions"]
```

## Choose how to use it

| Mode | What you need | Where files go |
|---|---|---|
| Local / desktop | Sculta CLI or npm package; optional MCP client | Your local project |
| Agent in a cloud VM | Sculta CLI/MCP installed in that VM | VM workspace or attached storage |
| GitHub cloud generation | A Sculta fork with Actions enabled | Actions artifact; optionally your model repository |
| Browse the public collection | Open the public [3D Models repository](https://github.com/CarlosPeterDev/3D_Models) | Download from that repository |

> **Important:** The MCP server is a separate interactive integration that your AI agent connects to locally or on a host you control. GitHub Actions is an on-demand build runner: it does not host the agent or provide an always-on MCP endpoint. For a persistent remote Sculta HTTP service, deploy `sculta-server` on infrastructure you control; see [cloud/server deployment](docs/how-to/deploy-http-server.md).

## Quick start

With Node.js 18+, run without a global install:

```bash
npx -y sculta-3d eval --out flange.glb --render flange.png <<'EOF'
flange = box(4, 2, 0.4)
  | mat("steel", color=(0.55, 0.68, 0.85), metallic=0.9)
  | cut(cyl(0.5, 1))
EOF
```

Native build (Rust 1.82+):

```bash
cargo build --release
```

Connect an MCP client:

```json
{
  "mcpServers": {
    "sculta": {
      "command": "npx",
      "args": ["-y", "-p", "sculta-3d", "sculta-mcp", "--root", "/path/to/project"]
    }
  }
}
```

The `--root` option confines agent file operations to the chosen project directory. Read [Connect AI agents](docs/how-to/connect-ai-agents.md) for Claude Code, Cursor, Codex and other MCP clients.

## What's new in this creator fork

- **Request-driven generation:** add one JSON request under `requests/` and push it to `main`; the request workflow detects that changed file and runs the pipeline.
- **Manual generation:** use **Actions → Generate 3D Model (On-Demand) → Run workflow** to select a prompt, format, quality preset, output path, an existing Sculta-Pipe source file in the repository, and optional metadata. The workflow executes the source file; it does not ask an AI model to invent the geometry from the prompt.
- **Validation before publishing:** generated packages pass the pipeline's validation before they can be published.
- **Visual output:** the generation pipeline creates previews and a turntable video when supported by the model pipeline.
- **Auditable artifacts:** every successful generation uploads the model package and generation summary to the Actions run, even when marketplace publishing has not been configured.
- **Separate creator and marketplace:** engine code stays in Sculta; finished packages are copied to a separate repository.
- **Fork-safe publishing:** the destination is configurable. Each fork uses its own `MODEL_MARKETPLACE_REPO` variable and `MODEL_MARKETPLACE_TOKEN` secret.

## Fork Sculta: set it up once

1. **Fork this repository.** You only need to fork Sculta. Do not fork the original `3D_Models` repository unless you specifically want to contribute to that public collection.
2. **Create your own model repository.** Start from the [3D_Models structure](https://github.com/CarlosPeterDev/3D_Models) so it contains `catalog/index.json` and the model folder layout. Example: `yourname/3D_Models`.
3. **Enable GitHub Actions** in your Sculta fork (Settings → Actions → General).
4. **Add a repository variable.** In Settings → Secrets and variables → Actions → Variables, create `MODEL_MARKETPLACE_REPO` with value `YOUR_USERNAME/YOUR_MODEL_REPOSITORY` (owner/repository, not a URL).
5. **Add a fine-grained token.** Restrict it to only your model repository and grant **Contents: Read and write**. Save it under Settings → Secrets and variables → Actions → Secrets as `MODEL_MARKETPLACE_TOKEN`. Never put the token in a request JSON, README or source file.
6. **Run a test.** Use Actions → Generate 3D Model (On-Demand), or add one request JSON under `requests/` and push it to `main`. Inspect the workflow artifact and publication result.

### Fork setup diagram

```mermaid
flowchart LR
    A["Fork Sculta"] --> B["Create your model repo"]
    B --> C["Set MODEL_MARKETPLACE_REPO"]
    C --> D["Add MODEL_MARKETPLACE_TOKEN secret"]
    D --> E["Connect AI agent via MCP"]
    E --> F["Generate + validate + render"]
    F --> G["Publish to your model repo"]
```

**No marketplace configured?** Generation still runs and the package is available as a downloadable GitHub Actions artifact. Publishing is skipped until the destination variable is configured. If the destination is configured but the token is missing or lacks permission, publishing fails with an actionable error.

### Request-driven generation

First have your AI agent create and verify a Sculta-Pipe source file in your fork (for example, `models/electronics/phones/my-phone/my-phone.sculta`). Then add a JSON file under `requests/` that points to that committed source file. Commit the source file and exactly one changed request JSON together, and push to `main`. The workflow detects the request JSON, builds the native Sculta CLI, executes the referenced source file, renders and validates the result, uploads an artifact, and optionally publishes it. It does not call an external AI model: the AI agent is responsible for writing the Sculta-Pipe source.

Example request shape (check the generator for the exact accepted schema):

```json
{
  "prompt": "A realistic handheld smartphone with a metal frame, glass display, camera lenses, buttons and USB-C port",
  "format": "glb",
  "quality": "high",
  "destination": "models/electronics/phones/my-phone/my-phone.glb",
  "script_path": "models/electronics/phones/my-phone/my-phone.sculta",
  "metadata": {
    "category": "electronics",
    "subcategory": "smartphones",
    "description": "A detailed smartphone model"
  }
}
```

Do not put secrets or private data in request files. The `script_path` must point to a real file committed in the same repository; otherwise generation fails. The example path is illustrative, not a pre-created file.

## Local command line

```bash
sculta spec
sculta eval --out part.glb part.sculta
sculta render --out part.png part.sculta
sculta draw --out part.svg part.sculta
sculta lint part.sculta
sculta inspect part.glb
sculta convert part.glb -o part.step,part.3mf
```

If a script contains several parts, add `--scene` to export them together.

## JavaScript / WebAssembly

```bash
npm install sculta-3d
```

```js
import { exportMesh, renderPng } from "sculta-3d";

const code = "plate = box(4, 2, 0.4) | cut(cyl(0.5, 1))";
const glb = await exportMesh(code, "glb");
const png = await renderPng(code, 512);
```

Sculta also supports HTTP deployment and server-side evaluation. See [HTTP, Docker and cloud deployment](docs/how-to/deploy-http-server.md).

## Formats

| Use | Formats |
|---|---|
| Web, games and AR | `.glb`, `.gltf`, `.usda`, `.usdz`, `.x3d`, `.wrl` |
| 3D printing and meshes | `.3mf`, `.stl`, `.obj`, `.ply`, `.off`, `.amf` |
| CAD and 2D | `.step`, `.dxf`, `.svg` |
| 3D editors and voxels | `.dae`, `.vox`, `.fbx`, `.blend` |

Writing FBX and reading/writing BLEND require Blender. Reading STEP requires the separate `sculta-cad` tool. See the [complete format reference](docs/reference/language-and-formats.md#export-and-import-formats).

## Documentation

- [Build your first part](docs/tutorials/first-part.md)
- [Connect AI agents](docs/how-to/connect-ai-agents.md)
- [Units and mesh processing](docs/how-to/units-and-mesh-processing.md)
- [Deploy HTTP server / cloud worker](docs/how-to/deploy-http-server.md)
- [CLI reference](docs/reference/cli.md) · [API reference](docs/reference/apis.md)
- [Language and formats](docs/reference/language-and-formats.md)
- [Architecture](docs/explanation/architecture.md) · [Benchmarks](docs/BENCHMARKS.md)
- [Fork and marketplace setup](docs/FORK_SETUP.md)

## CI and security

CI runs Rust lint/tests, WASM/npm smoke tests, local-path checks, STEP verification and cloud-generation pipeline tests. Publishing workflows use read-only permissions on the Sculta repository; cross-repository writes require a fine-grained token scoped to your model repository.

Review every workflow before enabling it in a fork. Never use a broad classic token when a fine-grained token limited to the destination repository is sufficient.

## Contributing

Open an issue with a reproducible example, expected behavior and actual behavior. See [CONTRIBUTING.md](CONTRIBUTING.md) and [ROADMAP.md](ROADMAP.md).

## License

[MIT](LICENSE)
