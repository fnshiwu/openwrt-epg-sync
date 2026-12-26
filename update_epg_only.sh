#!/bin/sh
# ============================================================
# 多源 EPG 安全下载与调度脚本 (OpenWrt 极简生产版 v8.5.1 · Gitee 国内版)
# ------------------------------------------------------------
# v8.5.1 融合优化（[FIX-M7/M8/M9]）：
#   M7  输出路径 EPG_TARGET > TARGET_EPG_PATH > 默认，OUTPUT_DIR 自动推导挂载点
#       （/mnt/<盘> 或所在目录，可用 EPG_MOUNT 覆盖），与 epgctl.py 一致。
#   M8  smart_download 关闭 curl 重试（_retry=0），失败直接换下一地址/镜像，
#       避免多 URL 累加耗时超过看门狗 DOWNLOAD_TIMEOUT_SEC。
#   M9  持锁后清理上次被强杀残留的 $EPG_TARGET.tmp.*。
# ------------------------------------------------------------
# v8.5.0 国内化改动（Gitee 版）：
#   D1  三个数据源改为"国内直连主源 → 国内备源 → GitHub 原源"的 URL 列表，
#       smart_download 顺序尝试、任一成功即停；可用 EPG_SRC_A/B/C 环境变量整体覆盖。
#   D2  代理镜像只对 raw.githubusercontent.com 追加，国内源不再白等镜像超时。
#   D3  新增 EPG_SOURCE_MODE=github 一键回滚到 12-04 版纯 GitHub 源。
#   D4  Gitee 化：发布仓库迁至 gitee.com/fnshiwu/openwrt-epg-sync。
# ------------------------------------------------------------
# 基于 v8.2.2 修复。修复原则（保证无人值守平稳运行）：
#   1. 只增不减 —— 不新增会让"原本成功的任务"变成失败的判定门槛
#   2. 全程降级 —— 新增限制仅在极端情况生效，且优先告警而非阻断
#   3. 可观测优先 —— 新增告警只写日志，不改变既有成功路径的控制流
# ------------------------------------------------------------
# 本次修复项（详见 EPG调度脚本sh深度审核报告.md）：
#   P0-1  exec 的 2>/dev/null 永久吞掉全局 stderr
#   P0-2  锁文件创建失败时静默终止（exec 是 special builtin，|| 永不执行）
#   P1-1  无法区分"本次新生成"与"上次遗留的旧文件"（假成功）
#   P1-2  无磁盘空间预检，下载可能填满 /tmp(tmpfs)
#   P1-3  pkill -P 在 kill -9 之后调用，永远无效（顺序反了）
#   P1-4  Python 挂起时 TERM 无法中断脚本
#   P2-1  find -delete 回退路径不清理隐藏文件
#   P2-2  自动 chmod 700 会静默改用户目录权限
#   P2-3  chmod 644 与 700 目录矛盾且无实际效果
#   P2-4  日志轮转只留 500 行，无法回溯历史
#   P2-5  未暴露 Python 侧回滚开关 EPG_STRICT_PRIORITY
#   P2-6  挂载检查用 grep 匹配，脆弱
#   P2-7  未预检 curl/python3/flock 依赖
#   P2-8  输出体积无校验
#   P2-9  verify_file_validity 只看前 100 行
# ------------------------------------------------------------
# 二次审核修复项（详见 EPG二次深度审核报告.md）：
#   A1  中断时只杀直接子 shell，timeout/python3/curl 变孤儿继续运行
#       → 新增 kill_orphans()，按命令行特征清理任意深度后代（仅在中断时触发）
#   A5  子进程未返回退出码时日志误报"执行异常(退出码: 1)"
#       → 区分"退出码已知"与"未获得退出码（信号中断/OOM）"
#   A6  软链检查未覆盖 WORKDIR 与 LOG_FILE
#       → WORKDIR 若被换成软链则重建为真实目录；LOG_FILE 软链仅告警不阻断
# ------------------------------------------------------------
# 三次审核修复项（v8.4.1，详见 四次审核报告_稳定性修复.md）：
#   C0 [可移植] "( ... ) 200>&- &" 只有 ash/bash 认，dash 直接语法错误 ——
#       /bin/sh 一旦不是 busybox ash，整个脚本连解析都过不去（实测 dash -n 报错）。
#       现改为进子 shell 后先 exec 200>&- 再干活，语义完全一致且各 shell 通用。
#   C1 [判错] 退出码文件为空时 _py_rc 变成空串，[ "" -eq 124 ] 报 illegal number
#       并走错分支 —— 现统一回退为 1。
#   C2 [判错] df/wc 的输出带前导空格或非数字时，"-lt/-gt" 报 illegal number，
#       轻量分支（stat 缺失时走 wc）会误判 —— 现统一做数字净化后再比较。
#   C3 [健壮] /tmp 可用空间取值增加非数字校验，取不到即跳过该项检查而非报错。
# ------------------------------------------------------------
# 实机观察修复项（v8.4.2）：
#   B1 [误报] 下载超时看门狗在正常完成时会被自己的清理动作"抢跑"触发 ——
#       kill_timeout_watcher 原先先杀 sleep，sleep 一死看门狗内的 wait 立即返回，
#       它便抢在被 -9 之前落地 .wd_fired 标记，主流程据此误判超时。
#       实测：三次下载 4 秒内全部完成、总耗时 1.90 秒，日志却打出"下载超时"。
#       修复两层：① 改成先 -9 看门狗本体再清 sleep；② 超时分支加结果校验 ——
#       三个源都已落地即视为无损失，不打告警也不扫描 /proc 杀进程。
# ------------------------------------------------------------
# 事后审计修复项（v8.4.3，详见 openwrt-epg-sync-审计报告.md M1）：
#   B3 [回归] 成功判定快照硬依赖 stat；缺 stat 时前后快照都是 "none"、_mtime=0，
#       Python 即使写成功也被判"未变化"。v8.2.1 用 [ -s ] 不依赖 stat。
#       修复：① 依赖预检增加 stat（缺失告警不阻断，走 wc/cksum 降级）；
#       ② 快照改为专用 _epg_snapshot()，stat 缺失时降级到 cksum+size 指纹。
# ------------------------------------------------------------
# v8.4.0 改动：纯效率与简洁化，判定门槛与日志关键字一字未改
#   1. SIGHUP 重载由"每个进程串行 sleep 1"改为"统发信号 → 等待一次 → 统一确认"，
#      多实例场景耗时从 O(n) 降到 O(1)（实机 2 个 rtp2httpd 进程：2s → 1s）
#   2. 下载看门狗内联的 /proc 扫描改为复用 _kill_matching，消除重复实现，
#      并顺带获得其"程序特征 + 路径特征"双重收敛，避免误杀无关进程
#   3. 源文件名常量化，下载与盘点两处不再各写一遍字面量
#   4. 移除 cleanup 中冗余的 flock -u（进程退出即释放锁，fd 关闭即可）
# ============================================================

set -u
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

# ================= 配置区 =================
PERSIST_DIR="/root/iptv"
LOG_FILE="$PERSIST_DIR/epg_sync.log"
# [FIX-M7] 输出路径：EPG_TARGET > TARGET_EPG_PATH > 默认值（与 epgctl.py 一致）
EPG_TARGET="${EPG_TARGET:-${TARGET_EPG_PATH:-/mnt/sda1/epg_mini.xml}}"
# 必须已挂载的目录：/mnt/<盘>/... 取 /mnt/<盘>，其他路径取所在目录；可用 EPG_MOUNT 指定
case "$EPG_TARGET" in
    /mnt/*/*) _rest="${EPG_TARGET#/mnt/}"; _default_mount="/mnt/${_rest%%/*}" ;;
    *) _default_mount=$(dirname "$EPG_TARGET") ;;
esac
OUTPUT_DIR="${EPG_MOUNT:-$_default_mount}"
WORKDIR="/tmp/epg_work"
LOCKFILE="/tmp/.epg_sync.lock"

PYTHON_SCRIPT="$PERSIST_DIR/clean_epg_only.py"

# 源文件名（下载与盘点两处共用，避免字面量重复）
SRC_A="epg_src_a.xml.gz"
SRC_B="epg_b.xml"
SRC_C="epg_c.xml"

MAX_LOG_SIZE_BYTES=5242880
PYTHON_TIMEOUT_SEC=300
DOWNLOAD_TIMEOUT_SEC=300

# ---------------- 可调开关（全部可经环境变量覆盖，默认值即"平稳行为"）----------------
# [FIX-P2-4] 日志轮转保留行数（原硬编码 500，回溯能力不足）
LOG_KEEP_LINES="${LOG_KEEP_LINES:-2000}"
# [FIX-P2-8] 输出体积下限：低于此值只告警，不阻断（避免误杀）
MIN_OUTPUT_BYTES="${MIN_OUTPUT_BYTES:-10240}"
# [FIX-P1-2] /tmp(tmpfs) 可用空间：低于告警线记告警，低于硬下限才终止
TMP_WARN_FREE_KB="${TMP_WARN_FREE_KB:-25600}"     # 25 MB 告警
TMP_MIN_FREE_KB="${TMP_MIN_FREE_KB:-5120}"        # 5 MB 硬下限（真写不下了才停）
# [FIX-P1-2] 单文件下载体积硬上限（仅当 curl 支持 --max-filesize 时启用）
MAX_DOWNLOAD_BYTES="${MAX_DOWNLOAD_BYTES:-83886080}"   # 80 MB
# [FIX-P2-5] Python v16.3.0 回滚开关：设为 1 恢复旧的"按天全有或全无"选源行为
EPG_STRICT_PRIORITY="${EPG_STRICT_PRIORITY:-0}"
# [FIX-P2-2] 目录权限自动收敛：默认仅告警，设为 1 才执行 chmod 700
EPG_FIX_PERM="${EPG_FIX_PERM:-0}"
# [FIX-P0-1] 是否把 stderr 一并归档到日志：
#   auto = 仅在非终端（cron/服务）场景归档；0 = 永不归档；1 = 总是归档
EPG_LOG_STDERR="${EPG_LOG_STDERR:-auto}"
# ==========================================

# ---------------- EPG 数据源（国内优先，可整体覆盖）----------------
# [FIX-CN] 每个源是一串空格分隔的 URL，按书写顺序尝试，任一成功即停。
# 排序原则：国内直连主源 → 国内备源 → GitHub 原源（末位兜底）。
# 覆盖方式：设置同名环境变量即可整串替换，例如只想用某源：
#   export EPG_SRC_B="https://your-domain/e.xml"
# 想恢复 12-04 版纯 GitHub 源的旧行为，改下方 EPG_SOURCE_MODE=github。
#
# 源 A（112114 系，gzip）：原站 + 两个国内 CDN 转发（实测均可达）
EPG_SRC_A="${EPG_SRC_A:-http://epg.112114.xyz/pp.xml.gz https://epg.163189.xyz/pp.xml.gz https://epg.cdn.loc.cc/xml}"
# 源 B（fanmingming 系）：国内域名优先，GitHub raw 兜底
EPG_SRC_B="${EPG_SRC_B:-https://live.fanmingming.com/e.xml https://live.fanmingming.cn/e.xml https://raw.githubusercontent.com/fanmingming/live/main/e.xml}"
# 源 C（CCSH/IPTV 系）：Gitee 国内镜像优先，GitHub raw 兜底
EPG_SRC_C="${EPG_SRC_C:-https://gitee.com/taksssss/tv/raw/main/epg/51zmt.xml.gz http://epg.51zmt.top:8000/e.xml.gz https://raw.githubusercontent.com/CCSH/IPTV/refs/heads/main/e.xml}"

# 回滚开关：设为 github 则三个源恢复为 12-04 版原始 URL（国内不可达时的应急路径）
EPG_SOURCE_MODE="${EPG_SOURCE_MODE:-cn}"
if [ "$EPG_SOURCE_MODE" = "github" ]; then
    EPG_SRC_B="https://raw.githubusercontent.com/fanmingming/live/main/e.xml"
    EPG_SRC_C="https://raw.githubusercontent.com/CCSH/IPTV/refs/heads/main/e.xml"
fi

CHILD_PIDS=""
TIMEOUT_WATCHER_PID=""
LOCK_FD_OPEN=0
CURL_MAXFS_OPTS=""
# [FIX-A1] 由 INT/TERM/HUP trap 置 1，供 cleanup 判断是否需要兜底清理孤儿进程
INTERRUPTED=0

log() {
    _msg="[$(date '+%Y-%m-%d %H:%M:%S')] $1"
    if [ -t 1 ]; then
        # 终端手动运行：同时输出到 stdout 和日志文件，方便实时查看
        echo "$_msg"
        [ -d "$PERSIST_DIR" ] && echo "$_msg" >> "$LOG_FILE" 2>/dev/null || true
    else
        # 非终端场景（cron/服务）：只写日志文件，避免 stdout 被重定向到同一文件导致双写
        if [ -d "$PERSIST_DIR" ]; then
            echo "$_msg" >> "$LOG_FILE" 2>/dev/null || true
        else
            echo "$_msg"
        fi
    fi
}

# [FIX-P2-1] find -delete 在部分 busybox 不可用（实测报 unrecognized: -delete）。
# 回退路径原为 rm -rf "$WORKDIR"/*，不匹配隐藏文件，与 find 分支行为不一致。
# 改为删除目录本身再重建，两条路径语义一致（都清空全部内容，含隐藏文件）。
cleanup_workdir() {
    [ -d "$WORKDIR" ] || return 0
    if ! find "$WORKDIR" -mindepth 1 -delete 2>/dev/null; then
        rm -rf "${WORKDIR:?}" 2>/dev/null || true
    fi
    mkdir -p "$WORKDIR" 2>/dev/null || true
}

# [FIX-C2] 取字节数的统一入口：stat 缺失时 wc 的输出可能带前导空格
# （busybox 实测 "  1234"），直接进 [ -gt ] 会报 illegal number 并走错分支。
file_size_bytes() {
    _sz=$(stat -c '%s' "$1" 2>/dev/null) || _sz=""
    if [ -z "$_sz" ]; then
        _sz=$(wc -c < "$1" 2>/dev/null) || _sz=""
    fi
    # 只保留数字；取不到或非数字一律回退 0（调用方都是"上下限比较"，0 最安全）
    _sz=$(printf '%s' "$_sz" | tr -cd '0-9')
    [ -n "$_sz" ] || _sz=0
    echo "$_sz"
}

# [FIX-B3] 产出文件指纹（成功判定的前后快照统一走这里）：
#   - stat 可用：inode.mtime.size，os.replace 原子替换必变（原行为，主判据）
#   - stat 缺失：降级到 cksum+size。cksum 是 busybox 内置 applet，几乎必有；
#     以内容校验和取代 mtime，避免"缺 stat → 前后都 none → 写成功却判失败"。
#   - 连 cksum 都没有：退到纯 size（仍能识别体积变化，比 none 恒相等强）
# 全程失败才回 "none"，此时明确无法判定，交由上层按 _py_rc 处理。
_epg_snapshot() {
    [ -f "$1" ] || { echo "none"; return 0; }
    if command -v stat >/dev/null 2>&1; then
        _ss=$(stat -c '%i.%Y.%s' "$1" 2>/dev/null) || _ss=""
        [ -n "$_ss" ] && { echo "$_ss"; return 0; }
    fi
    _sz=$(file_size_bytes "$1")
    if command -v cksum >/dev/null 2>&1; then
        _ck=$(cksum "$1" 2>/dev/null) || _ck=""
        _ck=${_ck%% *}                       # cksum 输出 "<校验和> <字节数> <文件名>"，取首字段
        [ -n "$_ck" ] && { echo "c.${_sz}.${_ck}"; return 0; }
    fi
    echo "s.${_sz}"
}

rotate_log_safely() {
    [ -f "$LOG_FILE" ] || return 0
    _size=$(file_size_bytes "$LOG_FILE")
    if [ "$_size" -gt "$MAX_LOG_SIZE_BYTES" ]; then
        if tail -n "$LOG_KEEP_LINES" "$LOG_FILE" > "${LOG_FILE}.tmp" 2>/dev/null; then
            mv -f "${LOG_FILE}.tmp" "$LOG_FILE"
            # [FIX-P2-3] 原 chmod 644 无实际意义：目录为 700 时目录权限优先，
            # 且 tail 新建的 tmp 文件按 umask 即为 644，该行是冗余操作，移除。
        else
            rm -f "${LOG_FILE}.tmp" 2>/dev/null
        fi
    fi
}

# [FIX-P1-3] 统一看门狗清理：先按记录的 PID 杀 sleep，再 pkill，最后才 kill -9 子 shell。
# 原实现顺序颠倒：kill -9 子 shell 后 sleep 已被 reparent 到 init，pkill -P 必然匹配不到。
kill_timeout_watcher() {
    [ -n "${TIMEOUT_WATCHER_PID:-}" ] || return 0
    if kill -0 "$TIMEOUT_WATCHER_PID" 2>/dev/null; then
        # [FIX-B1] 顺序至关重要：必须先 -9 看门狗本体，再清理它内部的 sleep。
        # 旧实现先杀 sleep：sleep 一死，看门狗内的 wait 立即返回，它会在被杀之前
        # 抢先落地 .wd_fired 标记，主流程据此误判"下载超时"。
        # 实测：三次下载 4 秒内全部完成、总耗时 1.90 秒，日志却打出超时告警。
        # 先杀本体后，看门狗已丧失执行能力，即便 sleep 随后被杀也无人写标记。
        kill -9 "$TIMEOUT_WATCHER_PID" 2>/dev/null || true
        pkill -P "$TIMEOUT_WATCHER_PID" 2>/dev/null || true
        _sp=$(cat "${WORKDIR}/.wd_sleep_pid" 2>/dev/null || echo "")
        if [ -n "${_sp:-}" ]; then
            kill -9 "$_sp" 2>/dev/null || true
        fi
        # 再扫一次：上一步 kill -9 生效前 sleep 可能已派生出后代
        pkill -P "$TIMEOUT_WATCHER_PID" 2>/dev/null || true
    fi
    TIMEOUT_WATCHER_PID=""
}

# [FIX-A1] 按命令行特征向匹配进程发信号。
# 子 shell 被杀后，其后代（timeout / python3 / curl）会被 reparent 到 init，
# PPID 变为 1，按 PID 或按 PPID 都已无法定位；只能按 cmdline 特征兜底。
# 该模式与下载看门狗清理孤儿 curl 的写法一致。
_kill_matching() {
    _sig="$1"
    for _c in /proc/[0-9]*/cmdline; do
        _cp="${_c#/proc/}"; _cp="${_cp%/cmdline}"
        # 绝不误伤自身与父进程（glob 在循环开始前即展开，不会命中本函数新起的进程）
        [ "$_cp" = "$$" ] && continue
        [ -n "${PPID:-}" ] && [ "$_cp" = "$PPID" ] && continue
        # cmdline 以 NUL 分隔参数，先转成空格分隔。
        # 用 { } 包一层再压 stderr：进程可能在 glob 展开之后才退出，此时 shell 会
        # 报 "can't open /proc/N/cmdline"，而裸命令的 2>/dev/null 处理晚于输入重定向，
        # 拦不住这条消息；它会被 stderr 归档写进日志，成为干扰排障的噪音。
        _line=$( { tr '\000' ' ' < "$_c"; } 2>/dev/null ) || continue
        [ -n "$_line" ] || continue
        # 双重条件收敛，避免误伤"命令行里恰好出现这些路径"的无关进程
        #   (1) 程序特征：comm 或命令行中的独立词必须属于本脚本会拉起的程序
        #       （vi / grep / tail 之类"只在命令行里提到这些路径"的查看者不会被误杀）
        _comm=$( { cat "/proc/$_cp/comm"; } 2>/dev/null ) || _comm=""
        case "$_comm" in
            curl*|timeout*|python*) ;;
            *)
                case " $_line " in
                    *" curl "*|*" timeout "*|*" python3 "*|*" python "*) ;;
                    *) continue ;;
                esac
                ;;
        esac
        #   (2) 参数必须指向本脚本的 Python 脚本或工作目录
        case "$_line" in
            *"$PYTHON_SCRIPT"*) ;;
            *"$WORKDIR"/*) ;;
            *) continue ;;
        esac
        kill "$_sig" "$_cp" 2>/dev/null || true
    done
    return 0
}

# [FIX-A1] 先给一次优雅退出机会（TERM：timeout 会转发给 python3，python3 默认自行终止），
# 再对顽固残留强制 KILL。仅在被中断时调用，正常路径零开销、零误伤风险。
kill_orphans() {
    _kill_matching -15
    sleep 1
    _kill_matching -9
    return 0
}

cleanup() {
    if [ "$INTERRUPTED" -eq 1 ]; then
        log "⚠️ 本次任务被外部信号中断，正在清理残留进程..."
    fi

    # [FIX-P0-2 附带] 避免依赖 'kill -- $PIDS' 的 -- 兼容性，改为逐个 kill
    for _p in $CHILD_PIDS; do
        [ -n "$_p" ] && kill "$_p" 2>/dev/null || true
    done
    CHILD_PIDS=""

    # [FIX-A1] 必须在杀掉子 shell 之后执行：此时后代已 reparent，按 cmdline 才能找到。
    # 不修的后果：孤儿 python3 跑完后仍会 os.replace 写入 EPG，但 SIGHUP 永远不会发出，
    # 造成"磁盘已更新、服务内存仍是旧数据"的不一致，且锁已释放可能并发写。
    if [ "$INTERRUPTED" -eq 1 ]; then
        kill_orphans
    fi

    kill_timeout_watcher

    rotate_log_safely
    cleanup_workdir

    if [ "$LOCK_FD_OPEN" -eq 1 ]; then
        exec 200>&- 2>/dev/null || true
    fi
    # 不可删除锁文件：flock 绑定 inode，删除路径会让并发实例重建新 inode 的锁文件并成功持锁，
    # 导致多实例同时运行；fd 关闭（进程退出）时锁自动释放，保留文件本身无害
}

trap 'cleanup' EXIT
# INT/TERM/HUP 必须先退出，由 EXIT trap 统一执行 cleanup；
# 若直接把 cleanup 绑定到信号，POSIX sh 处理完后会从中断点继续执行主流程
trap 'INTERRUPTED=1; exit 130' INT TERM HUP

verify_no_symlink() {
    _p="$1"
    while [ -n "$_p" ] && [ "$_p" != "/" ] && [ "$_p" != "." ]; do
        [ -L "$_p" ] && return 1
        _p="$(dirname "$_p")"
    done
    return 0
}

verify_file_validity() {
    _file="$1"
    _min_bytes="${2:-1024}"
    [ -f "$_file" ] || return 1

    # [FIX-C2] 经 file_size_bytes 净化，避免 wc 的空格让 -lt 报 illegal number
    _size=$(file_size_bytes "$_file")
    [ "$_size" -lt "$_min_bytes" ] && return 1

    case "$_file" in
        *.gz|*.gz.tmp)
            gzip -t "$_file" 2>/dev/null || return 1
            # [FIX-P2-9] 原只看前 100 行：若 XML 头部注释/空行较多会误判下载失败，放宽到 500 行
            # [FIX] grep -q 命中后立刻退出，head 续写管道会报 "standard output: I/O error"，
            #       该信息是校验成功的副产物、无意义；此处单独压制 head 的 stderr（2>/dev/null 原挂在 gzip 上）
            gzip -cd "$_file" 2>/dev/null | head -n 500 2>/dev/null | grep -q -i -E '<tv|<\?xml' || return 1
            ;;
        *)
            head -n 500 "$_file" 2>/dev/null | grep -q -i -E '<tv|<\?xml' || return 1
            ;;
    esac
    return 0
}

smart_download() {
    # [FIX-CN] 第一个参数支持空格分隔的多个 URL，按书写顺序逐个尝试：
    #   国内直连源在前，GitHub raw 末位兜底 —— 任一成功即停，全失败才判该源丢失。
    _raw_urls="$1"; _out_filename="$2"; _min_size="${3:-1024}"; _use_mirror="${4:-0}"
    _ua="OpenWrt-EPG-Sync/8.5.1"
    _target_path="${WORKDIR}/${_out_filename}"
    _tmp_file="${_target_path}.tmp"

    rm -f "$_tmp_file" 2>/dev/null
    _urls="$_raw_urls"

    # [FIX-CN] 代理镜像只对 GitHub raw 追加：国内源本身直连可达，若也加代理会
    # 白等每个镜像 8s 超时才轮到下一个源。逐 URL 判断，保持"原地址优先、镜像其后"。
    if [ "$_use_mirror" -eq 1 ]; then
        _expanded=""
        for _u in $_raw_urls; do
            _expanded="$_expanded $_u"
            case "$_u" in
                https://raw.githubusercontent.com/*)
                    for _m in https://gh-proxy.com/ https://ghproxy.net/ https://ghfile.geekertao.top/; do
                        _expanded="$_expanded ${_m}${_u#https://}"
                    done
                    ;;
            esac
        done
        _urls="$_expanded"
    fi

    for _try_url in $_urls; do
        # [FIX-M8] 不重试（_retry=0）：失败直接切下一个 URL / 镜像。
        # 多 URL 列表下每个地址若再重试一次，累加耗时可能超过看门狗 DOWNLOAD_TIMEOUT_SEC，
        # 导致后面的镜像/备源根本轮不到。
        case "$_try_url" in
            *gh-proxy.com*|*ghproxy.net*|*geekertao*)
                _conn_timeout=8; _max_time=60; _retry=0 ;;
            raw.githubusercontent.com/*|*raw.githubusercontent.com*)
                # GitHub raw 直连在国内常超时，缩短连接等待，尽快让位给镜像
                _conn_timeout=10; _max_time=90; _retry=0 ;;
            *)
                # 国内源：直连快，失败也应快速切换到下一个地址
                _conn_timeout=12; _max_time=90; _retry=0 ;;
        esac

        # $CURL_MAXFS_OPTS 无引号展开：curl 不支持 --max-filesize 时为空，自动消失
        if curl -sSLf --connect-timeout "$_conn_timeout" --max-time "$_max_time" \
             --retry "$_retry" --retry-delay 3 --user-agent "$_ua" \
             $CURL_MAXFS_OPTS -o "$_tmp_file" -- "$_try_url" 2>/dev/null; then

            # 部分备源返回 gzip，而目标文件名不带 .gz：先解压再校验
            case "$_out_filename" in
                *.gz) ;;
                *)
                    if gzip -t < "$_tmp_file" 2>/dev/null; then
                        gzip -dc < "$_tmp_file" > "${_tmp_file}.plain" 2>/dev/null &&
                            mv -f "${_tmp_file}.plain" "$_tmp_file"
                        rm -f "${_tmp_file}.plain" 2>/dev/null
                    fi ;;
            esac

            if verify_file_validity "$_tmp_file" "$_min_size"; then
                mv -f "$_tmp_file" "$_target_path"
                log "✅ $_out_filename 下载完毕"
                return 0
            fi
        fi
        rm -f "$_tmp_file" 2>/dev/null
    done
    log "❌ 错误: $_out_filename 全部下载源均失败或未通过校验"
    rm -f "$_target_path" "$_tmp_file" 2>/dev/null
    return 1
}

# ================= 主流程 =================
main() {
    # [FIX-P0-1/P0-2] 原写法：exec 200>"$LOCKFILE" 2>/dev/null || { ...; return 1; }
    #   问题1：exec 不带命令时，其全部重定向对当前 shell 永久生效 —— 包括本意只想抑制报错的
    #          2>/dev/null。实测之后 fd2 即指向 /dev/null，此后所有未显式 2>&1 的错误全部消失。
    #   问题2：exec 是 POSIX special builtin，其重定向失败会让 shell 立即退出，
    #          || 分支根本没有机会执行（busybox ash 实测 rc=1、dash 实测 rc=2，日志均无原因）。
    # 修复：先用子 shell 预检可写性（子 shell 内 special builtin 失败不会终止父 shell），
    #       再 exec 且不再附加 2>/dev/null。
    if ! ( : >>"$LOCKFILE" ) 2>/dev/null; then
        log "❌ 无法创建锁文件: $LOCKFILE（/tmp 已满、只读或 inode 耗尽？）"
        return 1
    fi
    exec 200>>"$LOCKFILE" || { log "❌ exec 锁文件失败: $LOCKFILE"; return 1; }
    LOCK_FD_OPEN=1

    # [FIX-A6] WORKDIR 由本脚本独占管理，若被替换成指向别处的软链，下载文件会落到非预期位置。
    # 处理方式：在 mkdir 之前先摘掉软链再重建真实目录 —— 只影响本脚本自己的临时目录，
    # 不改变任何外置配置，也不会让原本成功的任务失败（对比"直接拒绝运行"更安全）。
    if [ -L "$WORKDIR" ]; then
        log "⚠️ 警告: 工作目录被替换为软链接，已重建为真实目录: $WORKDIR"
        rm -f "$WORKDIR" 2>/dev/null || true
    fi

    mkdir -p "$WORKDIR" "$PERSIST_DIR" 2>/dev/null || { log "❌ 无法创建工作目录"; return 1; }

    # [FIX-P2-7] 依赖预检：缺失时给出明确原因，而不是运行到一半才失败
    if ! command -v curl >/dev/null 2>&1; then
        log "❌ 依赖缺失: curl 不可用，终止"; return 1
    fi
    if ! command -v python3 >/dev/null 2>&1; then
        log "❌ 依赖缺失: python3 不可用，终止"; return 1
    fi
    # [FIX-B3] stat 缺失不再致命：_epg_snapshot 会自动降级到 cksum/size。
    # 但明确告警一次，避免现场再次出现"写成功却判失败"却无人知道根因（12-03 曾靠装
    # coreutils-stat 绕过）。保留告警而非阻断，遵循"只增不减"原则。
    if ! command -v stat >/dev/null 2>&1; then
        log "⚠️ 警告: stat 不可用，产出判定降级为 cksum/size 指纹（建议安装 coreutils-stat）"
    fi
    if ! command -v flock >/dev/null 2>&1; then
        # 若直接执行 flock -n 200，命令不存在返回 127 会命中 "已有任务在运行" 分支而静默退出
        log "⚠️ 警告: flock 不可用，本次跳过并发保护（请勿高频调度）"
    else
        flock -n 200 || {
            log "⚠️ 已有任务在运行，本次退出"
            # 若此提示长期出现，多半是残留进程仍持有锁 fd，可用下列命令定位：
            log "   若持续出现，可能有残留进程持有锁：for p in /proc/[0-9]*; do ls -l \$p/fd 2>/dev/null | grep -q epg_sync.lock && cat \$p/cmdline; done"
            return 0
        }
    fi

    # [FIX-P1-2 附带] 探测 curl 是否支持 --max-filesize，支持则限制单文件下载体积
    if curl -h 2>&1 | grep -q -- '--max-filesize'; then
        CURL_MAXFS_OPTS="--max-filesize $MAX_DOWNLOAD_BYTES"
    fi

    if ! verify_no_symlink "$PYTHON_SCRIPT" || ! verify_no_symlink "$EPG_TARGET"; then
        log "❌ 安全拦截: 执行路径或目标路径存在非法软链接"
        return 1
    fi

    # [FIX-A6] LOG_FILE 未纳入拦截：它可能是运维有意软链到别处（如持久盘），
    # 直接拦截会把原本成功的任务变成失败，故只告警提示"重启后日志可能丢失"。
    if [ -L "$LOG_FILE" ]; then
        log "⚠️ 警告: 日志文件为软链接: $LOG_FILE -> $(readlink "$LOG_FILE" 2>/dev/null || echo '?')（若指向 tmpfs 则重启后丢失）"
    fi

    # [FIX-P0-1] 恢复 stderr 可见性后，cron 场景下的 stderr 无人接收，
    # 故在非终端场景把 stderr 一并归档到日志（EPG_LOG_STDERR=0 可关闭）
    if [ "$EPG_LOG_STDERR" = "auto" ]; then
        if [ -t 1 ]; then EPG_LOG_STDERR=0; else EPG_LOG_STDERR=1; fi
    fi
    if [ "$EPG_LOG_STDERR" = "1" ]; then
        if ( : >>"$LOG_FILE" ) 2>/dev/null; then
            exec 2>>"$LOG_FILE"
        fi
    fi

    # 挂载检查：U盘掉线时 Python 会把 EPG 写入根文件系统，长期可填满根分区
    # [FIX-P2-6] 原 grep " $OUTPUT_DIR " 对尾斜杠/含空格挂载点失效，改为精确匹配 /proc/mounts 第 2 列
    if ! awk -v d="$OUTPUT_DIR" '$2==d{f=1} END{exit(f?0:1)}' /proc/mounts 2>/dev/null; then
        log "❌ $OUTPUT_DIR 未挂载，终止以保护根文件系统"
        return 1
    fi

    # [FIX-P1-2] /tmp 在 OpenWrt 上是 tmpfs（占 RAM）。实测三源合计约 18.2 MB，
    # 叠加 Python 峰值内存（实测约 21 MB）在小内存设备上逼近极限。
    # 策略：告警线只记录，硬下限才终止 —— 避免误杀原本可成功的任务。
    _avail=$(df -Pk /tmp 2>/dev/null | awk 'NR==2{print $4}')
    # [FIX-C3] 只保留数字：df 在个别文件系统上第 4 列可能是 "-"，
    # 直接进 -lt 会报 illegal number 并让整段判断短路失效。
    _avail=$(printf '%s' "${_avail:-}" | tr -cd '0-9')
    if [ -n "$_avail" ] && [ "$_avail" -lt "$TMP_MIN_FREE_KB" ]; then
        log "❌ /tmp 可用空间不足 (${_avail} KB < ${TMP_MIN_FREE_KB} KB)，终止以避免内存耗尽"
        return 1
    elif [ -n "$_avail" ] && [ "$_avail" -lt "$TMP_WARN_FREE_KB" ]; then
        log "⚠️ 警告: /tmp 可用空间偏低 (${_avail} KB)，若下载失败请检查 tmpfs 容量"
    fi

    _parent_perm=$(stat -c '%a' "$PERSIST_DIR" 2>/dev/null || stat -f '%Lp' "$PERSIST_DIR" 2>/dev/null || echo "000")
    case "$_parent_perm" in
        700|750|500|000) ;;
        *)
            # [FIX-P2-2] 原逻辑静默 chmod 700，可能改掉用户有意设置的 755（如供其他服务读取）。
            # 改为默认仅告警；确需自动收敛时设 EPG_FIX_PERM=1。
            if [ "$EPG_FIX_PERM" = "1" ]; then
                log "⚠️ 警告: 脚本目录权限过于开放 ($_parent_perm)，自动收敛修复为 700"
                chmod 700 "$PERSIST_DIR" 2>/dev/null || true
            else
                log "⚠️ 警告: 脚本目录权限过于开放 ($_parent_perm)，建议 chmod 700（设 EPG_FIX_PERM=1 可自动修复）"
            fi
            ;;
    esac

    # [FIX-M9] 清理上次被强杀时残留的临时文件（此时已持锁，可安全清理）
    rm -f "$EPG_TARGET".tmp.* 2>/dev/null || true

    cleanup_workdir
    log "--------------------------------------------------"
    log "📥 开始多源 EPG 同步流 (v8.5.1 国内版)..."
    log "--------------------------------------------------"

    # 注意每处结尾的 200>&- ：flock 锁绑定的是"打开文件描述"而非进程，
    # 任何继承了该 fd 的后代都会共同持有它。一旦某个后代变孤儿（下载超时被 kill、
    # curl 的孙进程等），即使主脚本早已退出锁也不会释放 —— 之后每次运行都会命中
    # "已有任务在运行"而静默退出，表现为 EPG 从此不再更新（已实测复现）。
    # 锁的目的是防主脚本并发，后台任务无需持锁，故一律关闭。
    # [FIX-CN] 多 URL 顺序尝试：国内直连优先，GitHub raw 末位；_use_mirror=1
    # 让 raw.githubusercontent.com 地址自动追加 gh-proxy 镜像（国内源不加，避免空等）
    smart_download "$EPG_SRC_A" "$SRC_A" 10240 1 200>&- &
    CHILD_PIDS="$CHILD_PIDS $!"
    smart_download "$EPG_SRC_B" "$SRC_B" 51200 1 200>&- &
    CHILD_PIDS="$CHILD_PIDS $!"
    smart_download "$EPG_SRC_C" "$SRC_C" 51200 1 200>&- &
    CHILD_PIDS="$CHILD_PIDS $!"

    _download_pids="$CHILD_PIDS"

    # 看门狗：先 -9 杀掉下载子 shell（防止其继续拉起新 curl），
    # 再扫描 /proc 清理引用 WORKDIR 的孤儿 curl 进程（子 shell 死后 curl 会被 reparent 到 init）
    # [FIX-P1-3] sleep 的 PID 写入文件，供 kill_timeout_watcher 精确清理孤儿
    # [FIX-C0] 锁 fd 在子 shell 内部关闭（exec 200>&-），而不是写成 "(...) 200>&- &"：
    # 后者只有 ash/bash 认，dash 下是语法错误、整个脚本无法解析。
    (
        exec 200>&-
        sleep "$DOWNLOAD_TIMEOUT_SEC" &
        echo $! > "${WORKDIR}/.wd_sleep_pid" 2>/dev/null
        wait 2>/dev/null
        # 落地标记而非就地清理：watcher 随时可能被 kill_timeout_watcher 终止
        : > "${WORKDIR}/.wd_fired" 2>/dev/null
        for _p in $_download_pids; do
            [ -n "$_p" ] && kill -9 "$_p" 2>/dev/null || true
        done
    ) &
    TIMEOUT_WATCHER_PID=$!

    wait $_download_pids 2>/dev/null || true

    kill_timeout_watcher
    CHILD_PIDS=""
    # 超时分支：下载子 shell 被强杀后，其 curl 后代 reparent 到 init，须按 cmdline 兜底清理。
    # 必须放在父 shell 执行 —— 若留在 watcher 内部，watcher 往往先被 kill_timeout_watcher
    # 终止而来不及跑这一段（实测残留 3 个孤儿 curl 持续占用 /tmp 并可能在后续写入文件）。
    # 正常路径无此标记，不做任何扫描，零误伤风险。
    # [FIX-B1] 标记只说明"看门狗跑满了超时"，不代表一定造成了损失：
    # 上面已修掉抢跑竞态，此处再加一道结果校验兜底 —— 三个源都已落地就不算超时，
    # 既不打误导性告警，也不去 /proc 扫描杀进程（避免误伤同时运行的其他 curl）。
    if [ -f "${WORKDIR}/.wd_fired" ]; then
        _miss=0
        for _f in "$SRC_A" "$SRC_B" "$SRC_C"; do
            [ -f "${WORKDIR}/${_f}" ] || _miss=1
        done
        if [ "$_miss" -eq 1 ]; then
            log "⚠️ 下载超时已触发，正在清理残留的 curl 进程..."
            _kill_matching -9
        else
            rm -f "${WORKDIR}/.wd_fired" 2>/dev/null
        fi
    fi

    log "--------------------------------------------------"
    log "🔎 开始盘点各下载源获取状态..."

    _download_ok=0
    for _f in "$SRC_A" "$SRC_B" "$SRC_C"; do
        if [ -f "${WORKDIR}/${_f}" ]; then
            log "✅ ${_f} 获取成功"
            _download_ok=$((_download_ok + 1))
        else
            log "❌ 丢失源: ${_f} 未成功下载"
        fi
    done
    log "--------------------------------------------------"

    if [ "$_download_ok" -eq 0 ]; then
        log "❌ 严重错误: 所有下载源均不可用，强行终止以保护本地旧数据"
        return 1
    fi

    log "🔄 执行 Python 环境洗涤处理..."
    _py_rc=0
    _py_rc_file="${WORKDIR}/.py_rc"
    rm -f "$_py_rc_file" 2>/dev/null

    # [FIX-P1-1 + FIX-B3] 运行前快照：Python 采用 os.replace 原子写，成功更新后 inode/mtime 必然变化。
    # 仅用 [ -s ] 判断会把"上次遗留的旧文件"误判为本次成功（Python 返回 0 却未写文件时尤其危险）。
    # [FIX-B3] 统一走 _epg_snapshot：stat 可用取 inode.mtime.size，缺失降级到 cksum+size。
    _snap_before=$(_epg_snapshot "$EPG_TARGET")
    _run_start=$(date +%s)

    # Python 配置区仅读取 WORKDIR / PERSIST_DIR / TARGET_EPG_PATH，其余导出均为冗余
    export WORKDIR
    export PERSIST_DIR
    export TARGET_EPG_PATH="$EPG_TARGET"
    # [FIX-P2-5] 暴露 Python v16.3.0 的回滚开关：EPG_STRICT_PRIORITY=1 恢复旧选源逻辑
    export EPG_STRICT_PRIORITY

    # 日志统一写入口：Python 输出直接追加到 LOG_FILE，避免与 log() 形成双写路径
    # （若调用方把 stdout 重定向到同一日志会产生重复行）；实时查看可用 tail -f "$LOG_FILE"
    # [FIX-P1-4] 置于后台再 wait：前台命令执行期间收到信号，POSIX sh 会把 trap 延后到命令返回，
    #            实测 Python 挂起时发送 TERM 需等 timeout 300s 才退出；后台化后 trap 可立即响应。
    # [FIX-C0] 同上：fd 200 在子 shell 内关，不用 "(...) 200>&- &" 写法
    if command -v timeout >/dev/null 2>&1; then
        ( exec 200>&-; timeout "$PYTHON_TIMEOUT_SEC" python3 "$PYTHON_SCRIPT" 2>&1; echo $? > "$_py_rc_file" ) >> "$LOG_FILE" 2>&1 &
    else
        ( exec 200>&-; python3 "$PYTHON_SCRIPT" 2>&1; echo $? > "$_py_rc_file" ) >> "$LOG_FILE" 2>&1 &
    fi
    _py_pid=$!
    CHILD_PIDS="$_py_pid"
    wait "$_py_pid" 2>/dev/null || true
    CHILD_PIDS=""

    # [FIX-A5] 区分"拿到了退出码"与"根本没拿到退出码"：
    # rc 文件缺失意味着子 shell 未走到回写那一步 —— 典型原因是被外部信号中断，
    # 或被系统 OOM Killer 终止。原实现统一回退成 1 并记"执行异常"，会把排障带偏。
    if [ -f "$_py_rc_file" ]; then
        _py_rc=$(cat "$_py_rc_file" 2>/dev/null) || _py_rc=""
        # [FIX-C1] 空串进 [ -eq ] 会报 illegal number 并落入错误分支，统一回退为 1
        _py_rc=$(printf '%s' "$_py_rc" | tr -cd '0-9')
        [ -n "$_py_rc" ] || _py_rc=1
        _rc_known=1
    else
        _py_rc=1
        _rc_known=0
    fi
    rm -f "$_py_rc_file" 2>/dev/null

    _snap_after=$(_epg_snapshot "$EPG_TARGET")
    _mtime=$(stat -c '%Y' "$EPG_TARGET" 2>/dev/null || echo 0)

    # 判定"本次是否真的写入"：
    #   1) 快照变化 —— stat 路径下为 inode.mtime.size（原子替换必命中）；
    #      stat 缺失时为 cksum+size（内容或体积变化即命中）。[FIX-B3]
    #   2) 兜底：mtime 严格晚于本次启动时刻 —— 覆盖"就地写入且恰好落在同一秒"导致快照相同的情况。
    #      用 -gt 而非 -ge，避免"遗留文件恰好在本秒被外部写过"被误判为本次更新。
    #      注意：stat 缺失时 _mtime 恒为 0，此兜底自动失效，但主判据（cksum）已覆盖此场景。
    #      真实 Python 走 os.replace（inode 必变），主判据即可命中，此兜底极少触发。
    if [ "$_snap_before" != "$_snap_after" ]; then
        _updated=1
    elif [ "${_mtime:-0}" -gt "$_run_start" ]; then
        _updated=1
    else
        _updated=0
    fi

    if [ "$_py_rc" -eq 124 ]; then
        log "❌ Python 清洗脚本执行超时 (${PYTHON_TIMEOUT_SEC}s)，保留原有数据不变。"
        return 1
    elif [ "$_py_rc" -eq 0 ] && [ "$_updated" -eq 1 ]; then
        # [FIX-C2] 同样经 file_size_bytes 净化，避免空格导致 -lt 报错
        _out_size=$(file_size_bytes "$EPG_TARGET")
        log "✅ Python 处理成功，输出: $_out_size B"

        # [FIX-P2-8] 体积下限仅告警不阻断，避免误杀
        if [ "$_out_size" -lt "$MIN_OUTPUT_BYTES" ]; then
            log "⚠️ 警告: 输出体积偏小 ($_out_size B < $MIN_OUTPUT_BYTES B)，请核查 EPG 内容是否完整"
        fi

        _pids=$(pidof rtp2httpd 2>/dev/null || true)
        if [ -n "$_pids" ]; then
            # 先向所有实例发信号，再统一等待一次后确认存活。
            # 原实现"每发一个就 sleep 1"在多实例时是 O(n) 等待（实机 2 个进程即 2 秒）。
            for _pid in $_pids; do
                kill -HUP "$_pid" 2>/dev/null || true
            done
            sleep 1
            for _pid in $_pids; do
                if kill -0 "$_pid" 2>/dev/null; then
                    log "✅ 已成功向 rtp2httpd (PID: $_pid) 发送 SIGHUP 信号"
                else
                    # 措辞放宽：采用"重启式重载"的服务会主动换新 PID，未必是故障
                    log "⚠️ rtp2httpd (PID: $_pid) 在 SIGHUP 后已不在运行（若其为重启式重载属正常，否则请检查）"
                fi
            done
        else
            log "ℹ️ 未检测到 rtp2httpd 服务运行，跳过重载操作"
        fi
        return 0
    elif [ "$_py_rc" -eq 0 ]; then
        # [FIX-P1-1] Python 返回成功但目标文件未变化 —— 说明本次并未真正写入
        log "❌ Python 返回成功但目标文件未发生变化，判定为未真正更新，保留原有数据不变。"
        return 1
    elif [ "${_rc_known:-0}" -eq 0 ]; then
        # [FIX-A5] 中断/OOM 场景：明确写清"未获得退出码"，避免被当成脚本 bug 排查
        log "❌ Python 未返回退出码（子任务被外部信号中断或被系统 OOM Killer 终止），保留原有数据不变。"
        return 1
    else
        log "❌ Python 执行异常 (退出码: $_py_rc) 或输出文件丢失，保留原有数据不变。"
        return 1
    fi
}

main
