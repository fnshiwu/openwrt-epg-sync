#!/bin/sh
# ============================================================
# 多源 EPG 安全下载与调度脚本 (OpenWrt 极简生产版 v8.2.1)
# ============================================================

set -u
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

# ================= 配置区 =================
PERSIST_DIR="/root/iptv"
OUTPUT_DIR="/mnt/sda1"
LOG_FILE="$PERSIST_DIR/epg_sync.log"
EPG_TARGET="$OUTPUT_DIR/epg_mini.xml"
WORKDIR="/tmp/epg_work"
LOCKFILE="/tmp/.epg_sync.lock"

PYTHON_SCRIPT="$PERSIST_DIR/clean_epg_only.py"

MAX_LOG_SIZE_BYTES=5242880
PYTHON_TIMEOUT_SEC=300
DOWNLOAD_TIMEOUT_SEC=300
# ==========================================

CHILD_PIDS=""
TIMEOUT_WATCHER_PID=""
LOCK_FD_OPEN=0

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

cleanup_workdir() {
    [ -d "$WORKDIR" ] || return 0
    if ! find "$WORKDIR" -mindepth 1 -delete 2>/dev/null; then
        rm -rf "${WORKDIR:?}"/* 2>/dev/null || true
    fi
}

rotate_log_safely() {
    [ -f "$LOG_FILE" ] || return 0
    _size=$(stat -c '%s' "$LOG_FILE" 2>/dev/null || wc -c < "$LOG_FILE" 2>/dev/null || echo 0)
    if [ "${_size:-0}" -gt "$MAX_LOG_SIZE_BYTES" ]; then
        if tail -n 500 "$LOG_FILE" > "${LOG_FILE}.tmp" 2>/dev/null; then
            mv -f "${LOG_FILE}.tmp" "$LOG_FILE"
            chmod 644 "$LOG_FILE" 2>/dev/null || true
        else
            rm -f "${LOG_FILE}.tmp" 2>/dev/null
        fi
    fi
}

cleanup() {
    [ -n "${CHILD_PIDS:-}" ] && kill -- $CHILD_PIDS 2>/dev/null || true
    
    if [ -n "${TIMEOUT_WATCHER_PID:-}" ] && kill -0 "$TIMEOUT_WATCHER_PID" 2>/dev/null; then
        kill -9 "$TIMEOUT_WATCHER_PID" 2>/dev/null || true
        # 修复孤儿进程漏洞：一并清理看门狗引发的残留 sleep 子进程
        pkill -P "$TIMEOUT_WATCHER_PID" 2>/dev/null || true
    fi

    rotate_log_safely
    cleanup_workdir

    if [ "$LOCK_FD_OPEN" -eq 1 ]; then
        flock -u 200 2>/dev/null || true
        exec 200>&- 2>/dev/null || true
    fi
    # 不可删除锁文件：flock 绑定 inode，删除路径会让并发实例重建新 inode 的锁文件并成功持锁，
    # 导致多实例同时运行；fd 关闭（进程退出）时锁自动释放，保留文件本身无害
}

trap 'cleanup' EXIT
# INT/TERM/HUP 必须先退出，由 EXIT trap 统一执行 cleanup；
# 若直接把 cleanup 绑定到信号，POSIX sh 处理完后会从中断点继续执行主流程
trap 'exit 130' INT TERM HUP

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
    
    _size=$(stat -c '%s' "$_file" 2>/dev/null || wc -c < "$_file" 2>/dev/null || echo 0)
    [ "${_size:-0}" -lt "$_min_bytes" ] && return 1

    case "$_file" in
        *.gz|*.gz.tmp)
            gzip -t "$_file" 2>/dev/null || return 1
            gzip -cd "$_file" 2>/dev/null | head -n 100 | grep -q -i -E '<tv|<\?xml' || return 1
            ;;
        *)
            head -n 100 "$_file" 2>/dev/null | grep -q -i -E '<tv|<\?xml' || return 1
            ;;
    esac
    return 0
}

smart_download() {
    _raw_url="$1"; _out_filename="$2"; _min_size="${3:-1024}"; _use_mirror="${4:-0}"
    _ua="OpenWrt-EPG-Sync/8.2.1"
    _target_path="${WORKDIR}/${_out_filename}"
    _tmp_file="${_target_path}.tmp"
    
    rm -f "$_tmp_file" 2>/dev/null
    _urls="$_raw_url"
    
    if [ "$_use_mirror" -eq 1 ] && [ "${_raw_url#https://}" != "$_raw_url" ]; then
        for _m in https://gh-proxy.com/ https://ghproxy.net/ https://ghfile.geekertao.top/; do
            _urls="$_urls ${_m}${_raw_url#https://}"
        done
    fi

    for _try_url in $_urls; do
        case "$_try_url" in
            *gh-proxy.com*|*ghproxy.net*|*geekertao*)
                _conn_timeout=8; _max_time=60; _retry=1 ;;
            *)
                _conn_timeout=15; _max_time=120; _retry=2 ;;
        esac

        if curl -sSLf --connect-timeout "$_conn_timeout" --max-time "$_max_time" \
             --retry "$_retry" --retry-delay 3 --user-agent "$_ua" \
             -o "$_tmp_file" -- "$_try_url" 2>/dev/null; then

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
    exec 200>"$LOCKFILE" 2>/dev/null || { log "❌ 无法创建锁文件: $LOCKFILE"; return 1; }
    LOCK_FD_OPEN=1
    flock -n 200 || { log "⚠️ 已有任务在运行，本次退出"; return 0; }

    mkdir -p "$WORKDIR" "$PERSIST_DIR" 2>/dev/null || return 1

    if ! verify_no_symlink "$PYTHON_SCRIPT" || ! verify_no_symlink "$EPG_TARGET"; then
        log "❌ 安全拦截: 执行路径或目标路径存在非法软链接"
        return 1
    fi

    _parent_perm=$(stat -c '%a' "$PERSIST_DIR" 2>/dev/null || stat -f '%Lp' "$PERSIST_DIR" 2>/dev/null || echo "000")
    case "$_parent_perm" in
        700|750|500|000) ;;
        *)
            log "⚠️ 警告: 脚本目录权限过于开放 ($_parent_perm)，自动收敛修复为 700"
            chmod 700 "$PERSIST_DIR" 2>/dev/null || true
            ;;
    esac

    cleanup_workdir
    log "--------------------------------------------------"
    log "📥 开始多源 EPG 同步流 (v8.2.1)..."
    log "--------------------------------------------------"

    smart_download "http://epg.112114.xyz/pp.xml.gz" "epg_src_a.xml.gz" 10240 0 &
    CHILD_PIDS="$CHILD_PIDS $!"
    smart_download "https://raw.githubusercontent.com/fanmingming/live/main/e.xml" "epg_b.xml" 51200 1 &
    CHILD_PIDS="$CHILD_PIDS $!"
    smart_download "https://raw.githubusercontent.com/CCSH/IPTV/refs/heads/main/e.xml" "epg_c.xml" 51200 1 &
    CHILD_PIDS="$CHILD_PIDS $!"

    _download_pids="$CHILD_PIDS"
    
    # 严格隔离守护进程方式调整，避免遗留野进程
    # 用 printf 构建命令，避免 _download_pids 为空时 kill 参数异常
    _watchdog_cmd=$(printf 'sleep %s; for _p in %s; do [ -n "$_p" ] && kill "$_p" 2>/dev/null || true; done' "$DOWNLOAD_TIMEOUT_SEC" "$_download_pids")
    sh -c "$_watchdog_cmd" &
    TIMEOUT_WATCHER_PID=$!

    wait $_download_pids 2>/dev/null || true

    if kill -0 "$TIMEOUT_WATCHER_PID" 2>/dev/null; then
        kill -9 "$TIMEOUT_WATCHER_PID" 2>/dev/null || true
        pkill -P "$TIMEOUT_WATCHER_PID" 2>/dev/null || true
    fi
    CHILD_PIDS=""
    TIMEOUT_WATCHER_PID=""

    log "--------------------------------------------------"
    log "🔎 开始盘点各下载源获取状态..."
    
    _download_ok=0
    for _f in epg_src_a.xml.gz epg_b.xml epg_c.xml; do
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
    
    # Python 配置区仅读取 WORKDIR / PERSIST_DIR / TARGET_EPG_PATH，其余导出均为冗余
    export WORKDIR TARGET_EPG_PATH="$EPG_TARGET" PERSIST_DIR
    
    # 日志统一写入口：Python 输出直接追加到 LOG_FILE，避免与 log() 形成双写路径
    # （若调用方把 stdout 重定向到同一日志会产生重复行）；实时查看可用 tail -f "$LOG_FILE"
    if command -v timeout >/dev/null 2>&1; then
        ( timeout "$PYTHON_TIMEOUT_SEC" python3 "$PYTHON_SCRIPT" 2>&1; echo $? > "$_py_rc_file" ) >> "$LOG_FILE" 2>&1
    else
        ( python3 "$PYTHON_SCRIPT" 2>&1; echo $? > "$_py_rc_file" ) >> "$LOG_FILE" 2>&1
    fi

    _py_rc=$(cat "$_py_rc_file" 2>/dev/null || echo 1)
    rm -f "$_py_rc_file" 2>/dev/null

    if [ "$_py_rc" -eq 124 ]; then
        log "❌ Python 清洗脚本执行超时 (${PYTHON_TIMEOUT_SEC}s)，保留原有数据不变。"
        return 1
    elif [ "$_py_rc" -eq 0 ] && [ -s "$EPG_TARGET" ]; then
        _out_size=$(stat -c '%s' "$EPG_TARGET" 2>/dev/null || wc -c < "$EPG_TARGET" || echo 0)
        log "✅ Python 处理成功，输出: ${_out_size:-0} B"
        
        _pids=$(pidof rtp2httpd 2>/dev/null || true)
        if [ -n "$_pids" ]; then
            # 逻辑优化：移除了对 `pidof` 输出做空判定 `[ -z "$_pid" ]` 的画蛇添足操作
            for _pid in $_pids; do
                if kill -HUP "$_pid" 2>/dev/null; then
                    sleep 1
                    if kill -0 "$_pid" 2>/dev/null; then
                        log "✅ 已成功向 rtp2httpd (PID: $_pid) 发送 SIGHUP 信号"
                    else
                        log "⚠️ rtp2httpd (PID: $_pid) 在收到 SIGHUP 后异常退出"
                    fi
                fi
            done
        else
            log "ℹ️ 未检测到 rtp2httpd 服务运行，跳过重载操作"
        fi
        return 0
    else
        log "❌ Python 执行异常 (退出码: $_py_rc) 或输出文件丢失，保留原有数据不变。"
        return 1
    fi
}

main "$@"
