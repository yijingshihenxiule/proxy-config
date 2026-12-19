# Mihomo 与 Shadowrocket 分流规则

从同一组直连、代理和拦截规则构建 Mihomo 规则集与 Shadowrocket 配置。节点凭据和订阅地址由个人主配置管理，发布脚本只同步允许公开的文件。

## 规则与产物

| 来源 | 构建产物 | 用途 |
| --- | --- | --- |
| `src/rules-direct.yaml`、`src/rules-proxy.yaml` | `dist/direct.yaml`、`dist/proxy.yaml` | 指定直连或代理的域名和 IP |
| `src/rules-reject.yaml` | `dist/reject-domain.mrs`、`dist/reject-ip.mrs` | 分别按域名和 IP 拦截广告及追踪请求 |
| `src/main.yaml` | `dist/main.yaml` | 生成供 FlClash、Clash Verge Rev、Clash Mi 等 Mihomo 客户端导入的个人配置 |
| 三份分流规则 | `dist/shadowrocket.conf` | 供 Shadowrocket 导入或订阅，节点在客户端单独配置 |

Shadowrocket 配置包含国内域名的 DNS 分流、银行域名直连、STUN 代理防泄露规则和 `.cn` 直连兜底。Mihomo 配置同样内置银行域名直连兜底与移动端 STUN 代理防泄露规则，并将桌面浏览器（Chrome / Edge / Safari）的 UDP 全部拒绝以迫使 QUIC 回退到 TCP 并阻断 WebRTC UDP 通道；Shadowrocket 通过 `udp-policy-not-supported-behaviour` 处理代理节点不支持 UDP 的情况。

## 构建

准备 Python、PyYAML、Mihomo 可执行文件和个人主配置 `src/main.yaml`。主配置由使用者提供，发布仓库不包含该文件。

```shell
python -m pip install PyYAML
python build.py
```

构建脚本编译 MRS 规则集，生成客户端配置，并使用 Mihomo 校验主配置。默认从 `PATH` 查找 `mihomo` 或 `verge-mihomo`。需要指定可执行文件或远程规则来源时，在本地工作目录创建或编辑 `publish.config.json`（该文件仅由本地仓库管理，不随发布脚本上传），按需填写以下字段。

| 字段 | 用途 |
| --- | --- |
| `mihomo_exe` | 指定 Mihomo 可执行文件 |
| `raw_base_url` | 已发布的 `dist` 文件的基础 URL。留空时使用文件型规则集并内嵌图标 |
| `github_token` | 读取私有 GitHub 规则集所需的令牌，仅需目标仓库的 Contents 只读权限 |

启用远程规则后，Mihomo 客户端按更新间隔拉取规则集。策略组图标由客户端单独请求，图标地址需要支持匿名读取。修改个人主配置后，重新构建并导入 `dist/main.yaml`。

## 发布

发布脚本要求两个平级的 Git 工作目录。工作仓库名为 `local`，不配置远程。发布仓库名为 `publish`，从目标仓库独立克隆，使用 `main` 分支和 `origin` 远程。在工作仓库执行以下命令。

```powershell
.\sync.ps1 -DryRun
.\sync.ps1 -Publish -Message "更新分流规则"
```

预演会构建产物，在临时克隆中检查文件清单和凭据，并列出拟提交的变更。`-Publish` 执行检查后提交并推送。个人主配置、生成的 Mihomo 主配置和发布凭据均不在清单内。

## 局域网扫码导入

手机和电脑连接同一可信局域网后，执行以下命令。

```shell
python -m pip install "qrcode[pil]"
python build.py --import-qr
```

Clash Mi 扫描 Mihomo 二维码，Shadowrocket 使用系统相机扫描对应二维码，再导入下载的配置。临时下载服务运行五分钟，可用 `Ctrl+C` 提前结束。多网卡环境可用 `--import-host` 指定手机能访问的局域网 IPv4 地址。
