# 跨平台代理规则统一管理仓库（桌面 Mihomo + 苹果端 Shadowrocket）

> [!TIP]
> **零敏感信息上云设计**：含机场订阅链接与住宅代理账密的 `src/main.yaml` 和 `dist/main.yaml` 已加入 `.gitignore`，**永远只保留在本地电脑，不上传 GitHub**。  
> GitHub 仓库可同步域名/IP 规则、策略组图标、`shadowrocket.conf` 与自动脱敏后的结构模板 `src/main.example.yaml`。

## 目录分工

- **`src/`（日常只改这里）**：
  - `src/main.yaml`：**（纯本地，不入库）** 桌面端 Mihomo 主配置（Windows / macOS Clash Verge Rev）。
  - `src/main.example.yaml`：**（自动脱敏入库）** 每次构建自动抹除密码生成的模板，方便在 Git 中追踪主配置规则结构历史。
  - `src/rules-direct.yaml`：大陆直连与国产主流大模型（千问、DeepSeek、Kimi/月之暗面、MiniMax/海螺、豆包、智谱、阶跃星辰等）规则。
  - `src/rules-proxy.yaml`：强制走代理的域名/IP 规则。
  - `src/rules-reject.yaml`：5.2 万条去广告/追踪域名与 IP 规则。
- **`dist/`（脚本自动生成，勿手动修改）**：
  - `dist/main.yaml`：**（纯本地，不入库）** 供 Windows / macOS 的 Clash Verge Rev 和 iPhone / iPad 的 Clash Mi 导入。配置中的 `rule-providers` 会从 GitHub 拉取下面 4 个纯规则文件。
  - `dist/reject-domain.mrs` & `dist/reject-ip.mrs`：编译后的二进制 `.mrs` 去广告规则集。
  - `dist/direct.yaml` & `dist/proxy.yaml`：供远程 `rule-providers` 拉取的规则文件。
  - `dist/icons/` 存放启用远程发布时构建的策略组图片。文件扩展名取自图片的实际格式。
  - `dist/shadowrocket.conf`：供 iPhone / iPad（及 Mac 小火箭）远程订阅更新的完整规则配置（含 `[Host]` 阿里 DoH 分流、银行直连前置、STUN 防泄露、改良版 A `China_Domain.list` 长尾域名集与 `.cn` 兜底；节点在小火箭内单独添加即可）。

## 日常修改与同步流程

1. 在 `src/` 下修改对应规则。改动主配置时，更新 `src/main.yaml`，并在同一次修改中用 `python build.py` 生成同步的脱敏模板 `src/main.example.yaml`。
2. 在本目录右键打开 PowerShell，运行一键构建与推送脚本：
   ```powershell
   .\sync.ps1
   # 或指定本次版本说明：
   .\sync.ps1 -Message "feat: 新增直连域名"
   ```
3. Mihomo 客户端按规则集的更新间隔拉取远程规则。主配置有改动时，用新生成的 `dist/main.yaml` 更新本地配置。Shadowrocket 使用远程配置时可更新订阅，使用本地配置时可重新导入 `dist/shadowrocket.conf`。

### UDP 拒绝兜底

- **Mihomo** 在桌面 Chrome 的 `UDP → PROXY` 后紧跟同条件的 `REJECT`。节点支持 UDP 时照常代理，节点不支持 UDP 时拒绝。该进程规则依赖桌面进程识别。只含订阅节点的策略组为空时也会拒绝。
- **Shadowrocket** 在全局路由选择「配置」，由 `udp-policy-not-supported-behaviour = REJECT` 处理命中代理规则但节点不支持 UDP 的流量。原有直连和 QUIC 规则按各自优先级执行。

## 首次配置 GitHub 私有仓库同步

1. 在 GitHub 创建一个 **Private** 仓库，本地关联并首次推送：
   ```powershell
   git remote add origin https://github.com/<你的用户名>/<私有仓库名>.git
   git branch -M main
   git push -u origin main
   ```
2. 在 GitHub 生成一个 **Fine-grained Personal Access Token**（只勾选该私有仓库的 `Contents: Read-only` 权限）。
3. 复制 `publish.config.example.json` 为 `publish.config.json`（已被 `.gitignore` 忽略，不会上传），填入你的私有仓库 `dist` Raw 地址与 Token：
   ```json
   {
     "raw_base_url": "https://raw.githubusercontent.com/<你的用户名>/<私有仓库名>/main/dist",
     "github_token": "github_pat_xxx...",
     "mihomo_exe": "D:\\application\\common\\Clash Verge\\verge-mihomo.exe"
   }
   ```
4. 运行 `.\sync.ps1`，在本机生成含远程规则集地址和鉴权信息的 `dist/main.yaml`，并将可同步的规则文件和 `dist/icons/` 推送到远程仓库。图标由客户端直接请求，图片地址需要支持匿名读取。规则集使用的鉴权请求头只对规则集生效。
5. Clash Verge Rev 和 Clash Mi 导入本地生成的 `dist/main.yaml`。该文件所引用的规则集可凭配置内的请求头从私有仓库更新。Shadowrocket 导入 `dist/shadowrocket.conf`，机场订阅和节点在 App 内单独管理。

## 局域网扫码导入

手机和电脑连在同一个可信局域网。首次使用时，安装二维码依赖。

```powershell
python -m pip install "qrcode[pil]"
```

运行以下命令构建配置并启动临时下载服务。

```powershell
python build.py --import-qr
```

- **Clash Mi** 打开完整的 `.scratch/mihomo-import.png`，用 App 内的扫码入口扫描。识别后点右上角的勾进入添加配置，再确认导入。也可以用 Safari 下载 YAML，再从 Clash Mi 导入配置文件。保持 DNS 覆写关闭。
- **Shadowrocket** 用相机扫 `.scratch/shadowrocket-import.png`，在 Safari 下载 `.conf`，再通过「配置 → 从云导入」从「文件」选择。进入配置界面后选中并使用新配置。
- **Clash Verge Rev** 可直接从「本地」导入 `dist/main.yaml`。

PROXY、FRONT、BANK-DIRECT 和三个机场的图标来自 `assets/icons/`。配置 `publish.config.json` 的 `raw_base_url` 后，本地生成和扫码下载的 YAML 都使用同一组远程图标地址，例如 `<raw_base_url>/icons/proxy.webp`。图标发布后，即使扫码服务已关闭，客户端也可以从该地址加载图片。

留空 `raw_base_url` 时，本地 YAML 会内嵌图标。此时扫码下载使用临时局域网图片地址，请在五分钟内打开代理组页面完成加载。

每次启动都会覆盖两张 PNG，并在终端显示完整路径。Windows 会打开 `.scratch` 文件夹供你查看二维码。命令窗口保持开启时才能下载，服务五分钟后自动关闭，也可以用 `Ctrl+C` 提前结束。临时链接适合一次导入，文件型配置在服务关闭后仍可使用。`.scratch/` 已被 Git 忽略。

如果扫码或 App 导入失败，先在 iPhone 的 Safari 输入终端里 `Check in your phone's browser` 后的短地址。看到 `QR import server is reachable` 后，使用 `Download main.yaml` 或 `Download shadowrocket.conf` 后的完整链接下载，再从「文件」导入。成功请求会在电脑终端显示 `HTTP 200`。如果短地址也打不开，先确认命令窗口还开着、手机和电脑处于同一局域网。

Windows 可以保持 Clash TUN 开启。脚本自动从带 IPv4 网关的 Wi-Fi 或有线网卡选地址。若电脑有多个网络，可从 `ipconfig` 查出与手机同一局域网的 IPv4，并用 `--import-host 192.168.1.23` 指定。iPhone 提示局域网权限时，允许用于扫码导入的 App 访问。

如果电脑是 Mac，也可以用 AirDrop 发送配置，在 iPhone 的「文件」保存后导入。Mihomo 的机场订阅地址和手填节点可在 `src/main.yaml` 中修改后再构建，Shadowrocket 的节点在 App 内添加或更换。
