#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
epgctl.py —— EPG 调度控制层 v0.9

变更：
  v0.9（上游更新延迟适配）
   16. [D1] DAILY_DUE_HOUR 默认值 9 → 12（仍可用 EPG_DUE_HOUR 覆盖）：
       实机观察上游数据更新较迟，9~11 点抢先补跑会把尚未更新的旧数据
       记为"今日已成功产出"，导致中午后的真正更新不再触发；推迟到 12:00。
  v0.8（融合优化 [FIX-M4/M5/M6]，配套 tests/test_fixes.py）
   13. [M4] TARGET 兼容 TARGET_EPG_PATH（优先级 EPG_TARGET > TARGET_EPG_PATH > 默认），
       与 shell 侧路径规则一致。
   14. [M5] scan() 的 remain_hours 改用各频道真实最晚结束时间的 median_low，
       避免单个超长频道掩盖其他频道断更。
   15. [M6] cmd_doctor 每日尝试上限：产出可用即停手，余量低时每天只告警一次；
       仅产出不可用时才越上限重试。
  v0.7（事后审计 low，详见 openwrt-epg-sync-审计报告.md L4）
   12. [P2] state 的 baseline.progs/coverage 内部类型未校验：合法 JSON 里若为
       字符串/混合类型，median() 与大小比较抛 TypeError，doctor 以 rc=1 退出
       且写不出状态。新增 _sanitize_baseline()，在 load_state 唯一入口与
       baseline_deviation 就地双重清洗，非数字样本一律丢弃。
  v0.6（事后审计，详见 openwrt-epg-sync-审计报告.md M2）
   11. [P1 资源泄漏] run_sync 超时原用 subprocess.run(timeout=900)，超时只向直接
       子 shell 发 SIGKILL：shell 的 EXIT trap 捕获不到，内部后台 python3/curl
       变孤儿延迟写盘却不发 SIGHUP —— "磁盘已更新、服务内存仍旧数据"。
       现改为 Popen + start_new_session 建独立进程组，超时梯度终止整组（TERM→KILL）。
  v0.5（四次深度审核）
    7. [P1 逻辑] doctor 在"产出不可用"时只告警就退出，从不尝试同步 ——
       产出文件被误删 / U 盘掉线这类恰恰最需要自愈的情形，只能干等人工发现。
       现把产出不可用作为最高优先级触发条件（仍受节流与每日上限约束）。
    8. [P2] state/baseline 损坏（非 dict）时 setdefault 会抛 AttributeError，
       使心跳以 rc=1 退出且再也写不出状态；现一律按空状态重建。
    9. [P2] crond 存活判断改为读 /proc/<pid>/comm（精确匹配进程名），
       不再用 ps 输出做子串匹配 —— 后者会把"命令行里提到 crond"的进程也算活。
   10. [冗余] QUIET 开关与 QUIET_LOG_GAP 语义重叠，删 QUIET，
       QUIET_LOG_GAP<=0 即表示静默；log() 里永不命中的 "[ALERT]" 前缀一并删除。
  v0.4（实机稳态后清理）
    5. dry-run 真正只读：此前 observe() 会照常 save_state()，把 last_seen 刷成当前
       时刻 —— 手动 dry-run 一次就把"心跳停摆自检"的基准推后，crond 若在 dry-run
       之后才死，停摆告警要晚几小时才响。现 save_state() 在 DRY_RUN 下整体短路。
    6. 去掉 state 里的 observed 嵌套结构：它与顶层的 size/progs/coverage/window_* 等
       字段完全重复（早期多存的一份）。观测结果一律平铺在顶层，旧 state 中的
       observed 键在加载时丢弃。status 在观测失败时显式标明数据是上一次的。
  v0.2（相对 v0.1）
    1. [P0] doctor 在最常见的路径（余量充足 + 今日已成功）会因 skipped 未初始化而
       UnboundLocalError 崩溃 —— 心跳将每次都以 rc=1 退出且写不出状态，已修复并加异常兜底。
    2. 移除 mtime 快路径：它只省 0.01 秒，却会在"同一秒内重写"或"FAT 系文件系统
       mtime 粒度 2 秒"时跳过扫描，把真实刷新误判为未刷新。改回每次全量扫描。
    3. 刷新判定改为 mtime 变新 或 窗口末端变远，二者取或。
  v0.3（实机部署后由 dry-run 暴露）
    4. 触发判据由"今日是否有产出"改为"距上次成功产出多久"：原判据每天一过 00:00
       就恒为真，会在半夜连补数次并提前耗光当日重试配额，早上那次真失败时反而没额度。
       新判据：余量 < 12h 同步 / < 8h 同步并告警；距上次成功 ≥ 36h 补跑；
       过了 9:00 今日仍无产出（= 每日定时那次没兑现）补跑。

设计原则（与既有 shell/python 的分工不同，本层只做控制，不做业务）：
  1. 状态与日志分离      —— 日志只给人看；判定一律读 state.json，绝不 grep 日志
  2. 单一健康度量 remain —— 数据窗口末端距现在的小时数，所有失败最终都归约为它变小
  3. 数据驱动触发        —— 触发同步的依据是"余量不够了/今日尚无产出"，而不是时钟
  4. 相对基线门禁        —— 与近 N 次自身中位数比较，源侧缓慢退化也能被抓到

本版为增量迁移第一步：下载与融合仍由既有 update_epg_only.sh / clean_epg_only.py 完成，
本脚本只负责观测产出、维护状态、做出决策。判定门槛全部为"只增告警"，
不接管发布，因此即使本脚本出错，既有流程也不受影响。

用法：
  epgctl.py status              # 一条命令看全貌
  epgctl.py observe             # 观测产出并刷新 state（不触发同步）
  epgctl.py doctor              # 观测 + 决策 + 按需触发同步 + 告警（cron 心跳入口）
  EPG_DRY_RUN=1 epgctl.py doctor # 只打印决策，不真正执行同步

退出码：0=正常  1=已写告警
"""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from statistics import median, median_low

# ---------------- 配置（均可用环境变量覆盖） ----------------
# 产出的 programme 时间戳恒为 +0800，判定时区必须与之对齐，否则余量会整体差 8 小时
TZ = timezone(timedelta(hours=8))

# [FIX-M4] 与 shell 侧路径优先级一致：EPG_TARGET > TARGET_EPG_PATH > 默认值
TARGET = (os.environ.get("EPG_TARGET") or os.environ.get("TARGET_EPG_PATH")
          or "/mnt/sda1/epg_mini.xml")
STATE_PATH = os.environ.get("EPG_STATE", "/root/iptv/epg_state.json")
LOG_PATH = os.environ.get("EPG_LOG", "/root/iptv/epg_sync.log")
SYNC_CMD = os.environ.get("EPG_SYNC_CMD", "/root/iptv/update_epg_only.sh")
DRY_RUN = os.environ.get("EPG_DRY_RUN", "0") == "1"

REMAIN_SYNC_HOURS = float(os.environ.get("EPG_REMAIN_SYNC", "12"))    # 低于此值：触发同步
REMAIN_ALERT_HOURS = float(os.environ.get("EPG_REMAIN_ALERT", "8"))   # 低于此值：同步并告警
# 触发判据按"距上次成功产出多久"计算，而不是"今日是否有产出"：
# 后者每天一过 00:00 就恒为真，会在半夜连补数次并把当日重试配额提前耗光，
# 等每天早上那次真失败时反而没额度了。
# 阈值须大于同步周期：每日 8:00 成功时，次日 04:00 的 gap 已有 20h，
# 阈值取 20 会在正常节奏里白白多跑一次；取 36 则只在连续失手一天后才兜底。
STALE_GAP_HOURS = float(os.environ.get("EPG_STALE_GAP", "36"))   # 距上次成功产出超过此值：补跑
DAILY_DUE_HOUR = int(os.environ.get("EPG_DUE_HOUR", "12"))       # 过了此钟点今日仍无产出：补跑
                                                                 # （上游更新较迟，12:00 兜底检查）
ATTEMPT_MIN_GAP = int(os.environ.get("EPG_ATTEMPT_GAP", "3600"))      # 两次尝试最小间隔（秒）
MAX_ATTEMPTS_PER_DAY = int(os.environ.get("EPG_MAX_ATTEMPTS", "4"))   # 每日主动尝试上限（防骚扰源）
SYNC_TIMEOUT_SEC = int(os.environ.get("EPG_SYNC_TIMEOUT", "900"))
BASELINE_KEEP = 7             # 基线样本保留次数
BASELINE_MIN_SAMPLES = 3      # 少于此数不做偏离判定（冷启动不误报）
PROG_DROP_RATIO = 0.70        # 节目数低于基线中位数的此比例：告警
COV_DROP_RATIO = 0.80         # 覆盖率低于基线中位数的此比例：告警
HEARTBEAT_STALE_SEC = 3 * 3600  # 距上次心跳超过此值：说明调度层可能已停摆
# 无事时的心跳摘要间隔（秒）；<=0 表示完全静默，不再另外需要开关
QUIET_LOG_GAP = int(os.environ.get("EPG_QUIET_LOG_GAP", str(6 * 3600)))

PLACEHOLDER = "精彩节目".encode("utf-8")

# <programme start="20261021080000 +0800" stop="..." channel="CCTV1">
#   <title lang="zh">节目名</title>
# </programme>
# 时间戳定长 14 位，字典序等于时间序，故扫描阶段只比字符串，末尾才转 datetime。
_PROG_RE = re.compile(
    rb'<programme\s+start="(\d{14})[^"]*"\s+stop="(\d{14})[^"]*"\s+channel="([^"]*)"[^>]*>\s*'
    rb'<title[^>]*>([^<]*)</title>'
)


def _now():
    return datetime.now(TZ)


def _fmt(dt=None):
    return (dt or _now()).strftime("%Y-%m-%d %H:%M:%S")


def _stamp(digits: bytes) -> datetime:
    s = digits.decode()
    return datetime(int(s[0:4]), int(s[4:6]), int(s[6:8]),
                    int(s[8:10]), int(s[10:12]), int(s[12:14]), tzinfo=TZ)


def log(msg: str):
    line = f"[{_fmt()}] {msg}"
    print(line)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    # 同时进 syslog：告警不再埋在日志里，logread 可直接看到
    if msg.lstrip().startswith(("⚠️", "❌")):
        try:
            subprocess.run(["logger", "-t", "epgctl", msg],
                           timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass


def alert(msg: str):
    log(f"⚠️ [ctl] {msg}")


# ---------------- 观测：从产出文件直接得出全部健康指标 ----------------
def scan(path: str) -> dict:
    if not os.path.exists(path):
        return {"ok": False, "reason": "产出文件不存在"}

    with open(path, "rb") as f:
        data = f.read()

    progs = 0
    ch_all, ch_real = set(), set()
    t_min = t_max = None
    ch_end = {}                           # [FIX-M5] 各频道真实节目的最晚结束时间
    for m in _PROG_RE.finditer(data):
        s, e, ch, title = m.group(1), m.group(2), m.group(3), m.group(4)
        ch_all.add(ch)
        if title == PLACEHOLDER:          # 占位只是防播放端空白，不算真实余量
            continue
        progs += 1
        ch_real.add(ch)
        if ch not in ch_end or e > ch_end[ch]:
            ch_end[ch] = e
        if t_min is None or s < t_min:
            t_min = s
        if t_max is None or e > t_max:
            t_max = e

    st = os.stat(path)
    info = {
        "ok": True,
        "size": st.st_size,
        "mtime": int(st.st_mtime),
        "channels": len(ch_all),
        "progs": progs,
        "coverage": (len(ch_real) / len(ch_all)) if ch_all else 0.0,
    }
    if t_max is None:
        info.update(window_start=None, window_end=None, remain_hours=0.0)
    else:
        end = _stamp(t_max)
        info.update(window_start=_fmt(_stamp(t_min)), window_end=_fmt(end),
                    # [FIX-M5] 用各频道最晚结束时间的低中位数，避免单个超长频道掩盖其他频道断更
                    remain_hours=max(0.0, (_stamp(median_low(ch_end.values())) - _now())
                                     .total_seconds() / 3600.0))
    return info


# ---------------- 状态 ----------------
def _sanitize_baseline(st: dict):
    """把 baseline.progs / baseline.coverage 规整为"仅含数字的列表"。

    [FIX-C3] v0.5 只校验了顶层是 dict 和 baseline 本身是 dict，漏了内部结构：
      {"baseline": {"progs": "abc", "coverage": "def"}} 这类合法 JSON 会让
      median("abc") 返回字符、med_p > 0 触发 str/int 比较 TypeError，
      doctor 遂以 rc=1 退出且再也写不出状态；status 的 len(base.get(...))
      也会在字符串上抛异常。此处在唯一入口 load_state 统一清洗一次，
      status / observe / doctor 三条路径全部覆盖。
    规则：非 dict 的 baseline 按空基线重建；两项样本非 list 或含非数字元素时
    丢弃坏值（保留数值元素），宁可样本不足不判定，也不让心跳崩掉。
    """
    base = st.get("baseline")
    if not isinstance(base, dict):
        st["baseline"] = {}
        return
    for key in ("progs", "coverage"):
        val = base.get(key)
        if not isinstance(val, list):
            base[key] = []
            continue
        clean = [v for v in val if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if len(clean) != len(val):
            base[key] = clean


def load_state() -> dict:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        return {}
    # [FIX-B8] state 可能被写坏（半截 JSON 由 json.load 拦住，但 "[...]" 或 "\"x\""
    # 这类合法 JSON 会一路带进来，后续 .get/.pop/.setdefault 全崩，
    # 心跳从此每次 rc=1 且再也写不出状态 —— 坏状态一律按空状态重建。
    if not isinstance(st, dict):
        return {}
    st.pop("observed", None)      # v0.4 起观测结果一律平铺在顶层，丢弃历史嵌套副本
    _sanitize_baseline(st)        # [FIX-C3] 第三层：baseline 内部字段类型校验
    return st


def save_state(st: dict):
    if DRY_RUN:
        # dry-run 语义是"只读，不落盘"。此前会照常写入，把 last_seen 刷成当前时刻，
        # 从而推后心跳停摆自检的基准 —— crond 若在 dry-run 之后才死，告警会迟到。
        return
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


def observe() -> dict:
    """刷新 state 并返回 (state, 本次是否检出新产出)

    每次都全量扫描：近 1MB 的 XML 实测 0.05 秒，一天 48 次心跳合计约 2.4 秒。
    刻意不做 mtime 快路径缓存 —— 它省下的时间可忽略，却会在"同一秒内重写"
    或"U 盘 FAT 系文件系统 mtime 粒度仅 2 秒"时跳过扫描，把真实刷新判成未刷新。
    """
    st = load_state()
    st["last_seen"] = _fmt()

    obs = scan(TARGET)
    if not obs["ok"]:
        # 失败时保留上一次的 size/progs 等字段供 status 展示，仅把 ok 置否并记录原因；
        # remain_hours 归零使后续判据必然要求同步
        st.update(ok=False, reason=obs["reason"], remain_hours=0.0)
        save_state(st)
        return st, False

    # 刷新判定三者取或：mtime 变新 / 窗口末端变远 / 文件大小变化。
    # 仅比 mtime 会在"同一秒内重写"时漏判（mtime 是整秒，且 FAT 系 U 盘粒度达 2 秒），
    # 补上后两者兜底：产出被重写时，窗口末端或大小几乎必然会变。
    refreshed = (obs["mtime"] > st.get("mtime", 0)
                 or obs["window_end"] != st.get("window_end")
                 or obs["size"] != st.get("size"))

    st.update(ok=True, reason=None, size=obs["size"], mtime=obs["mtime"],
              remain_hours=obs["remain_hours"], window_start=obs["window_start"],
              window_end=obs["window_end"], progs=obs["progs"],
              channels=obs["channels"], coverage=obs["coverage"])

    if refreshed or "last_success" not in st:
        # 新产出（或首次观测）：记为一次成功样本并纳入基线
        st["last_success"] = _fmt(datetime.fromtimestamp(obs["mtime"], TZ))
        st["last_success_date"] = st["last_success"][:10]
        base = st.get("baseline")
        if not isinstance(base, dict):        # [FIX-B8] 同上，坏数据按空基线重建
            base = {}
        base.setdefault("progs", [])
        base.setdefault("coverage", [])
        st["baseline"] = base
        if refreshed:
            # 异常样本同样纳入：中位数天然抗单点污染，且若连续多日维持低位
            # 则基线自动下移、停止告警 —— 即"持续的新常态不再刷屏"，无需额外规则
            base["progs"] = (base["progs"] + [obs["progs"]])[-BASELINE_KEEP:]
            base["coverage"] = (base["coverage"] + [round(obs["coverage"], 4)])[-BASELINE_KEEP:]
        st["fail_streak"] = 0
    save_state(st)
    return st, refreshed


def hours_since_success(st: dict) -> float:
    """距上次成功产出多少小时；从未成功过返回无穷大（立即需要同步）"""
    try:
        last = datetime.strptime(st.get("last_success", ""), "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)
    except ValueError:
        return float("inf")
    return max(0.0, (_now() - last).total_seconds() / 3600.0)


def baseline_deviation(st: dict) -> list:
    """相对基线的偏离告警；样本不足时不判定，避免冷启动误报"""
    # [FIX-C3] 双重保险：load_state 入口已清洗一次；这里再就地防御，覆盖
    # 直接传入未经 load_state 的 st（如 observe 内部链路）的场景。
    _sanitize_baseline(st)
    base = st["baseline"]
    progs_hist, cov_hist = base.get("progs", []), base.get("coverage", [])
    if len(progs_hist) < BASELINE_MIN_SAMPLES:
        return []
    warns = []
    med_p, med_c = median(progs_hist), median(cov_hist)
    progs_now, cov_now = st.get("progs", 0), st.get("coverage", 0)
    if med_p > 0 and progs_now < med_p * PROG_DROP_RATIO:
        warns.append(f"真实节目 {progs_now} 低于基线中位数 {med_p:.0f} 的 "
                     f"{PROG_DROP_RATIO:.0%}（近 {len(progs_hist)} 次中位数）")
    if med_c > 0 and cov_now < med_c * COV_DROP_RATIO:
        warns.append(f"覆盖率 {cov_now:.1%} 低于基线中位数 {med_c:.1%} 的 "
                     f"{COV_DROP_RATIO:.0%}")
    return warns


# ---------------- 动作 ----------------
def _shell() -> list:
    return ["busybox", "ash"] if shutil.which("busybox") else ["sh"]


def _kill_process_group(proc: subprocess.Popen, timeout=SYNC_TIMEOUT_SEC):
    """超时后终止子进程所在的整个进程组。

    [FIX-C2] 原实现 subprocess.run(timeout=) 在超时时只对直接子 shell 发 SIGKILL：
      - shell 的 EXIT trap（kill_orphans）捕获不到 SIGKILL，内部后台的
        timeout/python3/curl 全部变成孤儿继续运行；
      - 这些孤儿可能延迟写入 EPG_TARGET，却不发 SIGHUP —— 结果是磁盘已更新、
        rtp2httpd 内存里仍是旧数据，且本次还被判为"同步失败"。
    现在用 start_new_session=True 让同步脚本自成进程组（pgid == 其 pid），
    超时时对本组做 TERM → 宽限 → KILL 的梯度终止，与 shell 侧 kill_orphans 同策略，
    确保后台进程一并退出，不留孤儿。
    """
    try:
        pgid = os.getpgid(proc.pid)          # start_new_session 下等于 proc.pid
    except ProcessLookupError:
        return                               # 进程已自行退出
    except (OSError, AttributeError):
        pgid = proc.pid                      # 某些平台不支持 getpgid，回退到 pid

    def _signal_group(sig):
        # 非 POSIX 平台（如 Windows）没有 killpg，直接回退到杀子进程。
        if not hasattr(os, "killpg"):
            try:
                proc.send_signal(sig)
            except OSError:
                pass
            return
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            pass
        except OSError:
            try:
                proc.send_signal(sig)        # 最后回退：至少干掉直接子 shell
            except OSError:
                pass

    # Windows 的 signal 模块没有 SIGKILL，用 SIGTERM 的数值兜底（POSIX 下为 9）
    _sigkill = getattr(signal, "SIGKILL", 9)
    for sig, grace in ((signal.SIGTERM, 3), (_sigkill, None)):
        _signal_group(sig)
        if grace is None:
            break
        try:
            proc.wait(timeout=grace)
            return                           # 组内已全部退出
        except subprocess.TimeoutExpired:
            continue                         # 仍有存活，升级到 SIGKILL


def run_sync(st: dict):
    """返回 True/False=同步后产出是否刷新；None=dry-run 未执行。
    判定以"产出是否刷新"为准，不以退出码为准
    （既有主脚本抢不到锁时会 return 0，看似成功实则什么都没干）。"""
    if DRY_RUN:
        log(f"ℹ️ [ctl] dry-run：跳过执行 {SYNC_CMD}")
        return None          # 未真正执行，不做成败判定
    if not os.path.exists(SYNC_CMD):
        alert(f"同步脚本不存在: {SYNC_CMD}")
        return False

    st["last_attempt"] = int(time.time())
    st["attempts"] = st.get("attempts", 0) + 1
    save_state(st)
    log(f"🔁 [ctl] 触发同步: {SYNC_CMD}")
    # [FIX-C2] 用 Popen + start_new_session 建立独立进程组，超时时对整组梯度终止，
    # 避免子 shell 被 SIGKILL 后其内部 python3/curl 变孤儿延迟写盘却不发 SIGHUP。
    _proc = None
    try:
        with open(LOG_PATH, "ab") as f:
            _proc = subprocess.Popen(_shell() + [SYNC_CMD], stdout=f, stderr=subprocess.STDOUT,
                                     start_new_session=True)
            _proc.wait(timeout=SYNC_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        alert(f"同步执行超过 {SYNC_TIMEOUT_SEC}s 未完成，已终止整个子进程组")
        _kill_process_group(_proc)
        return False
    except OSError as e:
        alert(f"同步执行失败: {e}")
        if _proc is not None and _proc.poll() is None:
            _kill_process_group(_proc)
        return False

    st2, refreshed = observe()
    st.update(st2)
    return refreshed


def _ps_command_names():
    """通过 ps 取"纯进程名"列表；取不到返回 None。

    必须让 ps 只输出 comm 列，而不是默认的整行（PID/TTY/TIME/CMD）。
    整行里做子串匹配正是 [FIX-B9] 要修掉的误判来源：`grep crond`、
    编辑器命令行、本脚本日志里提到 crond 都会被算成存活。
    """
    for args in (["ps", "-o", "comm="], ["ps", "-eo", "comm="], ["ps", "-o", "comm"]):
        try:
            out = subprocess.run(args, capture_output=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        names = [line.strip() for line in out.splitlines() if line.strip()]
        names = [n for n in names if n.upper() != b"COMMAND"]   # 兼容带表头的变体
        if names:
            return names
    return None


def crond_alive() -> bool:
    """进程名精确匹配 crond。

    [FIX-B9] 原实现在 ps 全量输出里做子串匹配，"命令行里恰好提到 crond"的
    进程（grep/编辑器/本脚本自身的日志）都会让它误判为存活。
    主路径读 /proc/<pid>/comm 精确比对；扫不到 /proc 才退回 ps，
    且回退同样只取 comm 列做精确比对（此前这里仍用整行子串，等于没修全）。
    两种手段都不可用时返回 True —— 查不到就不告警，避免误报。
    """
    try:
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            try:
                with open(f"/proc/{entry}/comm", "rb") as f:
                    if f.read().strip() == b"crond":
                        return True
            except OSError:
                continue
        return False       # /proc 可读但未找到：确实没有 crond
    except OSError:
        pass
    names = _ps_command_names()
    if names is None:
        return True        # ps 也拿不到可靠信息：查不到就不告警
    return any(n == b"crond" or n.endswith(b"/crond") for n in names)


# ---------------- 子命令 ----------------
def cmd_status(_args):
    st = load_state()
    if not st:
        print("尚无状态，先运行: epgctl.py observe")
        return 0
    print(f"产出文件 : {TARGET}")
    if st.get("ok") is False:
        print(f"⚠️ 观测   : 上次观测失败（{st.get('reason')}），以下为上一次成功时的数据")
    print(f"文件信息 : {st.get('size', 0)} B ｜ 生成于 {st.get('last_success', '未知')}")
    print(f"数据窗口 : {st.get('window_start')} ~ {st.get('window_end')}")
    print(f"余量     : {st.get('remain_hours', 0):.1f} h"
          f"  (同步线 {REMAIN_SYNC_HOURS:.0f}h / 告警线 {REMAIN_ALERT_HOURS:.0f}h)")
    print(f"节目/覆盖: {st.get('progs', 0)} ｜ {st.get('coverage', 0):.1%}"
          f" ({st.get('channels', 0)} 频道)")
    base = st.get("baseline", {})
    print(f"基线样本 : {len(base.get('progs', []))} 次  (需 {BASELINE_MIN_SAMPLES} 次起判定偏离)")
    # 从未成功过时会得到 inf，直接格式化成 "inf" 不像人话
    since_ok = hours_since_success(st)
    since_ok_s = "从未成功" if since_ok == float("inf") else f"{since_ok:.1f}h"
    print(f"今日成功 : {'是' if st.get('last_success_date') == _now().strftime('%F') else '否'}"
          f" ｜ 距上次成功 {since_ok_s}（补跑线 {STALE_GAP_HOURS:.0f}h）")
    print(f"连续失败 : {st.get('fail_streak', 0)} ｜ 今日尝试 {st.get('attempts', 0)}/{MAX_ATTEMPTS_PER_DAY} 次")
    print(f"上次心跳 : {st.get('last_seen', '未知')}")
    return 0


def cmd_observe(_args):
    st, refreshed = observe()
    if not st.get("ok"):
        log(f"❌ [ctl] 观测失败: {st.get('reason')}")
        return 1
    log(f"✅ [ctl] 观测完成 ｜ 余量 {st['remain_hours']:.1f}h ｜ 节目 {st['progs']} ｜ "
        f"覆盖率 {st['coverage']:.1%} ｜ {'检出新产出' if refreshed else '产出未变化'}")
    for w in baseline_deviation(st):
        alert(w)
    return 0


def cmd_doctor(_args):
    # 心跳停摆自检必须在 observe 之前读：observe 会把 last_seen 刷成当前时刻
    prev_seen = (load_state() or {}).get("last_seen", "")
    st, _ = observe()
    rc = 0

    # 本脚本能被拉起，说明调度层此刻活着；但"距上次心跳过久"意味着中间断过，
    # 属于事后报告 —— crond 崩溃无法自愈，只能让人知道。
    try:
        hb_gap = (_now() - datetime.strptime(prev_seen, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)).total_seconds()
        if not DRY_RUN and hb_gap > HEARTBEAT_STALE_SEC:
            alert(f"距上次心跳已 {hb_gap/3600:.1f}h（> {HEARTBEAT_STALE_SEC/3600:.0f}h），"
                  f"期间调度层可能未执行，请检查 crond 与 crontab")
            rc = 1
    except ValueError:
        pass

    if not crond_alive():
        alert("crond 进程不存在，所有定时任务已失效，请检查 /etc/init.d/cron")
        rc = 1

    remain = st.get("remain_hours", 0.0)
    succeed_today = st.get("last_success_date") == _now().strftime("%F")
    since_ok = hours_since_success(st)     # 与上面的心跳间隔 hb_gap 是两回事，勿复用同名变量
    reasons = []
    need_sync = False
    skipped = False      # 因节流/次数上限而未同步；未同步且非跳过时才落心跳摘要

    # 判据优先级：产出不可用（等价余量 0）> 余量（物理需求）
    #             > 距上次成功（周期）> 今日该跑未跑（兜底每日定时那次）
    if not st.get("ok"):
        # [FIX-B1] 原实现只告警就 return 1，从不尝试同步：产出文件被误删、
        # U 盘掉线这类最需要自愈的情形反而只能干等人工发现。
        # 产出不可用等价于余量为 0，因此放在所有判据之前。
        alert(f"产出不可用: {st.get('reason')}")
        rc = 1
        need_sync = True
        reasons.append(f"产出不可用（{st.get('reason')}）")
    elif remain < REMAIN_ALERT_HOURS:
        need_sync = True
        reasons.append(f"数据余量 {remain:.1f}h 已低于告警线 {REMAIN_ALERT_HOURS:.0f}h")
    elif remain < REMAIN_SYNC_HOURS:
        need_sync = True
        reasons.append(f"数据余量 {remain:.1f}h 低于同步线 {REMAIN_SYNC_HOURS:.0f}h")
    elif since_ok >= STALE_GAP_HOURS:
        need_sync = True
        reasons.append(f"距上次成功产出已 {since_ok:.1f}h（≥ {STALE_GAP_HOURS:.0f}h）")
    elif not succeed_today and _now().hour >= DAILY_DUE_HOUR:
        need_sync = True
        reasons.append(f"今日尚无成功产出（已过 {DAILY_DUE_HOUR}:00）")

    # [FIX-M6] 每日尝试次数：源若真的挂了，一天重试 4 次足够覆盖瞬时故障，再多就是骚扰。
    # 只有产出不可用时才越过上限；仅余量偏低时照常停手，避免整晚反复同步和告警。
    today = _now().strftime("%F")
    if st.get("attempts_date") != today:
        st["attempts_date"], st["attempts"] = today, 0
        save_state(st)
    if need_sync and st.get("attempts", 0) >= MAX_ATTEMPTS_PER_DAY and st.get("ok"):
        msg = (f"今日已尝试 {st['attempts']} 次（上限 {MAX_ATTEMPTS_PER_DAY}），"
               f"余量 {remain:.1f}h，停止重试")
        # 余量过低仍要让人知道，但每天只告警一次
        if remain < REMAIN_ALERT_HOURS and st.get("cap_alert_date") != today:
            alert(msg)
            st["cap_alert_date"] = today
            save_state(st)
            rc = 1
        else:
            log(f"⏳ [ctl] {msg}")
        need_sync = False
        skipped = True

    last_attempt = st.get("last_attempt", 0)
    if need_sync and time.time() - last_attempt < ATTEMPT_MIN_GAP:
        waited = int((time.time() - last_attempt) / 60)
        log(f"⏳ [ctl] 需要同步但距上次尝试仅 {waited} 分钟"
            f"（节流 {ATTEMPT_MIN_GAP//60} 分钟），本次跳过")
        # 节流不能吞掉危险信号：余量已过告警线就必须让人知道
        # （产出不可用时上面已单独告警过，此处不再重复一条误导性的"余量 0.0h"）
        if remain < REMAIN_ALERT_HOURS and st.get("ok"):
            alert(f"数据余量 {remain:.1f}h 已低于告警线，且距上次尝试仅 {waited} 分钟未再重试")
            rc = 1
        need_sync = False
        skipped = True

    if not need_sync:
        # 心跳一天 48 次，无事时只在摘要间隔上落一条，避免把主日志冲成噪音
        if skipped:
            return rc
        # [FIX-B10] QUIET_LOG_GAP<=0 即静默，不再另设开关；rc!=0 时已另有告警，不再落"心跳正常"
        if rc == 0 and QUIET_LOG_GAP > 0 and time.time() - st.get("last_quiet_log", 0) > QUIET_LOG_GAP:
            log(f"✅ [ctl] 心跳正常 ｜ 余量 {remain:.1f}h ｜ 今日{'已' if succeed_today else '未'}成功")
            st["last_quiet_log"] = int(time.time())
            save_state(st)
        return rc

    log(f"🔁 [ctl] 决策=同步 ｜ 原因: {'; '.join(reasons)}")
    ok = run_sync(st)
    if ok is None:                       # dry-run：不做成败判定
        return rc
    if ok:
        log(f"✅ [ctl] 同步完成，余量 {st.get('remain_hours', 0):.1f}h")
        for w in baseline_deviation(st):
            alert(w)
            rc = 1
        if st.get("remain_hours", 0) < REMAIN_ALERT_HOURS:
            alert(f"同步后余量仍仅 {st['remain_hours']:.1f}h"
                  f"（< {REMAIN_ALERT_HOURS:.0f}h），上游源给出的窗口过短")
            rc = 1
    else:
        st["fail_streak"] = st.get("fail_streak", 0) + 1
        save_state(st)
        streak = st["fail_streak"]
        extra = f"，已连续 {streak} 次未刷新，数据余量 {st.get('remain_hours', 0):.1f}h" if streak >= 2 else ""
        alert(f"同步未能刷新产出（原因: {'; '.join(reasons)}）{extra}")
        rc = 1

    return rc


def main():
    ap = argparse.ArgumentParser(description="EPG 调度控制层")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="查看当前状态")
    sub.add_parser("observe", help="观测产出并刷新状态")
    sub.add_parser("doctor", help="观测 + 决策 + 按需同步（cron 心跳入口）")
    args = ap.parse_args()
    return {"status": cmd_status, "observe": cmd_observe, "doctor": cmd_doctor}[args.cmd](args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:      # 兜底：任何异常都要进日志与 syslog，不能让 cron 静默吞掉
        try:
            alert(f"控制层异常退出: {type(e).__name__}: {e}")
        finally:
            sys.exit(1)
