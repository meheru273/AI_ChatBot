"""From a fresh clone to a running cluster, in one command.

    uv run --no-project python deploy/up.py     # create or update
    kind delete cluster --name banchan          # remove everything

Needs docker, kind, kubectl and helm, and a .env with GROQ_API_KEY and
JINA_API_KEY. Safe to repeat: every step updates what is already there.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLUSTER = "banchan"
# Always named, so this can never touch another cluster you are logged in to.
CONTEXT = f"kind-{CLUSTER}"
KUBECTL = ["kubectl", "--context", CONTEXT]
HELM = ["helm", "--kube-context", CONTEXT]
TARGETS = {"app": "banchan-app", "migrate": "banchan-migrate"}
TARGETS["seed-menu"] = "banchan-seed-menu"
INSTALL = {
    "docker": "https://docs.docker.com/desktop",
    "kind": "winget install Kubernetes.kind  (or brew install kind)",
    "kubectl": "comes with Docker Desktop",
    "helm": "winget install Helm.Helm  (or brew install helm)",
}


def run(*args: str, **kwargs) -> subprocess.CompletedProcess:
    result = subprocess.run(args, cwd=ROOT, **kwargs)
    if result.returncode:
        sys.exit(f"\n{' '.join(args[:4])} ... failed. See docs/runbooks.md.")
    return result


def check_tools() -> None:
    missing = [f"{t}: {how}" for t, how in INSTALL.items() if not shutil.which(t)]
    if missing:
        sys.exit("Install first:\n  " + "\n  ".join(missing))


def create_cluster() -> None:
    existing = run("kind", "get", "clusters", capture_output=True, text=True).stdout
    if CLUSTER not in existing.split():
        run("kind", "create", "cluster", "--config", "deploy/kind.yaml", "--wait", "2m")


def build_images(tag: str) -> None:
    for target, name in TARGETS.items():
        image = f"{name}:{tag}"
        print(f"building {image}", flush=True)
        run("docker", "build", "-q", "-f", "deploy/Dockerfile", "--target", target,
            "-t", image, ".")  # fmt: skip
        run("kind", "load", "docker-image", image, "--name", CLUSTER)


def current_secret() -> dict[str, str]:
    found = subprocess.run(
        [*KUBECTL, "get", "secret", "banchan-secrets", "-o", "json"],
        capture_output=True,
        text=True,
    )
    data = json.loads(found.stdout).get("data", {}) if found.returncode == 0 else {}
    return {k: base64.b64decode(v).decode() for k, v in data.items()}


def dotenv() -> dict[str, str]:
    """The environment wins over .env, so CI can pass its own values."""
    path = ROOT / ".env"
    lines = path.read_text("utf-8").splitlines() if path.exists() else []
    pairs = (line.split("=", 1) for line in lines if "=" in line and line[0] != "#")
    values = {k.strip(): v.strip().strip("\"'") for k, v in pairs}
    return {**values, **os.environ}


def apply_secret() -> None:
    env = dotenv()
    keys = {name: env.get(name, "") for name in ("GROQ_API_KEY", "JINA_API_KEY")}
    if not all(keys.values()):
        sys.exit("Set GROQ_API_KEY and JINA_API_KEY in .env (see .env.example).")
    # Keep the signing key across runs, or everyone would be signed out.
    keys["JWT_SECRET"] = (
        env.get("JWT_SECRET")
        or current_secret().get("JWT_SECRET")
        or secrets.token_hex(32)
    )
    manifest = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": "banchan-secrets"},
        "stringData": keys,
    }
    # Through stdin: arguments are visible to every process on the machine.
    run(*KUBECTL, "apply", "-f", "-", input=json.dumps(manifest), text=True)


def main() -> None:
    check_tools()
    # A new tag each time, so a rebuilt image is always a new rollout, and
    # `helm rollback` really goes back to the old code.
    tag = time.strftime("%Y%m%d-%H%M%S")
    create_cluster()
    build_images(tag)
    apply_secret()
    print("starting the data services (the first run downloads their images)")
    run(*HELM, "upgrade", "--install", "data", "deploy/data", "--wait",
        "--timeout", "15m")  # fmt: skip
    print("setting up and starting the platform")
    run(*HELM, "upgrade", "--install", "banchan", "deploy/banchan", "--set",
        f"image.tag={tag}", "--wait", "--timeout", "10m")  # fmt: skip
    run(*KUBECTL, "get", "pods")
    print("\nReady: http://localhost:8001/health")


if __name__ == "__main__":
    main()
