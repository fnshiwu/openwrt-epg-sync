# 更新经历 / Changelog

## 发布版（update_epg_only.sh v8.7.0 / clean_epg_only.py v16.5.1 / epgctl.py v0.9）

### 2027-01-02 第四源 D 槽（GitHub 国际版，v8.7.0 / v16.5.1）

- **`update_epg_only.sh` v8.6.1 → v8.7.0**：新增第四源 `EPG_SRC_D`（默认 `https://raw.githubusercontent.com/CCSH/IPTV/refs/heads/main/e.xml.gz` → `epg_d.xml`），并入 `SRC_FILES` 与下载/校验循环；A/B/C 不变（112114 / fanmingming / 51zmt）。
- **`clean_epg_only.py` v16.5.0 → v16.5.1**：新增 `FILE_D` 与 `SOURCE_PRIORITY`，优先级 fanmingming > CCSH > 51zmt > 112114。保留 v16.5.0 的 `channels.json` 唯一来源与 `PLACEHOLDER_TITLE`，升级时须连同 `channels.json` 一起部署。
- 下载看门狗 `DOWNLOAD_TIMEOUT_SEC` 300 → 400 秒，让源 C 的备用地址来得及尝试。
- **测试适配**：`tests/test_contract.py` 与 `tests/test_sources.py` 同步覆盖四源命名、`SOURCE_PRIORITY` 与默认源断言，全部 **25/25 通过**。

## 上一发布版（update_epg_only.sh v8.6.1 / clean_epg_only.py v16.5.0 / epgctl.py v0.9）

### 2027-01-02 冗余清理与契约校验（v8.6.1 / v16.5.0）

依据代码冗余审查报告收敛重复真相源（`CHANGELOG.md` 保留完整变更史，代码内只留非显然约束）：

- **`clean_epg_only.py` v16.4.8 → v16.5.0**：`channels.json` 成为频道名单唯一来源，移除内嵌的 `DEFAULT_CHANNELS`（86 项与文件完全一致）；加载顺序为 `PERSIST_DIR/channels.json` → 脚本同目录，均缺失或非法时中止本次更新并保留上一版 EPG。**升级时须保证 `channels.json` 与脚本一起部署**（此前会用内嵌列表兜底）。占位标题提取为 `PLACEHOLDER_TITLE` 常量，缺失频道去重改用 `dict.fromkeys`。
- **`update_epg_only.sh` v8.6.0 → v8.6.1**：新增 `SRC_FILES` 单一清单；三路下载改为 `for` 循环驱动，超时结果校验与盘点循环复用同一清单，消除源文件名与下载流程的多处机械重复。
- **契约测试**：新增 `tests/test_contract.py`（源文件名一致性、占位标题一致性、写出器/扫描器格式契约），全部 **25/25 通过**；`epgctl.py` 未改，仍为 v0.9。

### v8.6.0（2026-12-27 双版独立默认源）

- 修复 `EPG_SRC_A/B/C` 覆盖无效。
- 移除 `EPG_SOURCE_MODE`，国内版与国际版分开发布，各用各的默认源。

## 三、代码演进（完整变更史）

> 本节是三个脚本版本沿革的唯一事实来源。代码文件头只保留当前版本号、设计原则与指向本文的链接，行内注释只解释「为什么这么写」的非显然约束，不再重复版本历史。

### `clean_epg_only.py`：v16.2.5 → v16.5.0

- **v16.3.0**：日期窗口改按归一化本地日期过滤；多源融合改为"高优先级铺底 + 低优先级填空隙"；`iterparse` 定期 `clear()` 根治内存增长；时间解析先剥离时区再取数字；熔断新增覆盖率维度；单源损坏不再终止全局。
- **v16.3.2**：解析中断不再谎报"解析完毕"；本地时区 ≠ +0800 时告警；时间缓存 `maxsize` 收敛（命中数不变，峰值内存 -27 MB）。
- **v16.4.0**（纯效率，判定门槛与日志关键字不变）：紧凑时间格式快路径 2.6×；XML 标签本地名提取缓存 1.65×；括号计数尾字符预检 3.5×；熔断判定提前到写盘前。15 万条实测 2.43s → 1.51s，输出 md5 一致。
- **v16.4.1**（三次深度审核）：修 P0 空标题 `IndexError` 导致整源解析中断；日期窗口统一取 +0800，修复设备非 +0800 时区下每天 08:00 后整天错位；区间重叠判定由 O(n) 全扫改 O(log n) 二分查邻居；无节目频道日志按配置顺序稳定输出。保留 `EPG_STRICT_PRIORITY=1` 回滚开关，可一键回到 v16.2.5 的"按天全有或全无"选源行为。
- **v16.4.7（跨天衔接）**：跨零点准入放宽到 23:55 后结束的节目（`[FIX-O1]`）；写盘新增 `_bridge_stop()` 吸收普通 5 分钟碎缝与跨零点 2 小时内衔接（`[FIX-O2]`），详见下方 2026-12-27 小节。
- **v16.4.8（跨天拆分）**：写盘阶段把跨零点节目在 00:00 拆为两条，次日续段标题加「（续）」，使次日列表开头直接看到该节目（`[FIX-O3]`），详见下方 2026-12-27 小节。
- **v16.5.0（冗余清理）**：移除内嵌 `DEFAULT_CHANNELS`，`channels.json` 成为唯一频道名单；占位标题提取为 `PLACEHOLDER_TITLE`，详见顶部 2027-01-02 小节。
- **经复核有意保留的行为**：`unescape_completely` 的多层反转义 —— 上游源数据常见双重转义，依赖此逻辑修正；对已正常解析的文本 `html.unescape` 是幂等的，不会引入额外漂移。占位节目生成策略自 v16.4.6 起由「仅频道全空时生成」扩展为「对窗口内所有未覆盖时段补占位」（见 `[FIX-N1]`），目的是修复凌晨空窗，属有意调整而非回归。

### `update_epg_only.sh`：v8.2.2 → v8.5.1

设计原则始终遵循：只增不减、全程降级、可观测优先。

- **首轮深度审核（P0/P1/P2，基于 v8.2.2**：
  - `P0-1` `exec` 的 `2>/dev/null` 永久吞掉全局 stderr。
  - `P0-2` 锁文件创建失败时静默终止（`exec` 是 special builtin，`||` 永不执行）。
  - `P1-1` 无法区分"本次新生成"与"上次遗留的旧文件"（假成功）。
  - `P1-2` 无磁盘空间预检，下载可能填满 `/tmp`（tmpfs）。
  - `P1-3` `pkill -P` 在 `kill -9` 之后调用，永远无效（顺序反了）。
  - `P1-4` Python 挂起时 TERM 无法中断脚本。
  - `P2-1` `find -delete` 回退路径不清理隐藏文件。
  - `P2-2` 自动 `chmod 700` 会静默改用户目录权限。
  - `P2-3` `chmod 644` 与 `700` 目录矛盾且无实际效果。
  - `P2-4` 日志轮转只留 500 行，无法回溯历史（改 2000 行）。
  - `P2-5` 未暴露 Python 侧回滚开关 `EPG_STRICT_PRIORITY`。
  - `P2-6` 挂载检查用 `grep` 匹配，脆弱。
  - `P2-7` 未预检 `curl` / `python3` / `flock` 依赖。
  - `P2-8` 输出体积无校验。
  - `P2-9` `verify_file_validity` 只看前 100 行（扩至 500 行）。
- **二次审核**：`A1` 中断时只杀直接子 shell，timeout/python3/curl 变孤儿继续运行 → 新增 `kill_orphans()`，按命令行特征清理任意深度后代（仅在中断时触发）；`A5` 子进程未返回退出码时日志误报"执行异常(退出码: 1)" → 区分"退出码已知"与"未获得退出码（信号中断/OOM）"；`A6` 软链检查未覆盖 `WORKDIR` 与 `LOG_FILE` → `WORKDIR` 若被换成软链则重建为真实目录，`LOG_FILE` 软链仅告警不阻断。
- **三次审核（v8.4.1**：`C0` `[可移植]` `( ... ) 200>&- &` 只有 ash/bash 认，dash 直接语法错误（`/bin/sh` 一旦不是 busybox ash，整个脚本连解析都过不去）→ 进子 shell 后先 `exec 200>&-` 再干活；`C1` 退出码文件为空时 `_py_rc` 变空串、`[ "" -eq 124 ]` 报 illegal number 并走错分支 → 统一回退为 1；`C2` `df/wc` 输出带前导空格或非数字时比较报 illegal number（stat 缺失时轻量分支误判）→ 数字净化后再比较；`C3` `/tmp` 可用空间增加非数字校验，取不到即跳过该项检查而非报错。
- **实机观察（v8.4.2）`B1` `[误报]`**：下载超时看门狗在正常完成时被自己的清理动作"抢跑"触发 —— `kill_timeout_watcher` 原先先杀 sleep，看门狗内的 `wait` 立即返回，抢在被 -9 之前落地 `.wd_fired` 标记，主流程据此误判超时。实测三次下载 4 秒内全部完成、总耗时 1.90 秒，日志却打出"下载超时"。修复两层：① 先 `-9` 看门狗本体再清 sleep；② 超时分支加结果校验 —— 三个源都已落地即视为无损失，不打告警也不扫描 `/proc` 杀进程。
- **v8.4.0**：SIGHUP 重载由"每个进程串行 sleep 1"改为"统发信号 → 等待一次 → 统一确认"（实机 2 个 rtp2httpd 进程：2s → 1s）；下载看门狗内联的 `/proc` 扫描改为复用 `_kill_matching`，获得"程序特征 + 路径特征"双重收敛避免误杀；源文件名常量化（下载与盘点两处不再各写一遍字面量）；移除 `cleanup` 中冗余的 `flock -u`（进程退出即释放锁）。

### `epgctl.py`：v0.1 → v0.9（新增控制层）

- **v0.2**：修 doctor 在"余量充足 + 今日已成功"路径的 `UnboundLocalError` 崩溃；移除 mtime 快路径（同秒重写/FAT 2 秒粒度会误判未刷新）；刷新判定改为 mtime 变新或窗口末端变远取或。
- **v0.3**：触发判据从"今日是否有产出"改为"距上次成功多久"——原判据每天 00:00 后恒为真，半夜连补耗光重试额度；新判据：余量 < 12h 同步 / < 8h 同步并告警 / 距上次成功 ≥ 36h 补跑 / 过 9:00 今日无产出补跑。
- **v0.4**：dry-run 真正只读（此前 `observe()` 会 `save_state()` 推后心跳基准）；去掉 state 中重复的 `observed` 嵌套结构。
- **v0.5（四次深度审核）**：产出不可用时 doctor 由"只告警"改为最高优先级触发自愈（受节流与每日上限约束）；state/baseline 损坏时按空状态重建；`crond` 存活判断改读 `/proc/<pid>/comm` 精确匹配（此前 `ps` 子串匹配会把命令行里提到 crond 的进程也算活）；删语义重叠的 `QUIET` 开关与永不命中的 `[ALERT]` 前缀。

> v0.5 的 `crond` 判活修复对应 2026-11-23 代码审查发现的 medium 问题：新增 `_ps_command_names()`，只取 `comm` 列精确匹配 `crond`，ps 完全不可用时返回 True 避免误报；6 个 monkeypatch 用例全部通过。

**设计原则（与 shell/python 的分工不同，本层只做控制，不做业务）**：
1. 状态与日志分离 —— 日志只给人看；判定一律读 `state.json`，绝不 grep 日志。
2. 单一健康度量 `remain` —— 数据窗口末端距现在的小时数，所有失败最终都归约为它变小。
3. 数据驱动触发 —— 触发同步的依据是"余量不够了 / 今日尚无产出"，而不是时钟。
4. 相对基线门禁 —— 与近 N 次自身中位数比较，源侧缓慢退化也能被抓到。

本版为增量迁移第一步：下载与融合仍由 `update_epg_only.sh` / `clean_epg_only.py` 完成，本脚本只负责观测产出、维护状态、做出决策；判定门槛全部为「只增告警」，不接管发布，即使本脚本出错也不影响既有流程。

**命令契约**：`status` 看全貌 / `observe` 观测产出并刷新 state（不触发同步）/ `doctor` 观测 + 决策 + 按需触发同步 + 告警（cron 心跳入口）；`EPG_DRY_RUN=1` 只打印决策不真正执行；退出码 `0`=正常、`1`=已写告警。

### 2026-12-12 事后审计修复（2 medium + 2 low）

针对 12-04 发布提交 `11eded1` 的深度审计，四个发现全部修复：

- **`update_epg_only.sh` v8.4.2 → v8.4.3（`B3` [回归]）**：成功判定的前后快照硬依赖 `stat -c`；设备缺 `stat` 时前后快照都是 `"none"`、`_mtime=0`，Python 即使写成功也被判成"未变化"而误报失败——与 12-03 现场靠安装 `coreutils-stat` 才绕过的故障同源，而 v8.2.1 的 `[ -s ]` 判定并不依赖 stat，属本次引入的回归。现改为：依赖预检补 `stat`（缺失仅告警不阻断），快照统一走 `_epg_snapshot()`——stat 可用取 `inode.mtime.size`，缺失降级到 `cksum+size` 指纹，连 cksum 都没有再退到纯 size。实测 stat 失效下"文件稳定/内容变化/原子替换/文件缺失"四类用例全部通过。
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
- **`[FIX-N2]` 频道关键词匹配**：新增 `KEYWORD_CHANNELS` + `_is_keyword_candidate` + `_apply_keyword_channels`，把上游改名后的 `中国教育4 / 中国教育电视台4 / CETV-4 / 中国教育四` 归并到 `CETV4`、`江苏教育*` 归并到 `江苏教育`、`CGTN英语 / CGTN English` 归并到 `CGTN`；整源读完后再归并，同名目标已有真实节目时优先，多候选告警取最短名。
- **`[FIX-N3]` 垃圾标题过滤补充 `未能提供节目`**。
- **`[FIX-M4]` 部分重叠裁剪保留（最终版）**：采用 v16.4.6 原稿带 `_free_part` 的 `merge_pools`，低优先级节目与更高优先级部分重叠时裁剪让位，剩余片段 ≥15 分钟则保留，避免整条节目丢失；`STRICT_PRIORITY` 仍按 `start.date()` 分天选层。三份上游数据对比实测：带裁剪版真实节目 5701 条 / 占位 202 条，无裁剪版 5677 条 / 占位 221 条（两版均无空档与重叠，无裁剪版丢失的 24 条节目被占位补上，表面正常实际少节目）。
- **测试同步更新**：采用用户最终版 `openwrt-epg-sync-fixed.zip` 的 `tests/test_fixes.py`（15 个用例），含 `test_partial_day_is_filled`、`test_overlapping_lower_priority_is_clipped`、`test_keyword_channels`、`test_interleaved_source` 与裁剪后的融合预期，**15/15 通过**。
- **版本号统一**：代码文件头、运行日志、XML `generator-info-name` 与本文档一致 — `update_epg_only.sh` v8.5.1、`clean_epg_only.py` v16.4.6、`epgctl.py` v0.9；GitHub 国际版与 Gitee 国内版共用同一内核，仅默认数据源域名与托管标识不同，可通过 `EPG_SOURCE_MODE=cn|github` 随时切换。

### 2026-12-26 无产出补跑推迟至 12:00（`epgctl.py` v0.8 → v0.9）

- 实机连续几天观察发现上游数据更新较迟：原先 `DAILY_DUE_HOUR=9`（部分部署用 `EPG_DUE_HOUR=10`），上午过早判定「今日无产出」并补跑，会把尚未更新的旧数据记为「今日已成功产出」，中午后的真正更新反而不触发。
- 默认 `DAILY_DUE_HOUR` 由 `9` 调整为 `12`，仍可通过 `EPG_DUE_HOUR` 覆盖；`STALE_GAP_HOURS=36`、`REMAIN_SYNC_HOURS=12` 等其余触发条件不变。

### 2026-12-26 源 C 国内 gzip 地址自动解压（`update_epg_only.sh` v8.5.1 补丁）

- 源 C 的两个国内地址（`gitee.com/taksssss/tv/raw/main/epg/51zmt.xml.gz`、`epg.51zmt.top:8000/e.xml.gz`）实测均返回 gzip 数据（魔数 `1f 8b`），但保存名为不带 `.gz` 的 `epg_c.xml`；`verify_file_validity` 按明文 XML 检查前 500 行，必然拒绝，导致两个国内源实际用不上、只能退回 GitHub raw。
- `smart_download()` 在 curl 成功后、`verify_file_validity` 之前增加判断：目标文件名非 `*.gz` 且 `gzip -t` 通过时，先 `gzip -dc` 解压覆盖临时文件再校验。
- 验证：两地址解压后均为 1,092,125 B 明文 XML，前 500 字节含 `<?xml` 与 `<tv`，满足 `_min_size=51200`；模拟 gzip 数据经 `smart_download` 自动解压落盘成功（rc=0），明文 XML 回归通过，修复前直接校验 gzip 文件返回 rc=1。

### 2026-12-26 `CGTN` 关键词归并（`clean_epg_only.py` v16.4.6 补丁）

- 实机日志显示源齐全后仍有 4 个空台：`CGTN`、`江苏新闻`、`盐城1套`、`盐城2套`。核查三源 `<channel>`：上游没有名为 `CGTN` 的频道，B 源以 `CGTN英语` 提供 85 条节目；另三个台在三源中完全缺失。
- 按 CETV4 / 江苏教育同样的方式，在 `KEYWORD_CHANNELS` 增加 `"CGTN": re.compile(r'CGTN[\s\-]?(?:英语|English)', re.IGNORECASE)`，只归并英语主频道，不影响 `CGTN俄语/法语/西班牙语/纪录`。
- 三源实测：`CGTN` 补回 85 条节目，真实节目 5742 → 5827，空台 4 → 3（仅剩 `江苏新闻`、`盐城1套`、`盐城2套`），覆盖率 82/86 (95.3%) → 83/86 (96.5%)；15/15 单测通过。

### 2026-12-26 双库统一版本号与默认源拆分

- GitHub 国际版与 Gitee 国内版统一到同一基准：`update_epg_only.sh` v8.5.1、`clean_epg_only.py` v16.4.6、`epgctl.py` v0.9，`clean_epg_only.py` / `epgctl.py` / `channels.json` / `tests/test_fixes.py` / `CHANGELOG.md` 等文件逐字节一致，双库版本号与全部修复完全同步。
- 唯一差异是默认数据源域名与托管标识：GitHub 版默认 `EPG_SOURCE_MODE=github`（12-04 原始地址），Gitee 版默认 `EPG_SOURCE_MODE=cn`（国内直连优先）。两版共用双向切换分支，`EPG_SOURCE_MODE=cn|github` 在任一版本均可互切。
- `EPG_SOURCE_MODE` 切换时同时覆盖 A/B/C 三源，避免国际版切 `cn` 后 B/C 仍走 GitHub raw。

### 2026-12-27 跨天衔接优化（`clean_epg_only.py` v16.4.6 → v16.4.7）

- **`[FIX-O1]` 跨零点准入放宽**：`process_source_file` 中 `crosses_in` 的结束条件由 `window_start < dt_stop` 改为 `dt_stop >= window_start - timedelta(minutes=5)`，把上游按天切在 23:55~24:00 之间结束的节目也纳入窗口；23:54 及更早结束的仍排除。
- **`[FIX-O2]` 写盘碎缝桥接**：新增 `_bridge_stop(start, stop, next_start)`，在写盘阶段把 ≤5 分钟的普通空隙并给上一条；若上一条结束落在次日零点前 5 分钟内（上游按天切分），允许最多 2 小时衔接至下一条，否则收口到零点。避免跨天处出现大量「精彩节目」短占位。
- **测试同步**：更新 `test_keeps_only_programmes_reaching_into_window` 预期（新增「零点结束」纳入、「早结束」排除），新增 `test_bridge_stop_absorbs_midnight_gap`（含 2 小时边界断言），**16/16 通过**。
- **同日收紧（00:32，版本号不变）**：跨零点衔接上限曾由 2 小时收紧为 1 小时；`clean_epg_only.py` 仍为 v16.4.7，文件头、运行日志与 XML `generator-info-name` 均不变。该收紧于 00:47 由用户要求改回 2 小时（见下节）。
- **代码头保持精简**：不回退 v16.4.6 的 CGTN 关键词归并、`江苏休息` 错别字别名删除等既有修复。

### 2026-12-27 跨天拆分重写（`clean_epg_only.py` v16.4.7 → v16.4.8）

- **`[FIX-O3]` 00:00 拆分跨零点节目**：写盘循环在 `spans.append((c_start, final_stop))` 之后取次日零点 `midnight`；当 `final_stop > midnight` 时不再输出单条跨越零点的 `<programme>`，而是拆成两条：
  - `[c_start, midnight]` 保留原标题；
  - `[midnight, final_stop]` 标题追加「（续）」，使次日节目列表开头能直接看到延续节目。
  - `spans` 仍记录完整区间，因此两段之间不会被插入「精彩节目」占位。
- **同日改回 2 小时（00:47，版本号不变 v16.4.8）**：按用户要求把 `_bridge_stop` 跨零点衔接上限由 1 小时改回 2 小时；同步更新精简文件头契约行、函数 docstring 与 `test_bridge_stop_absorbs_midnight_gap` 边界断言（恰好 2 小时衔接、超过 2 小时不衔接），文件头、运行日志与 XML `generator-info-name` 仍为 v16.4.8。
- **测试同步**：新增 `test_cross_midnight_programme_is_split_at_zero` 验证两条输出的时间边界与「（续）」标题，文件头、运行日志与 XML `generator-info-name` 统一升至 v16.4.8，文件头保持精简。
- **并入修正包测试套件（00:55，版本号不变 v16.4.8）**：采纳 `openwrt-epg-sync-fixed/tests/test_fixes.py` 新增的 `Bridge`（零点切分与碎缝）、`AfterMidnightSync`（零点后同步保住被截断电影）、`SplitAtMidnight`（桥接后写盘拆两条并加「（续）」）三组用例，同时保留原有的 23:54 负例与 2 小时边界断言，共 **20/20 通过**；仅测试变更，逻辑代码不变。
- **不回退既有修复**：CGTN 关键词归并、「江苏休息」错别字别名删除等均保留。

---

## 五、沉淀的经验原则

1. **架构分工**：日志只给人看，判定一律读 `state.json`；`epgctl` 只做控制不接管发布，即使它出错也不影响既有流程。
2. **升级兼容性**：只增不减、全程降级、可观测优先；任何新限制默认只告警不阻断，并留一键回滚开关。
3. **时区一致性**：节目时间与日期窗口必须同一把尺子（+0800），否则静默错位一整天。
4. **误报排查**：先看"报错类型变化"而非"有没有报错"；例如 `refused → timeout` 才是防火墙放通的信号。
5. **备份完整性**：备份/恢复要从原始镜像挖 crontab、rc.local、自定义 nft 脚本，简化版导出会漏掉控制层文件。
6. **数据源合规**：项目只提供同步与转换环境，不托管/修改/分发版权 EPG 数据，用户需遵守数据源条款。

---

## 六、历史归档：首次发布内容（2026-12-04）

- 更新 `update_epg_only.sh` → v8.4.2
- 更新 `clean_epg_only.py` → v16.4.1
- 新增 `epgctl.py` v0.5、`channels.json`
- 新增 `CHANGELOG.md`（本文）
- 更新 `README.md`：改为三层架构说明、修正 cron 示例、补充 `coreutils-stat` / `coreutils-timeout` 依赖、补充状态与回滚开关说明
- 新增 `.gitignore`：忽略 `epg_sync.log`、`epg_state.json` 等运行时产物
