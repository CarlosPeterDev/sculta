# Fork setup: your own Sculta creator and model repository

This guide configures a Sculta fork to generate models in GitHub Actions and publish finished packages into a repository you control.

## The two-repository layout

- **Sculta fork:** engine, scripts, AI-agent/MCP integration, CI and generation workflows.
- **Your model repository:** finished GLB/GLTF/CAD files, previews, turntable videos, metadata and catalog index.

You only need to fork Sculta. You do not need to fork the original public model repository. Create a new repository using its folder/catalog structure, or copy the starter structure from the public [3D_Models repository](https://github.com/CarlosPeterDev/3D_Models).

## One-time configuration

1. Fork Sculta to your GitHub account.
2. Create a separate model repository. It must contain `catalog/index.json` with a JSON object that has a `models` array. Keep the folder structure used by the generator.
3. In your Sculta fork, open **Settings → Actions → General** and enable Actions for the repository.
4. Open **Settings → Secrets and variables → Actions → Variables** and add:
   - Name: `MODEL_MARKETPLACE_REPO`
   - Value: `YOUR_USERNAME/YOUR_MODEL_REPOSITORY` (owner/repository, no URL)
5. Create a fine-grained GitHub token with access to only the model repository and **Contents: Read and write**. Add it under **Settings → Secrets and variables → Actions → Secrets**:
   - Name: `MODEL_MARKETPLACE_TOKEN`
   - Value: your token (never commit it).
6. Keep the model repository's default branch named `main`, because the publisher pushes to `main`.
7. Before running the manual workflow, commit a valid Sculta-Pipe source file to your fork. In **Actions → Generate 3D Model (On-Demand)**, set `script_path` to that existing file. The workflow executes the source; the prompt is descriptive metadata and does not invoke an external AI generator. The model and summary are uploaded as an artifact. If publishing settings are valid, the workflow also updates the catalog and pushes the package to your model repository.

## What happens without publishing configuration?

Generation, validation and artifact upload still work. Publishing is skipped if `MODEL_MARKETPLACE_REPO` is not configured. If a destination is configured but the token is missing or lacks permission, publishing fails with an actionable error; generated artifacts remain available in the workflow run.

## Request-driven cloud generation

For automatic generation on push, your AI agent should first write and validate a `.sculta` source file in the fork. Commit that source file together with exactly one JSON request under `requests/`; the request's `script_path` must point to the committed source. Push the commit to `main`. The request workflow runs the source, validates and renders the output, then uploads an artifact and optionally publishes it. It does not itself call an AI model to create the source.

## Connect your AI agent

For local MCP use, follow [Connect AI agents](how-to/connect-ai-agents.md). For a persistent online agent, deploy an MCP/HTTP service on infrastructure you control; GitHub Actions runs jobs on demand and is not an always-on MCP host.

## Security

- Use a fine-grained token limited to the single model repository.
- Grant only **Contents: Read and write**.
- Store the token only as an Actions secret.
- Do not expose the token to untrusted pull-request workflows.
- Review workflow changes before enabling them in a fork.
