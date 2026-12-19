"""Publish allowlisted rules, assets, and build tools after checking for credentials."""
import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qsl, urlsplit
from urllib.request import Request, urlopen

import yaml

LOCAL = Path(__file__).resolve().parent
PUBLISH = LOCAL.parent / "publish"
BASE_FILES = (
    ".gitignore", "README.md", "build.py", "publish.py", "sync.ps1",
    "src/rules-direct.yaml", "src/rules-proxy.yaml", "src/rules-reject.yaml",
    "dist/direct.yaml", "dist/proxy.yaml", "dist/reject-domain.mrs",
    "dist/reject-ip.mrs", "dist/shadowrocket.conf",
)
OBSOLETE = ("src/main.example.yaml", "publish.config.example.json")
BINARY_SUFFIXES = (".mrs", ".png", ".webp")
MIN_SECRET_LEN = 8
PATTERNS = (
    ("access token", rb"\b(?:github_pat_[A-Za-z0-9_]{30,}|gh[pousr]_[A-Za-z0-9]{30,})"),
    ("credential in URL", rb"(?i)\b(?:https?|socks5h?)://[^\s/@:]+:[^\s/@]+@"),
    ("subscription token", rb"(?i)[?&](?:token|auth_key|access_token|api_key)=[A-Za-z0-9%._~-]{6,}"),
    ("credential field", rb'(?im)^\s*(?:-\s*)?["\x27]?(?:uuid|password|auth-key|private-key)["\x27]?\s*:\s*["\x27]?[^\s"\x27#<{}][^\r\n]*'),
    ("node URI", rb"(?i)\b(?:vless|vmess|trojan|ss)://[A-Za-z0-9/+_=-]{8,}"),
)


def release_files():
    icon_dir = LOCAL / "assets/icons"
    icons = sorted(
        p.name
        for p in icon_dir.iterdir()
        if p.is_file() and p.suffix.lower() in (".png", ".webp")
    ) if icon_dir.is_dir() else []
    icon_paths = [
        f"{folder}/{name}"
        for folder in ("assets/icons", "dist/icons")
        for name in icons
        if (LOCAL / folder / name).is_file()
    ]
    return (*BASE_FILES, *icon_paths)


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if result.returncode:
        raise ValueError(f"Git {args[0]} failed in {repo.name} (exit {result.returncode}).")
    return result.stdout


def load_settings():
    cfg_path = LOCAL / "publish.config.json"
    return json.loads(cfg_path.read_bytes()) if cfg_path.exists() else {}


def private_values(settings):
    config = yaml.safe_load((LOCAL / "src/main.yaml").read_bytes())
    values = {settings.get("github_token")}
    for node in config.get("proxies", []):
        for key in ("server", "username", "password", "uuid", "private-key"):
            values.add(node.get(key))
        values.update(node.get("reality-opts", {}).get(key) for key in ("public-key", "short-id"))
    for provider in config.get("proxy-providers", {}).values():
        url = provider.get("url")
        if url:
            values.add(url)
            values.update(value for _, value in parse_qsl(urlsplit(url).query) if len(value) >= MIN_SECRET_LEN)
    return {text.encode() for v in values if v and len(text := str(v)) >= MIN_SECRET_LEN}


def scan(path, data, secrets):
    if Path(path).suffix.lower() in BINARY_SUFFIXES:
        return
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


def prepare(repo, files, secrets):
    tracked = set(git(repo, "ls-files", "-z").decode().rstrip("\0").split("\0")) - {""}
    file_set = set(files)
    removable = {
        path for path in tracked - file_set
        if path in OBSOLETE or path.startswith(("assets/icons/", "dist/icons/"))
    }
    unexpected = tracked - file_set - removable
    if unexpected:
        raise ValueError(f"The publish index contains paths outside the release list: {sorted(unexpected)}")
    for name in files:
        source, target = LOCAL / name, repo / name
        if source.resolve() != source or target.resolve() != target:
            raise ValueError(f"Unexpected redirected path: {name}")
        content = source.read_bytes()
        scan(name, content, secrets)
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(content)
    if removable:
        git(repo, "rm", "--", *sorted(removable))
    git(repo, "add", "--", *files)
    for name in files:
        scan(name, git(repo, "show", ":" + name), secrets)
    return git(repo, "diff", "--cached", "--name-status").decode()


def purge_jsdelivr(settings, changes):
    raw_base = (settings.get("raw_base_url") or "").rstrip("/")
    parsed = urlsplit(raw_base)
    if parsed.hostname != "cdn.jsdelivr.net" or not parsed.path.endswith("/dist"):
        return
    purge_base = f"https://purge.jsdelivr.net{parsed.path}"
    for line in changes.splitlines():
        parts = line.split("\t")
        rel_path = parts[-1].strip()
        if not rel_path.startswith("dist/"):
            continue
        sub = rel_path[len("dist/"):]
        purge_url = f"{purge_base}/{sub}"
        try:
            req = Request(purge_url, headers={"User-Agent": "proxy-config-publish/1.0"})
            with urlopen(req, timeout=10) as resp:
                print(f"Purged jsDelivr cache ({resp.status}): {sub}")
        except (URLError, OSError) as exc:
            print(f"Warning: jsDelivr purge skipped for {sub} ({exc})")


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--publish", action="store_true")
    parser.add_argument("--message", default="Update public proxy rules")
    args = parser.parse_args()
    check_checkout()
    settings = load_settings()
    secrets = private_values(settings)
    files = release_files()
    print(f"Publish checkout: {PUBLISH}")
    # Preview from the real public baseline. The temporary clone never sees local Git history.
    with tempfile.TemporaryDirectory() as folder:
        preview = Path(folder) / "preview"
        git(PUBLISH, "clone", "--quiet", "--no-local", "--", str(PUBLISH), str(preview))
        changes = prepare(preview, files, secrets)
        print(f"Checked {len(files)} release files. Credential scan passed.")
        print(changes or "No public changes.")
        if args.dry_run or not changes:
            return
        expected_tree = git(preview, "write-tree")
    check_checkout()
    prepare(PUBLISH, files, secrets)
    if git(PUBLISH, "write-tree") != expected_tree:
        raise ValueError("Release contents changed during preparation. Review the publish checkout.")
    git(PUBLISH, "commit", "-m", args.message)
    git(PUBLISH, "push", "origin", "HEAD:refs/heads/main")
    print("Published.")
    purge_jsdelivr(settings, changes)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        raise SystemExit(str(error))
