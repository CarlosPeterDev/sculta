#!/usr/bin/env python3
"""Publish a validated Sculta package to a user-configured model repository."""
import base64, json, os, pathlib, re, shutil, subprocess, sys

def run(args, cwd=None, env=None):
    return subprocess.run(args, cwd=cwd, env=env, check=True, text=True, capture_output=True).stdout.strip()

def rel(value, label):
    p = pathlib.PurePosixPath(value)
    if p.is_absolute() or not p.parts or any(x in ("", ".", "..") for x in p.parts):
        raise ValueError(f"Unsafe {label}: {value!r}")
    return pathlib.Path(*p.parts)

def main():
    repo = os.environ.get("MODEL_MARKETPLACE_REPO", "").strip()
    token = os.environ.get("MODEL_MARKETPLACE_TOKEN", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise SystemExit("Set MODEL_MARKETPLACE_REPO to owner/repository.")
    if not token:
        raise SystemExit("MODEL_MARKETPLACE_TOKEN is missing; use a fine-grained token with Contents: Read and write.")
    summary = json.loads(pathlib.Path("out/generation_summary.json").read_text())
    asset = rel(summary["asset_dir"], "asset directory")
    destination = rel(summary["destination"], "destination")
    source = pathlib.Path("out") / asset
    if not source.is_dir() or not (source / "metadata.json").is_file():
        raise SystemExit(f"Generated package is incomplete: {source}")
    auth = subprocess.run(["bash", "-lc", "printf 'x-access-token:%s' \"$TOKEN\" | base64 -w0"], env={**os.environ, "TOKEN": token}, check=True, text=True, capture_output=True).stdout.strip()
    env = {**os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader", "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {auth}"}
    marketplace = pathlib.Path("../marketplace")
    run(["git", "clone", "--depth", "1", f"https://github.com/{repo}.git", str(marketplace)], env=env)
    target = marketplace / asset
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    metadata = json.loads((target / "metadata.json").read_text())
    index_path = marketplace / "catalog/index.json"
    if not index_path.is_file():
        raise SystemExit("Destination repository needs catalog/index.json; initialize it from the 3D_Models structure.")
    index = json.loads(index_path.read_text())
    entry = {"name": metadata["name"], "category": metadata["category"], "subcategory": metadata.get("subcategory"), "path": asset.as_posix(), "format": metadata["format"], "destination": metadata["destination"], "metadata": (asset / "metadata.json").as_posix()}
    preview = metadata.get("preview")
    if not preview:
        preview = next((p for p in ("preview/phone.png", "preview/preview.png", "preview/turntable.png") if (target / p).is_file()), None)
    if preview:
        entry["preview"] = (asset / rel(preview, "preview path")).as_posix()
    if metadata.get("video"):
        entry["video"] = (asset / rel(metadata["video"], "video path")).as_posix()
    models = [m for m in index.get("models", []) if m.get("path") != entry["path"]]
    models.append(entry)
    index["models"] = sorted(models, key=lambda m: (m.get("category", ""), m.get("name", "").lower()))
    index_path.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n")
    run(["git", "config", "user.name", "sculta-creator[bot]"], cwd=marketplace)
    run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], cwd=marketplace)
    run(["git", "add", asset.as_posix(), "catalog/index.json"], cwd=marketplace)
    changed = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=marketplace).returncode != 0
    if changed:
        run(["git", "commit", "-m", f"feat(models): publish {destination.parent.as_posix()}"], cwd=marketplace)
        run(["git", "push", "origin", "HEAD:main"], cwd=marketplace, env=env)
    sha = run(["git", "rev-parse", "HEAD"], cwd=marketplace)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"commit_sha={sha}\ndestination={destination.as_posix()}\ndownload_url=https://raw.githubusercontent.com/{repo}/main/{destination.as_posix()}\n")
    print(f"Published {destination} to {repo} ({sha})")

if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, json.JSONDecodeError, subprocess.CalledProcessError) as exc:
        print(f"::error::Publishing failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
