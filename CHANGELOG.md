# 更新经历 / Changelog

本文记录 `openwrt-epg-sync` 从 2026-07 建库到 2026-12 的演进。素材来自三处：仓库提交历史、桌面脚本 `D:\Users\Jack\Desktop\iptv` 内嵌的版本说明、以及 WorkBuddy 工作目录（E:\AI\WorkBuddy\...）中 2026-11-23 / 11-26 / 11-29 / 12-03 的工作日志。

---

## 一、版本对照（远程 vs 本地待发布）

| 组件 | 远程（2026-09-01 最后提交） | 本地更新版 | 说明 |
| --- | --- | --- | --- |
| `update_epg_only.sh` | v8.2.1 | **v8.5.1** | 下载与调度层，新增看门狗误报修复、stat 降级、国内源优先、路径与超时预算优化 |
| `clean_epg_only.py` | v16.2.4 | **v16.4.6** | 多源融合净化层，修 P0 崩溃、跨零点、标题清洗、凌晨空档与教育频道匹配 |
| `epgctl.py` | 无 | **v0.9（新增）** | 调度控制层：观测 / 决策 / 按需触发同步；无产出补跑判定推迟至 12:00 |
| `tests/test_fixes.py` | 无 | 新增 | 15 个单元测试，覆盖跨零点、部分重叠裁剪、空档网格、频道别名与交错源、标题、尝试上限、余量与路径 |
| `channels.json` | 无 | 新增 | 频道 ID 映射配置 |
| `epg_state.json` | 无 | 新增（运行时） | 控制层状态文件 |
| `epg_sync.log` | 无 | 新增（运行时） | 同步日志 |

架构从"两层被动脚本"升级为"三层主动控制"：

```
crontab（每 2 小时）→ epgctl.py doctor（决策 / 心跳 / 余量）
                          └→ 有余量则跳过；不足则调 update_epg_only.sh
                                  └→ 下载 3 源 → clean_epg_only.py 融合 → 写 /mnt/sda1/epg_mini.xml → SIGHUP rtp2httpd
```

---

## 二、仓库提交历史（2026-07 ~ 2026-09）

- 2026-07-25 初始提交：OpenWrt 多源 EPG 同步与清洗脚本；同日补 MIT License。
- 2026-07-25~26 多轮 README 完善：项目介绍、安装、配置、cron 示例；补充 `coreutils-timeout` 可选依赖与 FAQ；增加对 112114 / Fanmingming / Yang-1989 三个 EPG 数据源的鸣谢与免责声明（项目本身不托管/修改/分发版权数据）。
- 2026-09-01 `Update EPG sync script to version 8.2.1`；同日 `Upgrade to v16.2.4 with optimizations and fixes`（改进标题清理正则、错误处理）。

---

## 三、代码演进（脚本内嵌变更史）

### `clean_epg_only.py`：v16.2.5 → v16.4.2

- **v16.3.0**：日期窗口改按归一化本地日期过滤；多源融合改为"高优先级铺底 + 低优先级填空隙"；`iterparse` 定期 `clear()` 根治内存增长；时间解析先剥离时区再取数字；熔断新增覆盖率维度；单源损坏不再终止全局。
- **v16.3.2**：解析中断不再谎报"解析完毕"；本地时区 ≠ +0800 时告警；时间缓存 `maxsize` 收敛（命中数不变，峰值内存 -27 MB）。
- **v16.4.0**（纯效率，判定门槛与日志关键字不变）：紧凑时间格式快路径 2.6×；XML 标签本地名提取缓存 1.65×；括号计数尾字符预检 3.5×；熔断判定提前到写盘前。15 万条实测 2.43s → 1.51s，输出 md5 一致。
- **v16.4.1**（三次深度审核）：修 P0 空标题 `IndexError` 导致整源解析中断；日期窗口统一取 +0800，修复设备非 +0800 时区下每天 08:00 后整天错位；区间重叠判定由 O(n) 全扫改 O(log n) 二分查邻居；无节目频道日志按配置顺序稳定输出。保留 `EPG_STRICT_PRIORITY=1` 回滚开关，可一键回到 v16.2.5 的"按天全有或全无"选源行为。

### `update_epg_only.sh`：v8.2.2 → v8.4.3

设计原则始终遵循：只增不减、全程降级、可观测优先。

- **首轮深度审核（P0/P1/P2）**：修 `exec 2>/dev/null` 永久吞 stderr；锁文件创建失败静默终止；区分"本次新生成"与"上次遗留旧文件"的假成功；加磁盘空间预检；修 `pkill -P` 与 `kill -9` 顺序颠倒；加孤儿进程清理；日志轮转 500 → 2000 行；暴露 `EPG_STRICT_PRIORITY` 回滚开关；挂载检查、依赖预检、输出体积校验等。
- **二次审核**：中断时按命令行特征清理任意深度后代进程；区分"退出码已知"与"信号中断/OOM"；`WORKDIR` 软链检查。
- **v8.4.1（三次审核）**：`( ... ) 200>&- &` 在 dash 下语法错误 → 改进子 shell 先 `exec 200>&-`；退出码空串导致 `illegal number` → 回退 1；`df/wc` 前导空格导致比较报错 → 数字净化。
- **v8.4.2（实机观察）**：下载超时看门狗被自己的清理动作抢跑，误打"下载超时"（实测 3 源 4 秒完成、总耗时 1.90s 却报超时）→ 先 -9 看门狗本体再清 sleep，且超时分支加结果校验：三源都已落地即视为无损失。
- **v8.4.0**：SIGHUP 重载由串行 sleep 改统发信号 + 等待一次（2 进程 2s → 1s）；看门狗 `/proc` 扫描复用 `_kill_matching`；源文件名常量化；移除冗余 `flock -u`。

### `epgctl.py`：v0.1 → v0.7（新增控制层）

- **v0.2**：修 doctor 在"余量充足 + 今日已成功"路径的 `UnboundLocalError` 崩溃；移除 mtime 快路径（同秒重写/FAT 2 秒粒度会误判未刷新）；刷新判定改为 mtime 变新或窗口末端变远取或。
- **v0.3**：触发判据从"今日是否有产出"改为"距上次成功多久"——原判据每天 00:00 后恒为真，半夜连补耗光重试额度；新判据：余量 < 12h 同步 / < 8h 同步并告警 / 距上次成功 ≥ 36h 补跑 / 过 9:00 今日无产出补跑。
- **v0.4**：dry-run 真正只读（此前 `observe()` 会 `save_state()` 推后心跳基准）；去掉 state 中重复的 `observed` 嵌套结构。
- **v0.5（四次深度审核）**：产出不可用时 doctor 由"只告警"改为最高优先级触发自愈（受节流与每日上限约束）；state/baseline 损坏时按空状态重建；`crond` 存活判断改读 `/proc/<pid>/comm` 精确匹配（此前 `ps` 子串匹配会把命令行里提到 crond 的进程也算活）；删语义重叠的 `QUIET` 开关与永不命中的 `[ALERT]` 前缀。

> v0.5 的 `crond` 判活修复对应 2026-11-23 代码审查发现的 medium 问题：新增 `_ps_command_names()`，只取 `comm` 列精确匹配 `crond`，ps 完全不可用时返回 True 避免误报；6 个 monkeypatch 用例全部通过。

### 2026-12-12 事后审计修复（2 medium + 2 low）

针对 12-04 发布提交 `11eded1` 的深度审计（详见 `openwrt-epg-sync-审计报告.md`），四个发现全部修复：

- **`update_epg_only.sh` v8.4.2 → v8.4.3**：成功判定的前后快照硬依赖 `stat -c`；设备缺 `stat` 时前后快照都是 `"none"`、`_mtime=0`，Python 即使写成功也被判成"未变化"而误报失败——与 12-03 现场靠安装 `coreutils-stat` 才绕过的故障同源，而 v8.2.1 的 `[ -s ]` 判定并不依赖 stat，属本次引入的回归。现改为：依赖预检补 `stat`（缺失仅告警不阻断），快照统一走 `_epg_snapshot()`——stat 可用取 `inode.mtime.size`，缺失降级到 `cksum+size` 指纹，连 cksum 都没有再退到纯 size。实测 stat 失效下"文件稳定/内容变化/原子替换/文件缺失"四类用例全部通过。
- **`epgctl.py` v0.5 → v0.6**：同步超时（900s）原用 `subprocess.run(timeout=)`，超时只对直接子 shell 发 SIGKILL——shell 的 EXIT trap 捕获不到，内部后台 `python3`/`curl` 变孤儿延迟写盘却不发 SIGHUP，造成"磁盘已更新、rtp2httpd 内存仍旧数据"。现改为 `Popen + start_new_session` 建独立进程组，超时梯度终止整组（TERM 宽限 3s → KILL），与 shell 侧 `kill_orphans` 同策略。实测嵌套子进程可被完整回收，重复调用幂等。
- **`clean_epg_only.py` v16.4.1 → v16.4.2**：`parse_epg_time` 的"仅日期"兜底原补 `"0000"` 只得 12 位，`datetime` 构造对空串 `int("")` 抛 `ValueError` 被吞，分支永远返回 `None`。现补 6 个 0 凑满 14 位，8 位纯日期（如 `20260827`）正确解析为当日 `00:00:00`。实测 8/12/14 位及 `+0800`/`Z` 时区全部兼容无回归。
- **`epgctl.py` v0.6 → v0.7**：state 的 `baseline.progs`/`baseline.coverage` 内部类型未校验——合法 JSON 里若为字符串，`median()` 与大小比较抛 `TypeError`，`doctor` 以 rc=1 退出且写不出状态。新增 `_sanitize_baseline()`，在 `load_state` 唯一入口与 `baseline_deviation` 就地双重清洗，非数字样本（含 `bool`）一律丢弃。实测字符串/混合/非 dict/bool 五种损坏形态全部安全降级。

### 2026-12-13 国内化改造（Gitee 版，`update_epg_only.sh` v8.4.3 → v8.5.0）

仓库迁至 [Gitee](https://gitee.com/fnshiwu/openwrt-epg-sync)，数据源与文档按国内网络环境改造：

- **数据源国内优先**：原 3 个源中 2 个是 `raw.githubusercontent.com`，国内直连常不通、需靠 gh-proxy 代理（本身也不稳）。现每个源改为"国内直连主源 → 国内备源 → GitHub 原源"的 URL 列表，`smart_download` 顺序尝试、任一成功即停：源 A 用 112114 主站 + 163189/loc.cc CDN；源 B 用 fanmingming 国内域名优先；源 C 用 taksssss 的 Gitee 51zmt 镜像优先。实测 112114 主站 / 163189 / Gitee 镜像均 HTTP 200 可达。
- **代理精准化**：gh-proxy 等镜像只对 `raw.githubusercontent.com` 地址追加，国内源不再白等每个镜像 8s 超时；国内源与 GitHub raw 直连分别设 12s/10s 连接超时，尽快切换下一个地址。
- **可覆盖 + 一键回滚**：`EPG_SRC_A/B/C` 环境变量可整串替换任意源（空格分隔多 URL）；`EPG_SOURCE_MODE=github` 恢复 12-04 版纯 GitHub 源。
- **文档 Gitee 化**：README 的 clone 地址、徽章、作者链接、鸣谢源全部改为 Gitee/国内源，新增国内网络下的源切换 FAQ 与回滚开关说明。

### 2026-12-23 融合优化（v8.5.1 / v16.4.3 / epgctl v0.8，GitHub 与 Gitee 同步）

吸收另一轮独立优化成果，叠加在国内版之上，完整保留国内源列表与 `EPG_SOURCE_MODE` 回滚开关；新增 `tests/test_fixes.py`（11 个用例，融合前在当前版上 7 FAIL + 2 ERROR，融合后 11/11 通过）：

- **`clean_epg_only.py` v16.4.2 → v16.4.3**：
  - `[FIX-M1]` 标题清洗尾部数字规则收敛为合法 8 位日期，不再误伤 "Formula 1" / "阿波罗 13" / "巅峰对决2026" 等正常标题。
  - `[FIX-M2]` 跨零点节目保留：开始于窗口前一天、结束于窗口内的节目纳入窗口。
  - `[FIX-M3]` `merge_pools` 取消按天切分改全时段连续合并，`occupied` 只记更高层区间，修复跨零点重叠判定失效与同层节目被误删。
- **`epgctl.py` v0.7 → v0.8**：
  - `[FIX-M4]` `TARGET` 兼容 `TARGET_EPG_PATH`，与 shell 侧路径优先级一致。
  - `[FIX-M5]` `scan()` 的 `remain_hours` 改用各频道真实最晚结束时间的 `median_low`，避免单个超长频道掩盖其他频道断更（实测 40.0h → 4.0h）。
  - `[FIX-M6]` `cmd_doctor` 每日尝试上限：产出可用即停手，余量低时每天只告警一次，仅产出不可用时才越上限重试。
- **`update_epg_only.sh` v8.5.0 → v8.5.1**：
  - `[FIX-M7]` `EPG_TARGET` 兼容 `TARGET_EPG_PATH`，`OUTPUT_DIR` 从输出路径自动推导挂载点（`/mnt/<盘>` 或所在目录，可用 `EPG_MOUNT` 覆盖）。
  - `[FIX-M8]` `smart_download` 关闭 curl 重试（`_retry=0`），失败直接切下一个 URL/镜像，避免多 URL 累加耗时超过看门狗。
  - `[FIX-M9]` 持锁后清理上次被强杀残留的 `$EPG_TARGET.tmp.*`。

### 2026-12-26 凌晨空档补齐与教育频道匹配（`clean_epg_only.py` v16.4.3 → v16.4.6）

吸收实机输出 `epg_mini.xml` 暴露的两个问题与对应修复代码，叠加在已通过测试的版本之上：

- **`[FIX-N1]` 凌晨/时段空档补齐**：写盘阶段记录每个频道的真实节目区间，对窗口内（今天与明天）未被覆盖的时段按 0/6/12/18 点切段补「精彩节目」占位；此前仅在频道全空时才补占位，导致 12-27 凌晨有 8 个频道无节目单。按当前实机输出核算，86 个频道中 69 个涉及补占位、新增 207 条，凌晨空窗由 8 归零。`window_start` 显式去 tzinfo，避免与 naive 节目时间比较抛 `TypeError`。
- **`[FIX-N2]` 教育频道关键词匹配**：新增 `KEYWORD_CHANNELS` + `_is_keyword_candidate` + `_apply_keyword_channels`，把上游改名后的 `中国教育4 / 中国教育电视台4 / CETV-4 / 中国教育四` 归并到 `CETV4`、`江苏教育*` 归并到 `江苏教育`；整源读完后再归并，同名目标已有真实节目时优先，多候选告警取最短名。
- **`[FIX-N3]` 垃圾标题过滤补充 `未能提供节目`**。
- **`[FIX-M4]` 部分重叠裁剪保留（最终版）**：采用 v16.4.6 原稿带 `_free_part` 的 `merge_pools`，低优先级节目与更高优先级部分重叠时裁剪让位，剩余片段 ≥15 分钟则保留，避免整条节目丢失；`STRICT_PRIORITY` 仍按 `start.date()` 分天选层。三份上游数据对比实测：带裁剪版真实节目 5701 条 / 占位 202 条，无裁剪版 5677 条 / 占位 221 条（两版均无空档与重叠，无裁剪版丢失的 24 条节目被占位补上，表面正常实际少节目）。
- **测试同步更新**：采用用户最终版 `openwrt-epg-sync-fixed.zip` 的 `tests/test_fixes.py`（15 个用例），含 `test_partial_day_is_filled`、`test_overlapping_lower_priority_is_clipped`、`test_keyword_channels`、`test_interleaved_source` 与裁剪后的融合预期，**15/15 通过**。
- **版本号统一**：代码文件头、运行日志、XML `generator-info-name` 与本文档一致 — `update_epg_only.sh` v8.5.1（国内版）、`clean_epg_only.py` v16.4.6、`epgctl.py` v0.9；同时保留已发布的国内源优先与 `EPG_SOURCE_MODE=github` 回滚开关。

### 2026-12-26 无产出补跑推迟至 12:00（`epgctl.py` v0.8 → v0.9）

- 实机连续几天观察发现上游数据更新较迟：原先 `DAILY_DUE_HOUR=9`（部分部署用 `EPG_DUE_HOUR=10`），上午过早判定「今日无产出」并补跑，会把尚未更新的旧数据记为「今日已成功产出」，中午后的真正更新反而不触发。
- 默认 `DAILY_DUE_HOUR` 由 `9` 调整为 `12`，仍可通过 `EPG_DUE_HOUR` 覆盖；`STALE_GAP_HOURS=36`、`REMAIN_SYNC_HOURS=12` 等其余触发条件不变。

### 2026-12-26 源 C 国内 gzip 地址自动解压（`update_epg_only.sh` v8.5.1 补丁）

- 源 C 的两个国内地址（`gitee.com/taksssss/tv/raw/main/epg/51zmt.xml.gz`、`epg.51zmt.top:8000/e.xml.gz`）实测均返回 gzip 数据（魔数 `1f 8b`），但保存名为不带 `.gz` 的 `epg_c.xml`；`verify_file_validity` 按明文 XML 检查前 500 行，必然拒绝，导致两个国内源实际用不上、只能退回 GitHub raw。
- `smart_download()` 在 curl 成功后、`verify_file_validity` 之前增加判断：目标文件名非 `*.gz` 且 `gzip -t` 通过时，先 `gzip -dc` 解压覆盖临时文件再校验。
- 验证：两地址解压后均为 1,092,125 B 明文 XML，前 500 字节含 `<?xml` 与 `<tv`，满足 `_min_size=51200`；模拟 gzip 数据经 `smart_download` 自动解压落盘成功（rc=0），明文 XML 回归通过，修复前直接校验 gzip 文件返回 rc=1。

---

## 四、实机部署与排障经历（来自 WorkBuddy 工作日志）

### 2026-11-23 — 代码审查
- 对桌面 `iptv` 目录做全文件审查（`ocr delegate preview`），5/5 覆盖，无 critical/high；除上述 medium 外，另发现 `clean_epg_only.py` 两处不可达的结束时间兜底分支（low）。Python / shell / JSON 语法校验全部通过。
- 经验：GitHub 连接令牌当时为只读，`push_files` / `create_branch` 返回 403；改用用户提供的写权限 PAT，经 REST API（blob → tree → commit → ref）完成推送，推送前后 blob SHA 逐一 MATCH。PAT 未写入任何文件。

### 2026-11-26 — rtp2httpd 升级后 IPTV 排障（ImmortalWrt 192.168.5.2）
- `fcc_listen_port_range='15970'` 只配一个端口导致频道 503；改为 `'15970-16000'`。UCI 段名是 `@instance[0]`。
- 上游 IPTV 口是 `eth0`（光猫 iTV），不要改成 `eth1`（LAN）。
- Docker 容器（172.28.0.0/24）访问宿主机 5000/5140 被 fw4 默认 REJECT；UCI rule 在 `handle_reject` 之后不生效。有效做法：`nft insert rule inet fw4 input ip saddr 172.28.0.0/24 ip daddr 192.168.5.2 tcp dport { 5000, 5140 } counter accept comment "docker-to-rtp2httpd"`；持久化写 `/etc/rtp2httpd-firewall.sh` 由 `/etc/rc.local` 调用。
- 注意 `/etc/nftables.d/*.nft` 里写 `chain input {...}` 会与 fw4 生成的链冲突；fw4 include 只能定义带 hook 的新 chain。
- EPG 地址：M3U 调谐器用 `http://192.168.5.2:5140/playlist.m3u`；XMLTV 用 `http://192.168.5.2:5000/epg_mini.xml`（与 `5140/epg.xml` md5 一致）。`x-tvg-url` 在 M3U 第一行。
- **tvg-id 坑**：M3U 里 `tvg-id` 是数字（CCTV1=901），EPG 文件 channel id 是频道名（CCTV1），节目单对不上。用 awk 把数字 id 换成 tvg-name；CCTV 4K 特例需 sed 改成 "CCTV 4K"。永久修复是改源文件 `/mnt/sda1/iptv.m3u` 后 `rtp2httpd restart`——否则 rtp2httpd 重新生成 M3U 后会回退。
- 事故：非正常断电导致 sda1 ext4 orphan file 损坏，挂载失败后 dockerd 在内存 overlay 上建空库，`docker ps -a` 为空，误以为容器丢失。`e2fsck -fy` 修复后重启 dockerd + `docker compose up -d`，数据零丢失。教训：用 `reboot` 正常重启。

### 2026-11-29 — Jellyfin "又不能播了"（自愈）+ 续期链路
- 探测确认 5140/5000 全部 200、CCTV1 流正常；Jellyfin 8096 版本 12.4.0。发现 tvg-id 又回退成数字（印证上条）。
- 生成 `playlist_fixed.m3u`：96 处数字 tvg-id 替换为 tvg-name，96 个频道 id 与 EPG 的 86 个 channel id 完全覆盖（10 个重复来自 HD/同台多版本）。
- Caddy 证书续期链路 `EOF` 判读法：`EOF` = 1080 有人接但握手被关（问题在 socat 目标 1070）；`connection refused` = proxybridge 挂；`i/o timeout` = 防火墙/路由。实测确认宿主机 sing-box 未在 1070 监听。

### 2026-12-03 — 固件重置从零重建
- Docker 容器出网 000 根因：fw4 只放行 docker0，自定义网桥被 `handle_reject` 用 TCP RST 即时拒绝。修复 `/etc/docker-fw4.sh` 对 `br-homelab` 在 input/forward 两链 insert accept，注册为 uci firewall include。验证：Jellyfin → IPTV 5140 = 200。
- **EPG "目标文件未发生变化"误报根因**：重刷后 BusyBox 缺 `stat`，脚本两次快照都返回 `none`，mtime 比较必然落入误报分支。Python 日志实际显示原子写入成功（0.68 MB）、节目窗口为当天新数据。修复：`opkg install coreutils-stat`，不改脚本。
- **rtp2httpd 多进程正解**：master-worker 架构（类似 nginx）用 `SO_REUSEPORT` 分担组播，不是重复启动，不要 `killall`。实测 1 master + 1 worker，仅 worker 持有 5140 监听。
- **从镜像挖出真实 crontab**（此前导出的版本是错的，来自简化版、遗漏了 epgctl.py）：
  ```
  0 0,2,4,6,8,10,12,14,16,18,20,22 * * * /usr/bin/python3 /root/iptv/epgctl.py doctor
  ```
  三点差异：调 `epgctl.py doctor` 而非直接 `update_epg_only.sh`；显式列出 12 个偶数整点；绝对路径 `/usr/bin/python3`。
- **从镜像挖出 rc.local**：开机 5 秒挂 swapfile；300 秒后后台跑一次 `epgctl doctor`（保证开机即有决策，不等整点）；执行 rtp2httpd 防火墙脚本。
- 镜像中 `epgctl.py` 与桌面版逐字节一致（25817/25817，v0.5）；桌面缺 `patch_v842.py.sh`（一次性补丁，不影响运行）。
- 拓扑最终修正：`eth0` = IPTV 专线口（无 IPv4，二层组播）；`eth1 → br-lan` = 静态 192.168.5.2/24（不是 DHCP）。此前"旁路由自动获取 IP"是记忆偏差。

---

## 五、沉淀的经验原则

1. **架构分工**：日志只给人看，判定一律读 `state.json`；`epgctl` 只做控制不接管发布，即使它出错也不影响既有流程。
2. **升级兼容性**：只增不减、全程降级、可观测优先；任何新限制默认只告警不阻断，并留一键回滚开关。
3. **时区一致性**：节目时间与日期窗口必须同一把尺子（+0800），否则静默错位一整天。
4. **误报排查**：先看"报错类型变化"而非"有没有报错"；例如 `refused → timeout` 才是防火墙放通的信号。
5. **备份完整性**：备份/恢复要从原始镜像挖 crontab、rc.local、自定义 nft 脚本，简化版导出会漏掉控制层文件。
6. **数据源合规**：项目只提供同步与转换环境，不托管/修改/分发版权 EPG 数据，用户需遵守数据源条款。

---

## 六、本次发布内容（2026-12-04）

- 更新 `update_epg_only.sh` → v8.4.2
- 更新 `clean_epg_only.py` → v16.4.1
- 新增 `epgctl.py` v0.5、`channels.json`
- 新增 `CHANGELOG.md`（本文）
- 更新 `README.md`：改为三层架构说明、修正 cron 示例、补充 `coreutils-stat` / `coreutils-timeout` 依赖、补充状态与回滚开关说明
- 新增 `.gitignore`：忽略 `epg_sync.log`、`epg_state.json` 等运行时产物
