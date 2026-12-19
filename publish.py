"""Publish allowlisted rules, assets, and build tools after checking for credentials."""
import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import yaml

LOCAL = Path(__file__).resolve().parent
PUBLISH = LOCAL.parent / "publish"
ICONS = ("direct", "ferrari", "front", "happyvless", "proxy", "ssrdog")
FILES = (
    ".gitignore", "README.md", "build.py", "publish.py", "sync.ps1",
    "publish.config.example.json",
    "src/rules-direct.yaml", "src/rules-proxy.yaml", "src/rules-reject.yaml",
    "dist/direct.yaml", "dist/proxy.yaml", "dist/reject-domain.mrs",
    "dist/reject-ip.mrs", "dist/shadowrocket.conf",
    *(f"{folder}/{name}.png" for folder in ("assets/icons", "dist/icons") for name in ICONS),
)
OBSOLETE = "src/main.example.yaml"
PATTERNS = (
    ("access token", rb"\b(?:github_pat_[A-Za-z0-9_]{30,}|gh[pousr]_[A-Za-z0-9]{30,})"),
    ("credential in URL", rb"(?i)\b(?:https?|socks5h?)://[^\s/@:]+:[^\s/@]+@"),
    ("subscription token", rb"(?i)[?&](?:token|auth_key|access_token|api_key)=[A-Za-z0-9%._~-]{6,}"),
    ("credential field", rb'(?im)^\s*(?:-\s*)?["\x27]?(?:uuid|password|auth-key|private-key)["\x27]?\s*:\s*["\x27]?[^\s"\x27#<{}][^\r\n]*'),
    ("node URI", rb"(?i)\b(?:vless|vmess|trojan|ss)://[A-Za-z0-9/+_=-]{8,}"),
)


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if result.returncode:
        raise ValueError(f"Git {args[0]} failed in {repo.name} (exit {result.returncode}).")
    return result.stdout


def private_values():
    config = yaml.safe_load((LOCAL / "src/main.yaml").read_bytes())
    settings = json.loads((LOCAL / "publish.config.json").read_bytes()) if (LOCAL / "publish.config.json").exists() else {}
    values = {settings.get("github_token")}
    for node in config.get("proxies", []):
        for key in ("server", "username", "password", "uuid", "private-key"):
            values.add(node.get(key))
        values.update(node.get("reality-opts", {}).get(key) for key in ("public-key", "short-id"))
    for provider in config.get("proxy-providers", {}).values():
        url = provider.get("url")
        if url:
            values.add(url)
            values.update(value for _, value in parse_qsl(urlsplit(url).query) if len(value) >= 8)
    return {str(v).encode() for v in values if v}


def scan(path, data, secrets):
    for value in secrets:
        pos = data.find(value)
        if pos >= 0:
            line = data.count(b"\n", 0, pos) + 1
            raise ValueError(f"{path}:{line}: matches a private configuration value")
    for label, pattern in PATTERNS:
        match = re.search(pattern, data)
        if match:
            line = data.count(b"\n", 0, match.start()) + 1
            raise ValueError(f"{path}:{line}: {label}")


def check_checkout():
    for repo in (LOCAL, PUBLISH):
        if Path(git(repo, "rev-parse", "--show-toplevel").decode().strip()).resolve() != repo:
            raise ValueError(f"Expected an independent Git checkout at {repo}")
    if LOCAL.name != "local" or git(LOCAL, "remote").strip():
        raise ValueError("The local working repository must have no remotes.")
    if git(PUBLISH, "status", "--porcelain").strip():
        raise ValueError("The publish checkout has pending changes.")
    if git(PUBLISH, "rev-parse", "--abbrev-ref", "HEAD").strip() != b"main":
        raise ValueError("The publish checkout must be on main.")
    if git(PUBLISH, "rev-parse", "HEAD") != git(PUBLISH, "rev-parse", "origin/main"):
        raise ValueError("publish/main differs from origin/main. Review pending commits before publishing.")


def prepare(repo, secrets):
    tracked = set(git(repo, "ls-files", "-z").decode().rstrip("\0").split("\0"))
    if tracked.difference(FILES, (OBSOLETE,)):
        raise ValueError("The publish index contains paths outside the release list.")
    for name in FILES:
        source, target = LOCAL / name, repo / name
        if source.resolve() != source or target.resolve() != target:
            raise ValueError(f"Unexpected redirected path: {name}")
        content = source.read_bytes()
        scan(name, content, secrets)
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(content)
    if OBSOLETE in tracked:
        git(repo, "rm", "--", OBSOLETE)
    git(repo, "add", "--", *FILES)
    for name in FILES:
        scan(name, git(repo, "show", ":" + name), secrets)
    return git(repo, "diff", "--cached", "--name-status").decode()


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--publish", action="store_true")
    parser.add_argument("--message", default="Update public proxy rules")
    args = parser.parse_args()
    check_checkout()
    secrets = private_values()
    print(f"Publish checkout: {PUBLISH}")
    # Preview from the real public baseline. The temporary clone never sees local Git history.
    with tempfile.TemporaryDirectory() as folder:
        preview = Path(folder) / "preview"
        git(PUBLISH, "clone", "--quiet", "--no-local", "--", str(PUBLISH), str(preview))
        changes = prepare(preview, secrets)
        print(f"Checked {len(FILES)} release files. Credential scan passed.")
        print(changes or "No public changes.")
        if args.dry_run or not changes:
            return
        expected_tree = git(preview, "write-tree")
    check_checkout()
    prepare(PUBLISH, secrets)
    if git(PUBLISH, "write-tree") != expected_tree:
        raise ValueError("Release contents changed during preparation. Review the publish checkout.")
    git(PUBLISH, "commit", "-m", args.message)
    git(PUBLISH, "push", "origin", "HEAD:refs/heads/main")
    print("Published.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        raise SystemExit(str(error))

