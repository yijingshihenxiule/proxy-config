# 跨平台代理规则统一管理仓库（桌面 Mihomo + 苹果端 Shadowrocket）

> [!TIP]
> **零敏感信息上云设计**：含机场订阅链接与住宅代理账密的 `src/main.yaml` 和 `dist/main.yaml` 已加入 `.gitignore`，**永远只保留在本地电脑，不上传 GitHub**。  
> GitHub 仓库内仅保存纯域名/IP 规则、`shadowrocket.conf` 与自动脱敏后的结构模板 `src/main.example.yaml`，彻底杜绝密码与流量泄露风险。

## 目录分工

- **`src/`（日常只改这里）**：
  - `src/main.yaml`：**（纯本地，不入库）** 桌面端 Mihomo 主配置（Windows / macOS Clash Verge Rev）。
  - `src/main.example.yaml`：**（自动脱敏入库）** 每次构建自动抹除密码生成的模板，方便在 Git 中追踪主配置规则结构历史。
  - `src/rules-direct.yaml`：大陆直连与国产主流大模型（千问、DeepSeek、Kimi/月之暗面、MiniMax/海螺、豆包、智谱、阶跃星辰等）规则。
  - `src/rules-proxy.yaml`：强制走代理的域名/IP 规则。
  - `src/rules-reject.yaml`：5.2 万条去广告/追踪域名与 IP 规则。
- **`dist/`（脚本自动生成，勿手动修改）**：
  - `dist/main.yaml`：**（纯本地，不入库）** 供本机（或拷贝一次给 MacBook）Clash Verge Rev 导入的主配置，其内部 `rule-providers` 会自动从 GitHub 拉取下面 4 个纯规则文件。
  - `dist/reject-domain.mrs` & `dist/reject-ip.mrs`：编译后的二进制 `.mrs` 去广告规则集。
  - `dist/direct.yaml` & `dist/proxy.yaml`：供远程 `rule-providers` 拉取的规则文件。
  - `dist/shadowrocket.conf`：供 iPhone / iPad（及 Mac 小火箭）远程订阅更新的完整规则配置（含 `[Host]` 阿里 DoH 分流、银行直连前置、STUN 防泄露、改良版 A `China_Domain.list` 长尾域名集与 `.cn` 兜底；节点在小火箭内单独添加即可）。

## 日常修改与同步流程

1. 在 `src/` 下修改对应规则或主配置。
2. 在本目录右键打开 PowerShell，运行一键构建与推送脚本：
   ```powershell
   .\sync.ps1
   # 或指定本次版本说明：
   .\sync.ps1 -Message "feat: 新增直连域名"
   ```
3. 各设备客户端点一下**更新订阅**即可同步生效。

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
4. 运行 `.\sync.ps1` 重新生成带远程地址的 `dist/main.yaml` 并推送。
5. **各设备订阅方式（⚠️ 私有库必须带鉴权，直接用裸 Raw 链接会报 404）**：
   - **方式一（推荐，直接用客户端请求头鉴权）**：
     - **Windows / MacBook（Clash Verge Rev）**：新建远程订阅 → URL 填 `https://raw.githubusercontent.com/<你的用户名>/<私有仓库名>/main/dist/main.yaml` → 在订阅设置（或高级设置 HTTP Header）中添加请求头 `Authorization: token <你的Token>`。
     - **iPhone / iPad（Clash Mi）**：添加配置 → 填入上述 Raw 链接，并在请求头中加上 `Authorization: token <你的Token>`。
     - **iPhone / iPad（Shadowrocket）**：若客户端版本不支持直接为配置订阅填自定义请求头，可采用下面的方式二，或通过 iOS 捷径带 Header 下载后导入。
   - **方式二（最省心，适合所有客户端含小火箭）**：
     - 在 Cloudflare Workers 建一个极简私有反代（校验 URL 里的自定义密钥参数后，服务端自动附加 `Authorization: token <你的Token>` 去拉取 GitHub 私有库），这样四端和小火箭都只需一条固定链接即可直接订阅更新。
