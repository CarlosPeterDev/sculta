# AI-Agent Integration Guide

## Clarifying Sculta's Built-In MCP Server

The upstream `sculta-mcp` binary (`crates/sculta-mcp`) is a **local stdio JSON-RPC 2.0** MCP server. It is **not** a remote HTTP MCP server out of the box.

For cloud-based AI coding agents without a local machine, this fork provides an **API-based on-demand GitHub Actions integration** instead of requiring an always-running server.

## Tool Contract: `generate_3d_model`

Implemented in `integrations/agent_client.py` (zero external dependencies):

```python
from integrations.agent_client import generate_3d_model

result = generate_3d_model(
    prompt="Create a realistic premium electric sports sedan",
    format="glb",
    quality="high",
    destination="models/cars/premium-electric-sedan/premium-electric-sedan.glb",
    script_path="models/cars/premium-electric-sedan/premium-electric-sedan.sculta",
)
print(result)
```

### Example Return Payload

```json
{
  "status": "success",
  "model_path": "models/cars/premium-electric-sedan/premium-electric-sedan.glb",
  "branch": "generated-assets",
  "run_url": "https://github.com/CarlosPeterDev/sculta/actions/runs/...",
  "download_url": "https://raw.githubusercontent.com/CarlosPeterDev/sculta/generated-assets/models/cars/premium-electric-sedan/premium-electric-sedan.glb",
  "metadata_url": "https://raw.githubusercontent.com/CarlosPeterDev/sculta/generated-assets/models/cars/premium-electric-sedan/metadata.json",
  "validation_url": "https://raw.githubusercontent.com/CarlosPeterDev/sculta/generated-assets/models/cars/premium-electric-sedan/validation.json",
  "validation": { "valid": true, "triangles": 12400, "textures": 36 },
  "warnings": []
}
```

## Authentication & Public Repository Security

- **Never commit tokens or secrets** into this repository, scripts, logs, or docs.
- Create a **Fine-grained Personal Access Token** scoped only to `CarlosPeterDev/sculta` with:
  - `Actions`: Read and write
  - `Contents`: Read (or Read and write if pushing `requests/*.json`)
- Pass it via environment variable `GITHUB_TOKEN`.
- Because this repository is **public**, anyone can *download* generated models, while *triggering* generation requires an authenticated token with write permission—preventing unauthorized compute abuse.
