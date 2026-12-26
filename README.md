# openwrt-epg-sync

一个专为 OpenWrt / ImmortalWrt 设计的 IPTV EPG（电子节目指南）自动同步与更新工具。
*An automated EPG (Electronic Program Guide) synchronization tool designed for OpenWrt.*

[![License](https://img.shields.io/badge/license-MIT-green.svg?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-OpenWrt-blue.svg?style=flat-square)](https://openwrt.org/)
[![Gitee](https://img.shields.io/badge/repo-Gitee-red.svg?style=flat-square)](https://gitee.com/fnshiwu/openwrt-epg-sync)

> 🇨🇳 **国内版**：仓库托管在 Gitee，数据源默认走国内可直连地址，无需 GitHub 代理即可使用。原 GitHub 源保留为末位兜底，可用 `EPG_SOURCE_MODE=github` 一键切回。

---

## 📌 项目简介 | Overview

解决 OpenWrt 路由环境中 IPTV / Live TV 的 EPG 节目单同步问题：自动抓取多个 EPG 数据源，清洗、融合、按频道 ID 对齐后写入目标 XMLTV 文件，并通知播放服务（如 rtp2httpd）重新加载。

自 2026-12 起，项目由原先的两层脚本升级为**三层主动控制架构**：

```
crontab（每 2 小时）
    └─ epgctl.py doctor          ← 控制层：观测产出、维护状态、按需决策
         └─ update_epg_only.sh   ← 调度层：下载 3 个数据源、磁盘/依赖预检、超时看门狗
              └─ clean_epg_only.py ← 业务层：多源融合净化、熔断、原子写入
                   └─ /mnt/sda1/epg_mini.xml  +  SIGHUP rtp2httpd
```

> 控制层只做决策，不接管发布流程；即使 `epgctl.py` 出错，原有下载/融合流程仍可独立工作。

版本：`epgctl.py` v0.9 · `update_epg_only.sh` v8.5.1（Gitee 国内版） · `clean_epg_only.py` v16.4.6
完整演进见 [CHANGELOG.md](CHANGELOG.md)。

---

## ✨ 功能特性 | Features

- 🚀 **轻量高效**：面向路由嵌入式环境优化，资源占用低。
- ⏰ **数据驱动调度**：按"剩余小时数"决定是否同步，而非机械按时钟；产出异常时自动自愈。
- 🧹 **自动清理**：日志轮转（默认 2000 行）、临时目录清理、磁盘空间预检。
- 🛡️ **只增不减、全程降级**：新增限制默认只告警不阻断，并保留一键回滚开关。
- 🔍 **可观测**：`epgctl.py status` 一条命令查看余量、节目数、覆盖率、基线。
- 🧩 **易集成**：输出标准 XMLTV，可对接 Jellyfin / xTeVe / Threadfin 等。

---

## 🧱 系统要求 | Requirements

- OpenWrt 19.07 或更高版本（含 ImmortalWrt）
- `curl` 或 `wget`（带 SSL 支持）
- `python3`（建议 `python3-3.11` 全套）
- `bash` / `sh`、`cron`
- **`coreutils-stat`**（必需）：BusyBox 默认无 `stat`，缺失会导致脚本误报"目标文件未发生变化"
- `coreutils-timeout`（可选）：为 Python 解析提供超时保护，避免 cron 下卡死

```bash
opkg update
opkg install coreutils-stat coreutils-timeout
```

---

## 🚀 安装方法 | Installation

```bash
cd /tmp
git clone https://gitee.com/fnshiwu/openwrt-epg-sync.git
mkdir -p /root/iptv
cp openwrt-epg-sync/{epgctl.py,update_epg_only.sh,clean_epg_only.py,channels.json} /root/iptv/
chmod +x /root/iptv/*.py /root/iptv/*.sh
```

目标输出路径默认为 `/mnt/sda1/epg_mini.xml`，优先级 `EPG_TARGET` > `TARGET_EPG_PATH` > 默认值（shell 与控制层一致）。
脚本会检查输出盘是否已挂载：`/mnt/<盘>/...` 检查 `/mnt/<盘>`，其他路径检查所在目录；如挂载点不同，用 `EPG_MOUNT` 指定。

开发测试：`python3 -m unittest discover -s tests -p "test_*.py"`（15 个用例，覆盖跨零点、部分重叠裁剪、小时网格空档补齐、教育频道别名与交错源、标题清洗、尝试上限、余量与路径）。

---

## ⚙️ 目录结构 | Layout

| 路径 | 作用 |
| --- | --- |
| `/root/iptv/epgctl.py` | 控制层：doctor / status / observe |
| `/root/iptv/update_epg_only.sh` | 调度层：下载与触发 |
| `/root/iptv/clean_epg_only.py` | 业务层：融合与净化 |
| `/root/iptv/channels.json` | 频道 ID 映射配置 |
| `/root/iptv/epg_state.json` | 控制层状态（运行时生成） |
| `/root/iptv/epg_sync.log` | 同步日志（运行时生成） |

---

## ⏰ 定时任务 | Cron

推荐的计划任务（从实机镜像还原的原文，每个偶数整点执行一次 doctor）：

```bash
0 0,2,4,6,8,10,12,14,16,18,20,22 * * * /usr/bin/python3 /root/iptv/epgctl.py doctor
```

可选：开机 300 秒后先跑一次，保证开机即有 EPG 决策，不必等整点。在 `/etc/rc.local` 的 `exit 0` 之前加入：

```bash
( sleep 300 && /usr/bin/python3 /root/iptv/epgctl.py doctor ) &
```

> 注意：旧版 README 中直接调用 `update_epg_only.sh` 的 cron 示例已废弃。正确入口是 `epgctl.py doctor`。

---

## 🧪 手动测试 | Manual Testing

```bash
# 查看全貌（余量 / 节目数 / 覆盖率 / 基线）
python3 /root/iptv/epgctl.py status

# 只打印决策，不真正执行同步
EPG_DRY_RUN=1 python3 /root/iptv/epgctl.py doctor

# 强制走一次完整下载 + 融合
sh /root/iptv/update_epg_only.sh
```

`epgctl.py` 退出码：`0` = 正常，`1` = 已写告警。

---

## 🔧 回滚开关 | Rollback

| 环境变量 | 默认 | 作用 |
| --- | --- | --- |
| `EPG_STRICT_PRIORITY` | `0` | 设为 `1` 恢复 v16.2.5 的"按天全有或全无"选源行为 |
| `EPG_FIX_PERM` | `0` | 设为 `1` 才执行目录权限收敛（默认仅告警） |
| `EPG_LOG_STDERR` | `auto` | stderr 归档策略：`auto` / `0` / `1` |
| `LOG_KEEP_LINES` | `2000` | 日志保留行数 |
| `MIN_OUTPUT_BYTES` | `10240` | 输出体积下限（低于只告警，不阻断） |
| `EPG_SOURCE_MODE` | `cn` | `cn`=国内源优先（默认）；`github`=恢复 12-04 版纯 GitHub 源 |
| `EPG_SRC_A` / `EPG_SRC_B` / `EPG_SRC_C` | 见脚本 | 整串覆盖对应数据源；空格分隔多个 URL 按顺序尝试，任一成功即停 |
| `EPG_TARGET` / `TARGET_EPG_PATH` | 见脚本 | 输出文件路径，前者优先；两边脚本与控制层一致 |
| `EPG_MOUNT` | 自动推导 | 指定必须已挂载的目录（默认从 `EPG_TARGET` 推导） |
| `EPG_DUE_HOUR` | `12` | 过了此钟点当日仍无成功产出则补跑（上游更新较迟，默认 12:00；需改时设小时数，如 `10`） |

---

## 🛠️ 常见问题 | Troubleshooting

### `目标文件未发生变化` 但日志显示写入成功
多半是 BusyBox 缺少 `stat`：脚本两次快照都拿到 `none`，mtime 比较必然落入误报分支。安装 `coreutils-stat` 后重跑即可；EPG 数据本身正常。

### 某个数据源一直下载失败（国内网络）
默认三个源都是"国内直连 → 国内备源 → GitHub 原源（含代理）"顺序尝试，任一成功即停。若某源全部失败：
1. 确认日志里该源依次尝试了哪些 URL，判断是否上游临时不可用；
2. 用环境变量指定你自己的可用地址，例如 `export EPG_SRC_B="https://your-domain/e.xml"`；
3. 只想少用一个源，把该变量设为空串即可跳过；
4. 国内源都不可用时可临时 `export EPG_SOURCE_MODE=github` 切回旧路径（会走 gh-proxy 代理，速度不稳定）。

### Jellyfin 节目单对不上（频道有流没节目）
M3U 的 `tvg-id` 是数字（如 CCTV1=901），而 EPG 文件 channel id 是频道名（CCTV1）。需修改**源 M3U**（如 `/mnt/sda1/iptv.m3u`）：用 awk 将 `tvg-id="数字"` 换成同行 tvg-name，CCTV 4K 特例改为 "CCTV 4K"，然后重启 rtp2httpd 重新生成 `playlist.m3u`。只改生成后的文件会在重启后回退。

### EPG 地址填哪个
- M3U 调谐器：`http://192.168.5.2:5140/playlist.m3u`
- XMLTV 节目单：`http://192.168.5.2:5000/epg_mini.xml`（与 `5140/epg.xml` 内容一致）

### Docker 容器读不到宿主机 5000/5140
fw4 默认 REJECT 容器到宿主机的流量，UCI rule 在 `handle_reject` 之后不生效。需在 input 链 insert 放行规则：

```bash
nft insert rule inet fw4 input ip saddr 172.28.0.0/24 ip daddr 192.168.5.2 tcp dport { 5000, 5140 } counter accept comment "docker-to-rtp2httpd"
```

---

## 🙏 鸣谢 | Acknowledgements

本项目本身不托管、不修改、不分发任何受版权保护的电视节目流或 EPG 数据。核心功能仅为提供一个自动化的同步与数据转换环境。

感谢以下开源/免费的 EPG 数据源提供者（默认使用国内可直连地址，GitHub 原源为末位兜底）：

- **112114 EPG** ([epg.112114.xyz](https://epg.112114.xyz/)) — 主站及 163189 / loc.cc 国内 CDN
- **Fanmingming EPG** ([live.fanmingming.com](https://live.fanmingming.com/e.xml)) — 国内域名优先，[GitHub 原仓库](https://github.com/fanmingming/live) 兜底
- **51zmt / taksssss EPG** ([Gitee 镜像](https://gitee.com/taksssss/tv/raw/main/epg/51zmt.xml.gz)) — Gitee 国内镜像优先，[CCSH/IPTV GitHub 原仓库](https://github.com/CCSH/IPTV) 兜底

> ⚠️ **免责声明**：请用户遵守所在国家/地区的法律法规及数据源使用条款。本项目对滥用第三方接口导致的 IP 封禁或版权纠纷不承担责任。

---

## 📜 许可证 | License

MIT License — 见 [LICENSE](LICENSE)。

## 📡 作者 | Author

Gitee: [@fnshiwu](https://gitee.com/fnshiwu) · GitHub: [@fnshiwu](https://github.com/fnshiwu)
