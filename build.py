#!/usr/bin/env python3
"""Build script for unified Mihomo (Win/Mac/iOS/iPad) and Shadowrocket rules.

Reads human-editable sources from src/:
  - src/main.yaml
  - src/rules-reject.yaml
  - src/rules-direct.yaml
  - src/rules-proxy.yaml

Generates ready-to-subscribe artifacts in dist/:
  - dist/reject-domain.mrs  (binary domain ruleset for Mihomo, iOS 50MB-safe)
  - dist/reject-ip.mrs      (binary ipcidr ruleset for Mihomo, iOS 50MB-safe)
  - dist/direct.yaml
  - dist/proxy.yaml
  - dist/main.yaml
  - dist/icons/             (group icons served with the remote rule files)
  - dist/shadowrocket.conf  (merged Shadowrocket config with [Host], [Rule], etc.)
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent
SRC_DIR = ROOT / "src"
DIST_DIR = ROOT / "dist"
SCRATCH_DIR = ROOT / ".scratch"
IMPORT_SECONDS = 300
DEFAULT_MIHOMO_EXE = r"D:\application\common\Clash Verge\verge-mihomo.exe"
CLASH_VERGE_HOME = Path(
    r"C:\Users\yinzx\AppData\Roaming\io.github.clash-verge-rev.clash-verge-rev"
)

# Shadowrocket-specific bank domains (iOS/iPadOS has no PROCESS-NAME)
SR_BANK_DOMAINS = [
    "wise.com",
    "transferwise.com",
    "wise-static.com",
    "ifastgb.com",
    "ifastgb.co.uk",
    "ifastcorp.com",
    "ifastfinancial.com",
    "starryblu.com",
]

SR_WECHAT_DOMAINS = [
    "weixin.qq.com",
    "wx.qq.com",
    "wechat.com",
    "weixin110.qq.com",
]

SR_STUN_PORTS = [3478, 3479, 5349, 19302, 19303, 19304, 19305, 19306, 19307, 19308, 19309]


def load_publish_config() -> dict:
    cfg_path = ROOT / "publish.config.json"
    if cfg_path.exists():
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    return {}


def parse_classical_payload(yaml_path: Path) -> list[str]:
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "payload" not in data:
        raise ValueError(f"{yaml_path} must contain a top-level 'payload:' list")
    return [str(item).strip() for item in data["payload"] if item]


def split_reject_rules(rules: list[str]) -> tuple[list[str], list[str]]:
    """Split classical reject rules into mrs domain entries and ipcidr entries."""
    domains: list[str] = []
    ipcidrs: list[str] = []
    for entry in rules:
        parts = [p.strip() for p in entry.split(",")]
        rtype = parts[0].upper()
        val = parts[1]
        if rtype == "DOMAIN-SUFFIX":
            domains.append(f"+.{val}")
        elif rtype == "DOMAIN":
            domains.append(val)
        elif rtype in ("IP-CIDR", "IP-CIDR6"):
            ipcidrs.append(val)
        else:
            raise ValueError(f"Unsupported rule type in rules-reject.yaml for .mrs: {entry}")
    return domains, ipcidrs


def compile_mrs(mihomo_exe: str, behavior: str, entries: list[str], out_path: Path) -> None:
    """Compile a list of domain/ipcidr entries into a binary .mrs file via mihomo."""
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as tmp:
        tmp.write("payload:\n")
        for item in entries:
            tmp.write(f"  - '{item}'\n")
        tmp_path = Path(tmp.name)

    try:
        res = subprocess.run(
            [mihomo_exe, "convert-ruleset", behavior, "yaml", str(tmp_path), str(out_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if res.returncode != 0:
            raise RuntimeError(
                f"mihomo convert-ruleset ({behavior}) failed:\n{res.stdout}\n{res.stderr}"
            )
    finally:
        tmp_path.unlink(missing_ok=True)


def build_rule_providers_block(raw_base_url: str, github_token: str) -> dict:
    """Construct the rule-providers dict for dist/main.yaml."""
    base = raw_base_url.rstrip("/")
    use_http = bool(base)
    headers = {"Authorization": [f"token {github_token}"]} if (use_http and github_token) else None

    def make_entry(name: str, behavior: str, fmt: str, filename: str) -> dict:
        entry: dict = {
            "type": "http" if use_http else "file",
            "behavior": behavior,
            "format": fmt,
            "path": f"./{filename}",
            "interval": 86400,
        }
        if use_http:
            entry["url"] = f"{base}/{filename}"
            if headers:
                entry["header"] = headers
        return entry

    return {
        "reject-domain": make_entry("reject-domain", "domain", "mrs", "reject-domain.mrs"),
        "reject-ip": make_entry("reject-ip", "ipcidr", "mrs", "reject-ip.mrs"),
        "direct": make_entry("direct", "classical", "yaml", "direct.yaml"),
        "proxy": make_entry("proxy", "classical", "yaml", "proxy.yaml"),
    }


def render_asset_icons(config_text: str, raw_base_url: str) -> str:
    """Publish referenced icons alongside rule files, or embed them for offline builds."""
    base_url = raw_base_url.rstrip("/")
    icon_path = re.compile(
        r"""(?m)^(?P<key> +icon:[ \t]+)(?P<quote>["']?)"""
        r"(?P<path>assets/icons/[\w-]+\.(?:png|webp))(?P=quote)(?=[ \t]*(?:[ \t]#|$))"
    )

    def render(match: re.Match[str]) -> str:
        asset = ROOT / match["path"]
        data = asset.read_bytes()
        # Match the published extension and MIME type to the image contents.
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            kind = "png"
        elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
            kind = "webp"
        else:
            raise ValueError(f"Unsupported image format for {asset}")
        if base_url:
            target = DIST_DIR / "icons" / asset.with_suffix(f".{kind}").name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(data)
            icon = f"{base_url}/icons/{target.name}"
        else:
            encoded = base64.b64encode(data).decode("ascii")
            icon = f"data:image/{kind};base64,{encoded}"
        return match["key"] + json.dumps(icon, ensure_ascii=False)

    return icon_path.sub(render, config_text)


def render_main_yaml(raw_base_url: str, github_token: str) -> None:
    src_text = (SRC_DIR / "main.yaml").read_text(encoding="utf-8")
    providers_dict = {"rule-providers": build_rule_providers_block(raw_base_url, github_token)}
    providers_yaml = yaml.safe_dump(
        providers_dict, allow_unicode=True, sort_keys=False, default_flow_style=False
    ).rstrip()

    pattern = re.compile(r"(?ms)^rule-providers:\n.*?(?=^rules:\n)")
    if not pattern.search(src_text):
        raise ValueError("Could not find 'rule-providers:' followed by 'rules:' in src/main.yaml")

    out_text = render_asset_icons(pattern.sub(providers_yaml + "\n\n", src_text, count=1), raw_base_url)
    (DIST_DIR / "main.yaml").write_text(out_text, encoding="utf-8", newline="\n")


def validate_mihomo_config(mihomo_exe: str) -> None:
    """Validate dist/main.yaml locally using verge-mihomo -t."""
    tmp_cfg = DIST_DIR / ".validate-local.tmp.yaml"
    rendered_text = (DIST_DIR / "main.yaml").read_text(encoding="utf-8")
    # Ensure local file paths point to dist/
    local_providers = yaml.safe_dump(
        {"rule-providers": build_rule_providers_block("", "")},
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    ).rstrip()
    pattern = re.compile(r"(?ms)^rule-providers:\n.*?(?=^rules:\n)")
    test_text = pattern.sub(local_providers + "\n\n", rendered_text, count=1)
    # Use absolute paths to dist/ for -t validation when -d is CLASH_VERGE_HOME
    for fname in ("reject-domain.mrs", "reject-ip.mrs", "direct.yaml", "proxy.yaml"):
        test_text = test_text.replace(f"./{fname}", str(DIST_DIR / fname).replace("\\", "/"))

    tmp_cfg.write_text(test_text, encoding="utf-8")
    try:
        geodata_dir = str(CLASH_VERGE_HOME) if CLASH_VERGE_HOME.exists() else str(DIST_DIR)
        env = os.environ.copy()
        env["SAFE_PATHS"] = str(DIST_DIR)
        res = subprocess.run(
            [mihomo_exe, "-t", "-d", geodata_dir, "-f", str(tmp_cfg)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        if res.returncode != 0:
            raise RuntimeError(f"Mihomo config validation failed:\n{res.stdout}\n{res.stderr}")
    finally:
        tmp_cfg.unlink(missing_ok=True)


def format_sr_rule(entry: str, action: str) -> str:
    parts = [p.strip() for p in entry.split(",")]
    rtype = parts[0].upper()
    val = parts[1]
    if rtype in ("IP-CIDR", "IP-CIDR6"):
        return f"{rtype},{val},{action},no-resolve"
    return f"{rtype},{val},{action}"


def generate_shadowrocket_conf(
    reject_rules: list[str], direct_rules: list[str], proxy_rules: list[str]
) -> None:
    """Build dist/shadowrocket.conf from the three Mihomo rule sources."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines: list[str] = [
        f"# Shadowrocket Auto-Generated Config ({now_str})",
        f"# Source: {SRC_DIR} (single source of truth)",
        "[General]",
        "hijack-dns = 8.8.8.8:53",
        "ipv6 = false",
        "bypass-system = true",
        "skip-proxy = 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, fe80::/10, fc00::/7, localhost, *.local, *.lan, *.internal, e.crashlytics.com, captive.apple.com, sequoia.apple.com, seed-sequoia.siri.apple.com, *.ls.apple.com",
        "bypass-tun = 10.0.0.0/8,100.64.0.0/10,127.0.0.0/8,169.254.0.0/16,172.16.0.0/12,192.0.0.0/24,192.0.2.0/24,192.88.99.0/24,192.168.0.0/16,198.18.0.0/15,198.51.100.0/24,203.0.113.0/24,233.252.0.0/24,224.0.0.0/4,255.255.255.255/32,::1/128,::ffff:0:0/96,::ffff:0:0:0/96,64:ff9b::/96,64:ff9b:1::/48,100::/64,2001::/32,2001:20::/28,2001:db8::/32,2002::/16,3fff::/20,5f00::/16,fc00::/7,fe80::/10,ff00::/8",
        "dns-server = https://cloudflare-dns.com/dns-query#proxy",
        "fallback-dns-server = https://dns.google/dns-query#proxy",
        "proxy-dns-server = https://dns.alidns.com/dns-query",
        "dns-direct-system = false",
        "dns-fallback-system = false",
        "dns-direct-fallback-proxy = false",
        "close-if-proxy-chain-missing = true",
        "private-ip-answer = false",
        "use-local-host-item-for-proxy = false",
        "udp-policy-not-supported-behaviour = REJECT",
        "block-quic = all-proxy",
        "",
        "[Host]",
        "localhost = 127.0.0.1",
        "dns.alidns.com = 223.5.5.5",
        "doh.pub = 1.12.12.12",
        "cloudflare-dns.com = 1.1.1.1",
        "dns.google = 8.8.8.8",
        "*.cn = server:https://dns.alidns.com/dns-query",
    ]

    # Collect all direct domains for [Host] domestic DoH routing
    seen_host: set[str] = set()
    host_domains: list[str] = []
    for d in SR_BANK_DOMAINS + ["qq.com", "weixin.com"]:
        if d not in seen_host:
            seen_host.add(d)
            host_domains.append(d)
    for entry in direct_rules:
        parts = [p.strip() for p in entry.split(",")]
        if parts[0].upper() in ("DOMAIN-SUFFIX", "DOMAIN"):
            dom = parts[1]
            if dom != "cn" and dom not in seen_host:
                seen_host.add(dom)
                host_domains.append(dom)

    for dom in host_domains:
        lines.append(f"{dom} = server:https://dns.alidns.com/dns-query")
        lines.append(f"*.{dom} = server:https://dns.alidns.com/dns-query")

    lines.extend(["", "[Rule]"])
    lines.append("# 1) 境外 CN-KYC 银行及关联域名直连（置于所有 REJECT 之前，防风控组件被误杀）")
    for dom in SR_BANK_DOMAINS:
        lines.append(f"DOMAIN-SUFFIX,{dom},DIRECT")

    lines.append("# 2) 微信核心域名提前直连（置于 STUN 端口之前，保障微信语音通话）")
    for dom in SR_WECHAT_DOMAINS:
        lines.append(f"DOMAIN-SUFFIX,{dom},DIRECT")

    lines.append("# 3) 防 WebRTC / STUN 侧信道泄露（保护 Safari / 浏览器）")
    for port in SR_STUN_PORTS:
        lines.append(f"DEST-PORT,{port},PROXY")

    lines.append("# 4) DisneyPlus 特例放行（必须在 REJECT 规则集之前）")
    lines.append("DOMAIN-SUFFIX,disneyplus.bn5x.net,PROXY")
    lines.append("DOMAIN-SUFFIX,disneyplus.com.ssl.sc.omtrdc.net,PROXY")

    lines.append("# 5) 去广告拦截（REJECT）")
    seen_reject: set[str] = set()
    for entry in reject_rules:
        formatted = format_sr_rule(entry, "REJECT")
        if formatted not in seen_reject:
            seen_reject.add(formatted)
            lines.append(formatted)

    lines.append("# 6) STUN 域名关键字兜底（置于所有 REJECT 之后、大陆 DIRECT 之前，防误放行含 stun 拼写的广告）")
    lines.append("DOMAIN-KEYWORD,stun,PROXY")

    lines.append("# 7) 大陆公司与国产 AI 主域名直连（DIRECT）")
    wechat_set = set(SR_WECHAT_DOMAINS)
    for entry in direct_rules:
        parts = [p.strip() for p in entry.split(",")]
        if parts[0].upper() == "DOMAIN-SUFFIX" and parts[1] in wechat_set:
            continue
        lines.append(format_sr_rule(entry, "DIRECT"))

    lines.append("# 8) 强制代理规则（PROXY）")
    # Put googleapis.com after REJECT (already after REJECT here) and keep google.cn/.cn order clean
    cn_proxy_entries = []
    other_proxy_entries = []
    for entry in proxy_rules:
        parts = [p.strip() for p in entry.split(",")]
        if parts[1].endswith(".cn"):
            cn_proxy_entries.append(entry)
        else:
            other_proxy_entries.append(entry)

    for entry in other_proxy_entries:
        lines.append(format_sr_rule(entry, "PROXY"))
    for entry in cn_proxy_entries:
        lines.append(format_sr_rule(entry, "PROXY"))

    lines.extend([
        "# 8.5) 大陆常用长尾 .com/.net 域名集兜底（改良版 A：仅引纯域名 DOMAIN-SET，置于所有 REJECT 与 PROXY 之后）",
        "DOMAIN-SET,https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Shadowrocket/China/China_Domain.list,DIRECT",
        "# 9) .cn 域名与国内 IP 兜底",
        "DOMAIN-SUFFIX,cn,DIRECT",
        "GEOIP,CN,DIRECT",
        "FINAL,PROXY",
        "",
        "[URL Rewrite]",
        "'^https?://(www.)?(g|google)\\.cn' 'https://www.google.com' 302",
        "",
        "[MITM]",
        "hostname = *.google.cn",
        "",
    ])

    (DIST_DIR / "shadowrocket.conf").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def export_desensitized_main_example() -> None:
    """Export src/main.example.yaml with node secrets & subscription URLs redacted for safe Git tracking."""
    src_main = SRC_DIR / "main.yaml"
    if not src_main.exists():
        return
    text = src_main.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^(\s*#?\s*server:\s*).+$", r'\1"REDACTED"', text)
    text = re.sub(r"(?m)^(\s*#?\s*port:\s*)\d+\s*$", r"\g<1>10000", text)
    text = re.sub(r"(?m)^(\s*#?\s*username:\s*).+$", r'\1"REDACTED"', text)
    text = re.sub(r"(?m)^(\s*#?\s*password:\s*).+$", r'\1"REDACTED"', text)
    text = re.sub(
        r"(?m)^(\s*#?\s*(?:uuid|public-key|short-id):\s*).+$",
        r'\1"REDACTED"',
        text
    )
    text = re.sub(
        r'(?m)^(\s*#?\s*url:[ \t]+)(?!http://www\.gstatic\.com).+$',
        r'\1"REDACTED_SUBSCRIPTION_URL"',
        text,
    )
    (SRC_DIR / "main.example.yaml").write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    pub_cfg = load_publish_config()
    mihomo_exe = pub_cfg.get("mihomo_exe") or DEFAULT_MIHOMO_EXE
    raw_base_url = pub_cfg.get("raw_base_url", "")
    github_token = pub_cfg.get("github_token", "")

    if not Path(mihomo_exe).exists():
        print(f"ERROR: mihomo executable not found at {mihomo_exe}", file=sys.stderr)
        return 1

    print("[1/5] Loading source rules...")
    reject_rules = parse_classical_payload(SRC_DIR / "rules-reject.yaml")
    direct_rules = parse_classical_payload(SRC_DIR / "rules-direct.yaml")
    proxy_rules = parse_classical_payload(SRC_DIR / "rules-proxy.yaml")

    print(f"[2/5] Splitting and compiling reject rules to .mrs ({len(reject_rules)} rules)...")
    reject_domains, reject_ipcidrs = split_reject_rules(reject_rules)
    compile_mrs(mihomo_exe, "domain", reject_domains, DIST_DIR / "reject-domain.mrs")
    compile_mrs(mihomo_exe, "ipcidr", reject_ipcidrs, DIST_DIR / "reject-ip.mrs")

    print("[3/5] Copying direct.yaml and proxy.yaml to dist/...")
    shutil.copyfile(SRC_DIR / "rules-direct.yaml", DIST_DIR / "direct.yaml")
    shutil.copyfile(SRC_DIR / "rules-proxy.yaml", DIST_DIR / "proxy.yaml")

    print("[4/5] Rendering local dist/main.yaml, exporting desensitized main.example.yaml, and validating...")
    export_desensitized_main_example()
    if (SRC_DIR / "main.yaml").exists():
        render_main_yaml(raw_base_url, github_token)
        validate_mihomo_config(mihomo_exe)

    print("[5/5] Generating dist/shadowrocket.conf...")
    generate_shadowrocket_conf(reject_rules, direct_rules, proxy_rules)

    print("Build completed successfully:")
    for fname in (
        "main.yaml",
        "reject-domain.mrs",
        "reject-ip.mrs",
        "direct.yaml",
        "proxy.yaml",
        "shadowrocket.conf",
    ):
        size_kb = (DIST_DIR / fname).stat().st_size / 1024
        print(f"  - dist/{fname:<20} ({size_kb:.1f} KB)")
    return 0


def windows_import_host(lan_ranges: tuple[ipaddress.IPv4Network, ...]) -> str | None:
    # Interface types are independent of the display language and the VPN's routes.
    script = r"""
foreach ($adapter in [System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
    $kind = $adapter.NetworkInterfaceType.ToString()
    if ($adapter.OperationalStatus -ne 'Up' -or
        $kind -notin @('Wireless80211', 'Ethernet', 'GigabitEthernet', 'FastEthernetT', 'FastEthernetFx')) {
        continue
    }
    $properties = $adapter.GetIPProperties()
    $gateway = $properties.GatewayAddresses | Where-Object {
        $_.Address.AddressFamily -eq 'InterNetwork' -and $_.Address.IPAddressToString -ne '0.0.0.0'
    } | Select-Object -First 1
    if ($null -eq $gateway) { continue }
    foreach ($entry in $properties.UnicastAddresses) {
        if ($entry.Address.AddressFamily -eq 'InterNetwork' -and $entry.DuplicateAddressDetectionState -eq 'Preferred') {
            "$kind $($entry.Address.IPAddressToString)"
        }
    }
}
"""
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        check=True,
        timeout=5,
    )
    candidates = set()
    wifi = set()
    for line in result.stdout.decode("ascii", errors="replace").splitlines():
        kind, _, value = line.strip().partition(" ")
        try:
            address = ipaddress.IPv4Address(value)
        except ipaddress.AddressValueError:
            continue
        if any(address in network for network in lan_ranges):
            candidates.add(value)
            if kind == "Wireless80211":
                wifi.add(value)
    preferred = wifi or candidates
    return next(iter(preferred)) if len(preferred) == 1 else None


def find_import_host() -> str:
    lan_ranges = tuple(
        ipaddress.IPv4Network(cidr)
        for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    )

    if sys.platform == "win32":
        try:
            host = windows_import_host(lan_ranges)
        except (OSError, subprocess.SubprocessError):
            pass
        else:
            if host is not None:
                return host
            raise OSError("Could not select the LAN address. Use --import-host with your Wi-Fi or Ethernet IPv4 address.")

    # UDP connect selects the outbound interface without sending a packet.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 80))
            address = ipaddress.IPv4Address(probe.getsockname()[0])
            if any(address in network for network in lan_ranges):
                return str(address)
    except OSError:
        pass

    addresses = {
        ipaddress.IPv4Address(info[4][0])
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM)
    }
    candidates = [address for address in addresses if any(address in network for network in lan_ranges)]
    if len(candidates) == 1:
        return str(candidates[0])
    raise OSError("Could not select the LAN address. Use --import-host with your Wi-Fi or Ethernet IPv4 address.")


def serve_import_profiles(host: str, make_qr) -> None:
    token = secrets.token_urlsafe(16)
    check_path = "/"
    profiles = {
        f"/{token}/main.yaml": ("main.yaml", "application/yaml", "mihomo-import.png"),
        f"/{token}/shadowrocket.conf": ("shadowrocket.conf", "text/plain; charset=utf-8", "shadowrocket-import.png"),
    }
    downloads = {
        route: (name, content_type, (DIST_DIR / name).read_bytes())
        for route, (name, content_type, _) in profiles.items()
    }

    class ImportHandler(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, format, *args):
            pass

        def do_GET(self):
            self.send_profile(include_body=True)

        def do_HEAD(self):
            self.send_profile(include_body=False)

        def send_profile(self, *, include_body: bool) -> None:
            path = self.path.split("?", 1)[0]
            if path == check_path:
                name = ""
                content_type = "text/plain; charset=utf-8"
                data = b"QR import server is reachable. Use the full download link shown on the computer.\n"
            else:
                profile = downloads.get(path)
                if profile is None:
                    self.send_error(404)
                    return
                name, content_type, data = profile
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            if name:
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("Content-Length", str(len(data)))
            cache_control = "private, max-age=31536000, immutable" if content_type.startswith("image/") else "no-store"
            self.send_header("Cache-Control", cache_control)
            self.end_headers()
            if include_body:
                self.wfile.write(data)
                print(f"  HTTP 200: {name or content_type}", flush=True)

    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    with ThreadingHTTPServer((host, 0), ImportHandler) as server:
        base_url = f"http://{host}:{server.server_port}"

        # Native Clash Mi loads group icons over HTTP. Serve the exact image
        # bytes embedded by the build, keeping the on-disk profile portable.
        def register_icon(match: re.Match[bytes]) -> bytes:
            kind = match["kind"].decode("ascii")
            data = base64.b64decode(match["data"], validate=True)
            digest = hashlib.sha256(data).hexdigest()
            route = f"/icons/{digest}.{kind}"
            downloads[route] = ("", f"image/{kind}", data)
            return match["key"] + f'"{base_url}{route}"'.encode("ascii")

        for route, (name, _, filename) in profiles.items():
            if name == "main.yaml":
                _, content_type, profile = downloads[route]
                profile = re.sub(
                    rb'(?m)^(?P<key> +icon:[ \t]+)"data:image/(?P<kind>png|webp);base64,(?P<data>[A-Za-z0-9+/=]+)"',
                    register_icon,
                    profile,
                )
                downloads[route] = (name, content_type, profile)
            url = base_url + route
            target = SCRATCH_DIR / filename
            with tempfile.NamedTemporaryFile(dir=SCRATCH_DIR, suffix=".tmp", delete=False) as image:
                pending = Path(image.name)
            try:
                make_qr(url).save(pending, format="PNG")
                pending.replace(target)
            finally:
                pending.unlink(missing_ok=True)
            print(f"  - {target}\n    Download {name}: {url}")

        if sys.platform == "win32":
            try:
                os.startfile(SCRATCH_DIR)
            except OSError:
                print(f"Open this folder to view the QR codes: {SCRATCH_DIR}")

        print(
            f"Check in your phone's browser: {base_url}{check_path}\n"
            f"Import server closes in {IMPORT_SECONDS // 60} minutes. "
            "Press Ctrl+C when done.",
            flush=True,
        )
        deadline = time.monotonic() + IMPORT_SECONDS
        try:
            while (remaining := deadline - time.monotonic()) > 0:
                server.timeout = min(remaining, 1)
                server.handle_request()
        except KeyboardInterrupt:
            pass
    print("Import server closed.")


def cli() -> int:
    parser = argparse.ArgumentParser(description="Build the proxy profiles and rule files.")
    parser.add_argument("--import-qr", action="store_true", help="Build and serve temporary LAN import QR codes.")
    parser.add_argument("--import-host", type=ipaddress.IPv4Address, help="IPv4 address of the LAN interface to serve.")
    args = parser.parse_args()
    if not args.import_qr:
        if args.import_host is not None:
            parser.error("--import-host requires --import-qr")
        return main()

    if args.import_host is not None and (not args.import_host.is_private or args.import_host.is_unspecified):
        parser.error("--import-host must be a local IPv4 address")
    if not (SRC_DIR / "main.yaml").is_file():
        parser.error("src/main.yaml is required to build the Mihomo import profile")
    try:
        import qrcode
        from qrcode.image.pil import PilImage
    except ImportError:
        parser.error('QR import requires Pillow and qrcode. Run python -m pip install "qrcode[pil]".')

    try:
        host = str(args.import_host) if args.import_host is not None else find_import_host()
    except OSError as exc:
        parser.error(str(exc))

    result = main()
    if result:
        return result
    try:
        serve_import_profiles(host, lambda url: qrcode.make(url, box_size=14, image_factory=PilImage))
    except OSError as exc:
        print(f"Import QR failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
