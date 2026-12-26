#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EPG 多源融合净化器 - OpenWrt 无人值守推荐版 v16.4.6 (稳定性修复版)
=================================================================================

v16.4.6（凌晨空档补齐 + 教育频道别名匹配）：
  · [FIX-N1] 凌晨/时段空档补齐：写盘阶段记录每个频道的真实节目区间，对窗口内
    （今天与明天）未被覆盖的时段一律按 0/6/12/18 点切段补「精彩节目」占位，
    修复"凌晨部分频道没有节目单"的问题；此前仅在频道全空时才补占位。
  · [FIX-N2] 频道关键词匹配：新增 KEYWORD_CHANNELS，把上游改名后的
    "中国教育4 / 中国教育电视台4 / CETV-4" 归并到 CETV4、"江苏教育*"
    归并到江苏教育；整源读完后再归并，同名频道有真实节目时优先。
  · [FIX-N3] 垃圾标题补充过滤 "未能提供节目"。
  · [FIX-M4] 部分重叠裁剪保留：采用带 _free_part 的 merge_pools，低优先级节目
    与更高优先级部分重叠时裁剪让位，剩余片段 >=15 分钟则保留，避免整条丢失。

v16.4.3（融合优化 [FIX-M1/M2/M3]，配套 tests/test_fixes.py）：
  · M1 标题清洗尾部数字规则收敛为合法 8 位日期，不再误伤 "Formula 1" /
    "阿波罗 13" / "巅峰对决2026" 等纯数字或年份结尾的正常标题。
  · M2 跨零点节目保留：开始于窗口前一天、结束于窗口内的节目纳入窗口。
  · M3 merge_pools 取消按天切分改全时段连续合并，occupied 只记更高层区间，
    修复跨零点重叠判定失效与同层节目被误删。
v16.4.2（事后审计 low 修复，详见 openwrt-epg-sync-审计报告.md L3）：
  · parse_epg_time 的"仅日期"兜底原补 "0000" 只得 12 位，datetime 构造对空串
    int("") 抛 ValueError 被吞，该分支永远返回 None；现补 6 个 0 凑满 14 位，
    8 位纯日期（如 20260827）现正确解析为当日 00:00:00。
设计原则（面向无人值守平稳运行，历次修复均逐条遵守）：
  1. 只增不减 —— 不新增剔除规则、不提高既有熔断门槛，
                  避免"原本跑成功的任务"在升级后突然被拦截。
  2. 全程降级 —— 新引入的限制触发时一律"截断 + 保留已读数据"，绝不中断整个任务。
  3. 可观测   —— 告警只写日志、不改变控制流。

演进沿革（详见 EPG代码深度审核报告.md / EPG二次深度审核报告.md）：
  v16.2.5 → v16.3.0：日期窗口按归一化本地日期过滤；多源融合改为
      "高优先级铺底 + 低优先级填补空隙"；iterparse 定期 clear() 根治内存增长；
      时间解析先剥离时区再取数字；熔断新增覆盖率维度；单源损坏不再终止全局。
  v16.3.1 → v16.3.2：解析中断不再谎报"解析完毕"；本地时区 != +0800 告警；
      时间缓存 maxsize 收敛（命中数不变，峰值内存 -27 MB）。

v16.4.1 本版改动（三次深度审核，修 1 个 P0 崩溃 + 2 个逻辑错误 + 1 处冗余）：
  · [P0] 空标题节目触发 IndexError，导致整个源解析中断、其后节目全部丢失。
        源数据里 <title></title> 或纯空白标题并不罕见，一旦出现即静默丢量。
        现已改为跳过该条、继续处理（详见 process_source_file 内注释）。
  · [逻辑] 日期窗口此前取设备本地时区日期，而节目时间一律归一化到 +0800。
        设备时区不是 +0800 时，每天 08:00 之后会被算成"明天"，静默整天错位。
        现改为统一取 +0800 日期 —— 设备时区本就是 +0800 时输出逐字节不变。
  · [逻辑] 区间重叠判定用 bisect 维护有序表却仍线性全扫（O(n)），
        且因插入前必经校验、区间恒不重叠，只需检查二分定位处的左右邻居（O(log n)）。
  · [冗余] 无节目频道提示此前遍历 frozenset，日志顺序每次运行都不一样，
        不利于比对；改按 channels.json 的原始顺序输出。

v16.4.0 改动（纯效率与简洁化，判定门槛与日志关键字一字未改）：
  性能（15 万条节目实测，总耗时 2.43s → 1.51s，输出 md5 一致）：
    · parse_epg_time 增加紧凑格式快路径（YYYYMMDDHHMMSS[±HHMM]），实测 2.6×
    · XML 标签本地名提取加缓存（split → 缓存 rsplit），实测 1.65×
    · 括号计数前先做尾字符预检，实测 3.5×
    · 熔断判定提前到写盘之前，命中时省掉一次完整写盘
  简洁化：
    · 删除未使用的 date 导入与 MAX_DECOMPRESSED_SIZE 别名（与 MAX_XML_SIZE 同值）
    · 删除模块级可变全局 _TRUNCATED_SOURCES，改由函数返回值携带
    · 消除 merge_pools 中的恒等冗余分支、load_config 中针对单键的泛化循环

经复核后【有意保留】的行为：
  · unescape_completely 的多层反转义 —— 源数据常见的双重转义依赖此逻辑修正；
    对已正常解析的文本 html.unescape 是幂等的，不会额外漂移。
  · 占位节目生成策略：v16.4.6 起对窗口内所有未覆盖时段补占位（见 FIX-N1），
    此前仅在频道全空时生成；这是为修复凌晨空窗而有意调整的行为。
=================================================================================
"""

import os
import sys
import re
import io
import json
import html
import gzip
import zlib
import time
import bisect
from functools import lru_cache
from xml.sax.saxutils import escape
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET

# [FIX-C1] 归一化目标时区：所有 programme 时间戳、日期窗口、占位起点一律以此为基准。
# 此前日期窗口取的是设备本地时区日期，与归一化后的 +0800 时间不是同一把尺子。
CST = timezone(timedelta(hours=8))
# 二分定位哨兵：任何真实 stop 都小于它，用于"找最后一个起点 <= s 的区间"
_DT_MAX = datetime.max

# ================= 配置区（由 Shell 环境变量动态注入） =================
WORKDIR = os.environ.get("WORKDIR", "/tmp/epg_work")
PERSIST_DIR = os.environ.get("PERSIST_DIR", "/root/iptv")
TARGET_EPG_PATH = os.environ.get("TARGET_EPG_PATH", "/mnt/sda1/epg_mini.xml")

FILE_A = "epg_src_a.xml.gz"
FILE_C = "epg_c.xml"                      # [FIX-P2-18] 原为 main() 内硬编码字面量
BASE_SOURCE = "epg_b.xml"

# [FIX-P2-12] 字节数上限（防 gzip 炸弹）。同时用于源原始体积与解压后体积，
# 超限仅截断并告警，不中断。
MAX_XML_SIZE = 500 * 1024 * 1024

# [FIX-P0-2 回滚开关] EPG_STRICT_PRIORITY=1 时恢复 v16.2.5 的"按天全有或全无"选源行为：
#   某天只要存在任意一条最高优先级数据，即丢弃当天全部低优先级数据。
#   默认 0（填补空隙模式）。若升级后发现节目来源不符合预期，设为 1 即可一键回到旧行为。
STRICT_PRIORITY = os.environ.get("EPG_STRICT_PRIORITY", "0") == "1"

# [FIX-P1-6] 熔断参数
SAFETY_PROGRAMME_THRESHOLD = 50           # 真实节目总数下限（绝对底线）
MIN_PROG_PER_CHANNEL = 2                  # 每频道最低真实节目数（用于推导动态阈值）
COVERAGE_WARN_RATIO = 0.50                # 覆盖率低于此值：仅告警，仍正常写入
COVERAGE_FATAL_RATIO = 0.15               # 覆盖率低于此值：判定源已失效，熔断

# [FIX-N1] 窗口内未覆盖时段的兜底占位：按 6 小时网格切段（0/6/12/18 点）
PLACEHOLDER_DAYS = 2

# 注：频道配置路径在运行期动态推导（见 load_config），此处不再保留模块级常量。
DEFAULT_CHANNELS = {
    "needed": [
        "CCTV1", "CCTV2", "CCTV3", "CCTV4", "CCTV5", "CCTV5+", "CCTV6", "CCTV7", "CCTV8",
        "CCTV9", "CCTV10", "CCTV11", "CCTV12", "CCTV13", "CCTV14", "CCTV15", "CCTV16", "CCTV17",
        "CCTV 4K",
        "CETV1", "CETV2", "CETV4", "CGTN", "CGTN俄语", "CGTN法语", "CGTN西班牙语",
        "江苏卫视", "江苏城市", "江苏影视", "江苏新闻", "江苏综艺", "江苏体育休闲", "江苏国际", "江苏教育",
        "盐城1套", "盐城2套",
        "安徽卫视", "北京卫视", "兵团卫视", "重庆卫视", "东方卫视", "东南卫视", "甘肃卫视", "广东卫视",
        "广西卫视", "贵州卫视", "海南卫视", "河北卫视", "黑龙江卫视", "河南卫视", "湖北卫视", "湖南卫视",
        "江西卫视", "吉林卫视", "辽宁卫视", "内蒙古卫视", "宁夏卫视", "青海卫视", "三沙卫视", "陕西卫视",
        "山东卫视", "山西卫视", "深圳卫视", "四川卫视", "天津卫视", "厦门卫视", "新疆卫视", "西藏卫视",
        "云南卫视", "浙江卫视", "山东教育卫视",
        "优漫卡通", "卡酷少儿", "金鹰卡通", "金鹰纪实",
        "财富天下", "东方财经", "中国天气", "书画频道", "快乐垂钓", "文物宝库", "梨园", "武术世界",
        "法治天地", "生活时尚", "都市剧场"
    ]
}

# ---------------------------------------------------------------------
# [FIX-P1-5] 标题清洗：全部改为"尾部锚定"或"带位置约束"，不再无差别删除
#            任意位置的 4-8 位数字。
#   · 保护 "1818黄金眼" / "12306服务台" / "1080P影院" / "007"（数字在开头或中间）
#   · [FIX-M1] 尾部数字规则收敛为"合法 8 位日期"，不再无差别删 4-8 位纯数字或
#     "空格/横线 + 1-3 位数字" —— 否则 "Formula 1" / "阿波罗 13" / "巅峰对决2026"
#     等正常标题会被误伤；仍保留集数/日期后缀的精确清理。
#   · 清理结果若为空则回退原值（见 process_source_file），确保"只增不减"
# ---------------------------------------------------------------------
TITLE_CLEAN_REGEX = re.compile(
    r'[-–—]\s*\d{4,8}\s*$'                                    # -20260827（尾部）
    r'|[-–—]\s*\d{4}\s*[-–—]\s*\d{1,2}\s*$'                   # -2026-08（尾部）
    r'|[（(]\s*(?:第)?\s*\d{1,3}\s*(?:[集期回])?\s*[)）]\s*$'   # (12) / （第8期）（尾部）
    r'|第\s*\d{1,3}\s*[集期回]\s*$'                             # 第25集（尾部）
    r'|(?<=[^\d])20\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\s*$'  # 尾部 8 位日期
)
SUFFIX_CLEAN_REGEX = re.compile(r'(?i)\s*4K|\s*HD|高清|超清|SDR|HDR|[\s\-_\[\]()（）]')
CCTV_CLEAN_REGEX = re.compile(r'^CCTV-?(\d{1,2})(\+|PLUS|＋)?', re.IGNORECASE)
# 4K/8K 需在 CCTV_CLEAN_REGEX 之前判定，否则 "CCTV4K" 会被截断成 "CCTV4"
CCTV_4K_RE = re.compile(r'^CCTV-?\s*4K', re.IGNORECASE)
CCTV_8K_RE = re.compile(r'^CCTV-?\s*8K', re.IGNORECASE)

# [FIX-P1-8] "包装/导视/测试" 极易作为正常标题的一部分出现（新闻包装、节目导视、压力测试）。
#            加前接约束：仅当前一个字符不是汉字时才命中。只减少误剔除，不新增剔除规则。
GARBAGE_KWS = re.compile(
    r'片头|片尾|广告|垫片|台呼|收台|串联|无节目|未能提供节目'
    r'|(?<![一-鿿])包装'
    r'|(?<![一-鿿])导视'
    r'|(?<![一-鿿])测试'
)
GARBAGE_TITLES = frozenset({"111", "222", "333", "无", "暂无节目", "节目待定"})
_SHORT_KWS = frozenset({"新闻", "天气", "快讯", "简讯", "13点", "13:", "13："})
_LONG_KWS = frozenset({"电影", "剧场", "影院"})
_BRACKETS = frozenset("()（）")

# 只保留数字字符，用于从 EPG 时间字符串中提取 YYYYMMDDHHMMSS（旧逻辑保留作兜底）
_NON_DIGIT_TRANS = str.maketrans('', '', ''.join(chr(i) for i in range(128) if not chr(i).isdigit()))
# [FIX-P0-4] 先剥离尾部时区，再取时间主体，避免时区数字被并进日期时间
_TZ_SUFFIX_RE = re.compile(r'\s*([+-]\d{2}:?\d{2}|[Zz])\s*$')
# =======================================================================


def _create_safe_parser():
    """创建禁用外部实体解析的 XMLParser，防止 XXE 攻击；兼容裁剪版 Python。"""
    try:
        return ET.XMLParser(resolve_entities=False)
    except TypeError:
        return ET.XMLParser()


@lru_cache(maxsize=64)
def _localname(tag: str) -> str:
    """去掉 XML 命名空间前缀。标签种类屈指可数，缓存后实测比 split 快 1.65 倍。"""
    return tag.rsplit('}', 1)[-1]


class _LimitedReader:
    """[FIX-P2-12] 对解压流做累计字节数限制，防止 gzip 炸弹拖垮低内存设备。

    超限后返回空字节，使 iterparse 以 EOF / ParseError 结束，
    从而走已有的"保留已读取节目"降级分支 —— 不抛新异常、不中断任务。
    """
    def __init__(self, raw, limit: int):
        self._raw = raw
        self._limit = limit
        self._total = 0
        self.truncated = False

    def read(self, size=-1):
        if self.truncated:
            return b''
        try:
            data = self._raw.read(size)
        except Exception:
            return b''
        if data:
            self._total += len(data)
            if self._total > self._limit:
                self.truncated = True
                keep = self._limit - (self._total - len(data))
                data = data[:keep] if keep > 0 else b''
        return data

    def tell(self):
        # [FIX-A2] 提供已读取字节数，供解析中断时量化损失范围（此前缺少该方法）
        return self._total

    def close(self):
        try:
            self._raw.close()
        except Exception:
            pass


def _stream_pos_human(stream) -> str:
    """[FIX-A2] 尽量取得流的已读取位置（自适应 KB/MB）；无法取得时返回 "未知"（不影响主流程）。"""
    try:
        if stream is None:
            return "未知"
        tell = getattr(stream, "tell", None)
        if not callable(tell):
            return "未知"
        n = tell()
        if n >= 1024 * 1024:
            return f"{n / (1024.0 * 1024.0):.2f} MB"
        return f"{n / 1024.0:.1f} KB"
    except Exception:
        return "未知"


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def load_config():
    """[FIX-P2-19] 增加类型校验：配置结构非法时回退默认值，避免静默出错。"""
    # 浅拷贝即可：元素是不可变字符串，无需 deepcopy
    config = {"channels": {"needed": list(DEFAULT_CHANNELS["needed"])}}
    # 运行期动态推导路径，避免沿用导入时固化的常量
    channels_file = os.path.join(PERSIST_DIR, "channels.json")
    if os.path.exists(channels_file):
        try:
            with open(channels_file, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if not isinstance(loaded, dict):
                log("[WARN] 频道配置文件结构非法(应为 JSON 对象)，使用默认配置")
            else:
                val = loaded.get("needed")
                if isinstance(val, list) and val and all(isinstance(x, str) for x in val):
                    config["channels"]["needed"] = val
                elif "needed" in loaded:
                    log("[WARN] 配置项 [needed] 类型非法(应为非空字符串列表)，忽略并使用默认值")
            log("[INFO] 已加载外部频道配置")
        except Exception as e:
            log(f"[WARN] 加载配置失败: {e}，使用默认配置")
    else:
        try:
            os.makedirs(os.path.dirname(channels_file) or ".", exist_ok=True)
            with open(channels_file, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_CHANNELS, f, ensure_ascii=False, indent=2)
            log(f"[INFO] 已创建默认配置: {channels_file}")
        except Exception as e:
            log(f"[WARN] 创建默认配置失败: {e}")
    return config


# [FIX-N2] 只有这两个频道按"包含关键词"匹配（应对上游改名），其他频道仍要求名称一致
KEYWORD_CHANNELS = {
    "CETV4": re.compile(r'(?:中国教育(?:电视台)?-?[4四]|CETV-?4)(?![0-9Kk])', re.IGNORECASE),
    "江苏教育": re.compile(r'江苏教育'),
}


@lru_cache(maxsize=8192)                   # [FIX-P2-17] 频道名集合很小，缓存避免每条节目重复计算
def clean_suffix(name_str: str) -> str:
    if not name_str:
        return ""
    name_str = name_str.strip()

    if CCTV_4K_RE.match(name_str):
        return "CCTV 4K"
    if CCTV_8K_RE.match(name_str):
        return "CCTV 8K"

    m = CCTV_CLEAN_REGEX.match(name_str)
    if m:
        return f"CCTV{m.group(1)}{'+' if m.group(2) else ''}"

    if "江苏体育" in name_str or "江苏休闲" in name_str or "江苏休息" in name_str:
        return "江苏体育休闲"

    return SUFFIX_CLEAN_REGEX.sub('', name_str).strip()


def _split_compact_time(s: str):
    """快路径：把紧凑格式 YYYYMMDDHHMMSS[±HHMM] 拆成 (14 位数字, 时区串)。

    这是 XMLTV 源的绝对主流格式，按位置切片比走正则快 2.6 倍。
    只有时区尾巴能被明确识别时才返回结果，否则返回 None 交由慢路径处理，
    确保与慢路径（含畸形输入如尾随双 Z）逐例一致。
    """
    if len(s) < 14 or not s[:14].isdigit():
        return None
    tail = s[14:].strip().upper().replace(":", "")
    # 时区尾巴必须是空 / Z / ±HHMM 三者之一，否则回退（如 "ZZ"、"+0800Z"）
    if not tail or tail == "Z" or (len(tail) == 5 and tail[0] in "+-" and tail[1:].isdigit()):
        return s[:14], (tail or None)
    return None


# [FIX-A4] 200000 → 8192：实测 15 万条唯一时间场景下命中数完全相同（11520），
#   峰值内存由 52.2 MB 降到 25.3 MB；真实 EPG 场景 currsize 仅几百，行为完全一致。
@lru_cache(maxsize=8192)                   # [FIX-P2-17] 时间字符串重复度较高，缓存抵消"先解析后过滤"的开销
def parse_epg_time(time_str: str):
    """[FIX-P0-4] 解析 EPG 时间并归一化到 +0800。

    关键修正：先用正则剥离尾部时区，再从剩余部分取数字。
    旧实现"抹掉全部非数字后取前 14 位"会把时区的 0800 并进时间，
    导致 '202608271200 +0800' 被静默解析成 12:00:08。
    """
    if not time_str:
        return None

    s = time_str.strip()
    if not s:
        return None

    # 1) 快路径：见 _split_compact_time。非紧凑格式（缺秒 / ISO / 中文日期）
    #    与无法识别的时区尾巴一律落到下面的慢路径，结果不变。
    _fast = _split_compact_time(s)
    if _fast:
        digits, tz_str = _fast
    else:
        # 2) 慢路径：先剥离尾部时区，再从时间主体中提取数字
        #    （\D 覆盖中文等 Unicode 非数字字符）
        m_tz = _TZ_SUFFIX_RE.search(s)
        tz_str = m_tz.group(1).upper().replace(":", "") if m_tz else None
        digits = re.sub(r'\D', '', s[:m_tz.start()] if m_tz else s)
        if len(digits) >= 14:
            digits = digits[:14]
        elif len(digits) == 12:
            digits += "00"                 # 缺秒
        elif len(digits) == 8:
            # [FIX-C5] 原补 "0000" 只得 12 位，下方 digits[12:14] 取到空串 → int("")
            # 抛 ValueError 被吞，本兜底分支永远返回 None。补 6 个 0 凑满 14 位，
            # 表示当天 00:00:00，让"仅日期"格式真正可用。
            digits += "000000"             # 仅日期 → 当日 00:00:00
        else:
            # 兜底：回退 v16.2.5 实现，确保不比修复前更差
            digits = time_str.translate(_NON_DIGIT_TRANS)[:14]
            if len(digits) < 14:
                return None

    try:
        dt = datetime(
            int(digits[:4]), int(digits[4:6]), int(digits[6:8]),
            int(digits[8:10]), int(digits[10:12]), int(digits[12:14])
        )
    except ValueError:
        return None

    if not tz_str:
        return dt

    if tz_str == "Z":
        return dt + timedelta(hours=8)

    if len(tz_str) >= 5 and tz_str[0] in "+-":
        sign = 1 if tz_str[0] == "+" else -1
        try:
            src_h = int(tz_str[1:3])
            src_m = int(tz_str[3:5])
            src_offset = timedelta(hours=sign * src_h, minutes=sign * src_m)
            target_offset = timedelta(hours=8)
            return dt - src_offset + target_offset
        except ValueError:
            pass
    return dt


def unescape_completely(text: str) -> str:
    """彻底反转义字符串，消除多重/二次转义残余 (例如 &amp;apos; -> &apos; -> ')

    注：对已正常解析的文本 html.unescape 是幂等的（结果不变即跳出），
    不会造成额外漂移；多层处理专为源数据的双重转义而设，属有意保留。
    """
    if not text:
        return ""
    for _ in range(10):
        if '&' not in text or ';' not in text:
            break
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    return text


def get_repaired_xml_stream(file_path: str):
    if str(file_path).lower().endswith('.gz'):
        log(f"[INFO] 启用内存流式解压: {os.path.basename(file_path)}")
        # [FIX-P2-12] 包一层限流读取器，超限自动截断
        return _LimitedReader(gzip.open(file_path, 'rb'), MAX_XML_SIZE)

    file_size = os.path.getsize(file_path)
    if file_size == 0:
        return io.BytesIO(b"<tv></tv>")

    with open(file_path, 'rb') as f:
        read_size = min(4096, file_size)
        f.seek(-read_size, os.SEEK_END)
        tail = f.read()
        if b'</tv>' in tail:
            return open(file_path, 'rb')

    log(f"[WARN] 发现 {os.path.basename(file_path)} 结尾缺失，启动内存流修复...")
    scan_size = min(128 * 1024, file_size)
    with open(file_path, 'rb') as f:
        f.seek(-scan_size, os.SEEK_END)
        tail_data = f.read()

    last_prog = tail_data.rfind(b'</programme>')
    last_chan = tail_data.rfind(b'</channel>')
    valid_offset = max(
        last_prog + len(b'</programme>') if last_prog != -1 else -1,
        last_chan + len(b'</channel>') if last_chan != -1 else -1
    )

    if valid_offset > 0:
        cut_point = (file_size - scan_size) + valid_offset
        with open(file_path, 'rb') as f:
            valid_content = f.read(cut_point)
        return io.BytesIO(valid_content + b'\n</tv>')

    return io.BytesIO(b"<tv></tv>")


def _effective_stop(p: dict) -> datetime:
    """统一的"有效结束时间"：原始 stop 可用则用之，否则按标题类型估算。

    [FIX-P0-2 配套] 融合阶段（区间重叠判定）与写盘阶段（时段收口）
    共用同一套逻辑，避免两处算法不一致导致的时段错乱。
    """
    s = p["start"]
    e = p["stop"]
    if e and e > s:
        return e
    est_m = 15 if any(kw in p["title"] for kw in _SHORT_KWS) else \
            90 if any(kw in p["title"] for kw in _LONG_KWS) else 45
    return s + timedelta(minutes=est_m)


def _interval_free(occupied: list, s: datetime, e: datetime) -> bool:
    """occupied 为按起点升序、且互不重叠的区间列表；判断 [s,e) 是否与之无重叠。

    [FIX-C3] 插入前必经本函数校验，故 occupied 恒不重叠 —— 只需二分定位后
    检查左右两个相邻区间：更靠前的区间其终点必 <= 前者的起点 <= s，
    更靠后的区间其起点必 >= 后者的起点，不可能跨越过来。O(n) 降为 O(log n)。
    """
    i = bisect.bisect_right(occupied, (s, _DT_MAX))   # 第一个"起点 > s"的位置
    if i:
        os_, oe_ = occupied[i - 1]                    # 起点 <= s 的最后一个
        if oe_ > s and e > os_:
            return False
    if i < len(occupied):
        os_, oe_ = occupied[i]                        # 起点 > s 的第一个
        if s < oe_ and e > os_:
            return False
    return True


def _free_part(occupied: list, p: dict):
    """返回 p 让开更高优先级时段后的部分；完全不重叠原样返回，剩余不足 15 分钟返回 None。"""
    s, e = p["start"], _effective_stop(p)
    if _interval_free(occupied, s, e):
        return p
    parts, cur = [], s
    for os_, oe_ in occupied:
        if oe_ <= cur or os_ >= e:
            continue
        if os_ > cur:
            parts.append((cur, os_))
        cur = max(cur, oe_)
    if cur < e:
        parts.append((cur, e))
    if not parts:
        return None
    a, b = max(parts, key=lambda x: x[1] - x[0])
    if b - a < timedelta(minutes=15):
        return None
    return dict(p, start=a, stop=b)


def _is_keyword_candidate(name: str) -> bool:
    """[FIX-N2] 是否为教育频道关键词候选（含上游改名变体）。"""
    return any(p.search(name) for p in KEYWORD_CHANNELS.values())


def _apply_keyword_channels(pool: dict, needed_ch: frozenset, filename: str) -> dict:
    """[FIX-N2] 整个源读完后再归并（兼容频道声明与节目交错的源）。同名频道有节目时优先。"""
    for target, pattern in KEYWORD_CHANNELS.items():
        if target not in needed_ch or target in pool:
            continue
        hits = sorted((n for n in pool if n not in needed_ch and pattern.search(n)),
                      key=lambda n: (len(n), n))
        if not hits:
            continue
        if len(hits) > 1:
            log(f"[WARN] {filename}: {target} 匹配到多个频道 {hits}，只取 {hits[0]}")
        pool[target] = pool.pop(hits[0])
    return {ch: progs for ch, progs in pool.items() if ch in needed_ch}


def process_source_file(filename: str, valid_dates: frozenset, needed_ch: frozenset):
    """解析单个源。返回 (节目池, 中断原因)：中断原因为 None 表示完整读取。"""
    path = os.path.join(WORKDIR, filename)
    if not os.path.exists(path):
        return {}, None

    try:
        size = os.path.getsize(path)
        if size == 0:
            log(f"[WARN] 文件为空，跳过: {filename}")
            return {}, None
        if size > MAX_XML_SIZE:
            log(f"[ERROR] 文件过大，跳过: {filename} ({size} B)")
            return {}, None
    except OSError as e:
        log(f"[ERROR] 无法访问 [{filename}]: {e}")
        return {}, None

    is_a = (filename == FILE_A)
    is_b = (filename == BASE_SOURCE)
    window_start = datetime.combine(min(valid_dates), datetime.min.time())

    local_map = {}
    pool = {}
    count_pr, valid_pr, unmapped_pr, matched_ch = 0, 0, 0, 0
    parse_broken = None                        # [FIX-A2] 非 None 表示本次解析异常终止

    stream = None
    try:
        # [FIX-P1-7] 流获取移入 try：单个源损坏(如伪 .gz)只跳过该源，不再终止整个任务
        stream = get_repaired_xml_stream(path)

        # [FIX-P0-3] 捕获根引用，每处理完一个元素即 clear() 自身并清空根的子节点。
        # 仅 elem.clear() 会让已处理元素持续挂在根上，实测 15 万条累积 5 万个残留，
        # 低内存设备上会 OOM。这是标准库推荐做法，无需 lxml。
        context = ET.iterparse(stream, events=('start', 'end'), parser=_create_safe_parser())
        try:
            _, root = next(context)        # 首个 start 事件即根元素 <tv>
        except StopIteration:
            log(f"[WARN] {filename} 内容为空或无有效根元素，跳过")
            return {}, None

        for event, elem in context:
            if event != 'end':
                continue
            tag = _localname(elem.tag)

            if tag == 'channel':
                ch_id = elem.get('id', '').strip()
                if ch_id:
                    disp = ch_id
                    for child in elem:
                        if _localname(child.tag) == 'display-name' and child.text:
                            disp = unescape_completely(child.text.strip())
                            break
                    local_map[ch_id] = disp
                elem.clear()
                root.clear()

            elif tag == 'programme':
                count_pr += 1
                ch_attr = elem.get('channel', '').strip()
                real_name = local_map.get(ch_attr)
                if real_name is None:
                    # [FIX-P2-16] 记录 <channel> 未先行出现的情况，仅告警
                    unmapped_pr += 1
                    real_name = ch_attr
                clean_id = clean_suffix(real_name)

                if clean_id in needed_ch or _is_keyword_candidate(clean_id):
                    matched_ch += 1
                    # [FIX-P0-1] 先归一化到本地时间，再按"本地日期"判窗口。
                    # 旧实现用源字符串前 8 位，既不支持 ISO 格式，
                    # 也会按源时区日期筛掉窗口内的跨时区节目。
                    dt_start = parse_epg_time(elem.get('start', ''))
                    # [FIX-M2] 跨零点节目：开始于窗口前一天、结束于窗口内的也要保留
                    dt_stop = parse_epg_time(elem.get('stop', ''))
                    crosses_in = (
                        dt_start is not None and dt_stop is not None
                        and window_start - timedelta(days=1) <= dt_start < window_start < dt_stop
                    )
                    if dt_start is not None and (dt_start.date() in valid_dates or crosses_in):
                        title, fallback = '', ''
                        for child in elem:
                            if _localname(child.tag) != 'title' or not child.text:
                                continue
                            t = child.text.strip()
                            if not t:
                                continue
                            # [FIX-P1-10] 优先取 lang="zh"，避免英文标题顶替中文
                            lang = (child.get('lang') or '').strip().lower()
                            if lang.startswith('zh'):
                                title = t
                                break
                            if not fallback:
                                fallback = t
                        if not title:
                            title = fallback

                        # [FIX-C0][P0] 标题可能为空（源里 <title></title> 或纯空白标题）。
                        # 此时绝不能碰 title[-1]：那会抛 IndexError，被外层 except 捕获后
                        # 整个源的解析就此中断，其后成千上万条正常节目跟着一起丢，
                        # 且丢量完全不可见（日志只会显示"解析中断"）。
                        # 这里不额外分支 —— 空标题会一路走到最后的 "if title and ..."
                        # 被自然拒掉（无标题的节目本就没有意义），下方所有下标访问
                        # 均已加 "title and" 前置判空。

                        # 1. 彻底解除二次/多重 HTML 转义
                        title = unescape_completely(title)

                        # 2. 剥离集数、日期、数字后缀
                        #    [FIX-P1-5] 清洗后为空则回退原值，保证不因清洗丢节目
                        cleaned = TITLE_CLEAN_REGEX.sub('', title).strip()
                        if cleaned:
                            title = cleaned

                        # 3. 安全清理：统一中英文括号计数，仅清理末尾多余的孤立括号。
                        #    只有以括号结尾时才需要计数（绝大多数标题直接跳过，实测 3.5×）
                        if title and title[-1] in _BRACKETS:
                            left = title.count('(') + title.count('（')
                            right = title.count(')') + title.count('）')
                            if right > left:
                                title = re.sub(r'[\)）]+$', '', title).strip()
                            elif left > right:
                                title = re.sub(r'[\(（]+$', '', title).strip()

                        if title and title not in GARBAGE_TITLES and not GARBAGE_KWS.search(title):
                            prio = 1 if is_b else (2 if is_a else 3)
                            pool.setdefault(clean_id, []).append({
                                "start": dt_start,
                                "stop": dt_stop,
                                "title": title,
                                "prio": prio
                            })
                            valid_pr += 1
                elem.clear()
                root.clear()

    except (ET.ParseError, EOFError, zlib.error, gzip.BadGzipFile, OSError) as e:
        # [FIX-P1-7] 把 gzip/IO 相关异常也纳入"可恢复"类别
        # [FIX-A2] 补上中断位置（已读取流字节数），让"丢了多少"从完全不可见变为可估算
        parse_broken = f"{type(e).__name__}: {e}"
        log(f"[WARN] XML/Gzip 数据流中断或损坏 [{filename}]: {e}，"
            f"中断处已读取 {_stream_pos_human(stream)}，保留已读取的 {valid_pr} 条有效节目")
    except Exception as e:
        parse_broken = f"{type(e).__name__}: {e}"
        log(f"[ERROR] 处理异常 [{filename}]: {e}")
    finally:
        # [FIX-P2-12] 截断提示放在 finally，确保即使解析因截断中断也能记录
        if isinstance(stream, _LimitedReader) and stream.truncated:
            log(f"[WARN] {filename} 解压体积超过上限 {MAX_XML_SIZE} B，"
                f"已安全截断并保留已读取部分（非错误）")
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass

    # [FIX-A2] 解析异常终止时不再写"解析完毕"——原措辞会让运维误以为源已完整读取，
    # 而实际上后半部分被静默丢弃（丢失量此前完全不可见）。
    if parse_broken is not None:
        log(f"[WARN] {filename} 解析⚠️中断(未完整读取) | 映射频道: {len(local_map)} | "
            f"已读取节目: {count_pr} | 窗口保留: {valid_pr} | 原因: {parse_broken}")
    else:
        log(f"[INFO] {filename} 解析完毕 | 映射频道: {len(local_map)} | 读取节目: {count_pr} | 窗口保留: {valid_pr}")

    # [FIX-P2-15] 可观测性：区分"频道没匹配上"与"日期被过滤"，避免误报误导排障
    if count_pr > 0 and matched_ch == 0:
        log(f"[WARN][!] {filename}: {count_pr} 条节目无一匹配到目标频道名单。"
            f"请核对频道名规范化结果（clean_suffix 输出）与 channels.json 的 needed 列表是否一致")
    elif count_pr > 0 and valid_pr == 0:
        log(f"[WARN][!] {filename}: {matched_ch} 条节目匹配到频道，但全部被日期窗口过滤。"
            f"请核对系统时钟与源数据日期（窗口={sorted(d.isoformat() for d in valid_dates)}）")
    # [FIX-P2-16] 可观测性：大量节目未能在 <channel> 中找到映射
    if count_pr > 0 and unmapped_pr > count_pr * 0.5:
        log(f"[WARN] {filename}: {unmapped_pr}/{count_pr} 条节目未在 <channel> 中找到映射，"
            f"该源可能是 channel/programme 顺序非规范，已退化为按 channel id 匹配")

    return _apply_keyword_channels(pool, needed_ch, filename), parse_broken


def merge_pools(pools: list):
    """[FIX-P0-2] 多源融合。

    旧实现：某天只要存在任意一条最高优先级数据，就丢弃当天全部低优先级数据
            （实测 B源 2 条 + C源 14 条 -> 仅剩 2 条）。
    新实现：高优先级先占位铺满时间轴，低优先级只填补尚未覆盖的时间空隙。
            —— 高优先级源完整时行为与旧实现完全一致；不完整时才补充，只增不减。
    """
    if not pools:
        return {}

    merged = {}
    for pool in pools:
        for ch_id, progs in pool.items():
            merged.setdefault(ch_id, []).extend(progs)

    result = {}
    for ch_id, progs in merged.items():
        if STRICT_PRIORITY:
            # 回滚模式：每天只保留最高优先级（序号最小）那一层作为候选
            best = {}
            for p in progs:
                day = p["start"].date()
                best[day] = min(best.get(day, p["prio"]), p["prio"])
            progs = [p for p in progs if p["prio"] == best[p["start"].date()]]

        # [FIX-M3/M4] 按优先级分层：低层给更高层让位，部分重叠由 _free_part 裁剪
        # 保留 >=15 分钟的剩余片段；同层内的重叠由写盘阶段按下一条起点裁剪
        filtered = []
        occupied = []                  # 更高层占用的区间：升序、互不重叠
        for prio in sorted({p["prio"] for p in progs}):
            layer = []
            starts = set()
            for p in sorted((x for x in progs if x["prio"] == prio), key=lambda x: x["start"]):
                p = _free_part(occupied, p)
                if p is None or p["start"] in starts:
                    continue           # 同层同一起点只取第一条
                starts.add(p["start"])
                layer.append(p)
            layer.sort(key=lambda x: x["start"])
            for i, p in enumerate(layer):
                end = _effective_stop(p)
                if i + 1 < len(layer):
                    end = min(end, layer[i + 1]["start"])   # 异常长的 stop 不挡住后续时段
                bisect.insort(occupied, (p["start"], end))
            filtered.extend(layer)

        filtered.sort(key=lambda x: x["start"])
        result[ch_id] = filtered

    return result


def _write_programme(f, safe_ch: str, start: datetime, stop: datetime, title: str) -> None:
    """[FIX-N1] 统一写出一条 programme（真实节目与占位共用）。"""
    f.write(f'  <programme start="{start.strftime("%Y%m%d%H%M%S +0800")}" '
            f'stop="{stop.strftime("%Y%m%d%H%M%S +0800")}" channel="{safe_ch}">\n')
    f.write(f'    <title lang="zh">{escape(title)}</title>\n  </programme>\n')


def _gap_segments(spans: list, window_start: datetime):
    """[FIX-N1] 窗口内未被真实节目覆盖的时段，按 0/6/12/18 点切段。

    spans 为 (start, stop) 列表（naive +0800 时间）；window_start 亦须 naive，
    否则与 spans 比较会抛 TypeError（now_dt 在 main 中是 +0800 aware）。
    """
    end = window_start + timedelta(days=PLACEHOLDER_DAYS)
    cur = window_start
    for s, e in sorted(spans) + [(end, end)]:
        gap_end = min(s, end)
        while cur < gap_end:
            boundary = cur.replace(hour=cur.hour // 6 * 6, minute=0, second=0) + timedelta(hours=6)
            stop = min(boundary, gap_end)
            yield cur, stop
            cur = stop
        cur = max(cur, e)


def write_xml_atomic_stream(merged: dict, now_dt: datetime, target_path: str, needed_count: int):
    ch_count = len(merged)
    empty_ch = [ch for ch, progs in merged.items() if not progs]
    # 统计可完全在写盘前得出，无需先写一遍文件再判熔断
    real_prog_count = sum(len(v) for v in merged.values())
    filler_count = 0
    ch_with_prog = ch_count - len(empty_ch)
    coverage = (ch_with_prog / needed_count) if needed_count else 1.0

    # [FIX-P2-13] 临时文件带 pid 后缀：多实例并发时不再写同一个文件导致内容交错
    tmp_path = f"{target_path}.tmp.{os.getpid()}"
    safety_threshold = max(SAFETY_PROGRAMME_THRESHOLD, needed_count * MIN_PROG_PER_CHANNEL)

    # ---------------- 熔断判定（前置：命中时省掉一次完整写盘）----------------
    # [FIX-P1-6] 阈值 1：真实节目总数（沿用原判据，仅让常量重新生效）
    if real_prog_count < safety_threshold:
        log(f"[SECURITY] 触发熔断：真实节目 {real_prog_count} 低于动态阈值 {safety_threshold}"
            f"（= max({SAFETY_PROGRAMME_THRESHOLD}, {needed_count}×{MIN_PROG_PER_CHANNEL})），拒绝覆盖本地文件")
        return False

    # [FIX-P1-6] 阈值 2：频道覆盖率。极低才熔断，中等仅告警 —— 平稳优先
    if coverage < COVERAGE_FATAL_RATIO:
        log(f"[SECURITY] 触发熔断：有效频道覆盖率 {ch_with_prog}/{needed_count} "
            f"({coverage:.1%}) 低于 {COVERAGE_FATAL_RATIO:.0%}，判定上游源已失效，拒绝覆盖本地文件")
        return False
    if coverage < COVERAGE_WARN_RATIO:
        log(f"[WARN][!] 有效频道覆盖率偏低：{ch_with_prog}/{needed_count} ({coverage:.1%}) "
            f"< {COVERAGE_WARN_RATIO:.0%}，EPG 将包含较多“精彩节目”占位，请检查上游源")

    # [FIX-N1] 去掉 tzinfo：now_dt 由 main 传入 +0800 aware，而节目时间均为 naive
    window_start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    try:
        target_dir = os.path.dirname(target_path)
        if target_dir:
            os.makedirs(target_dir, exist_ok=True)

        sorted_ch = sorted(merged.keys())
        safe_names = {ch: escape(ch, entities={'"': "&quot;"}) for ch in sorted_ch}

        with open(tmp_path, 'w', encoding='utf-8', buffering=8192) as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n')
            f.write('<tv generator-info-name="EPG-Combiner v16.4.6" source-info-name="Multi-Source Fusion">\n')

            for ch_id in sorted_ch:
                safe_ch = safe_names[ch_id]
                f.write(f'  <channel id="{safe_ch}">\n')
                f.write(f'    <display-name>{safe_ch}</display-name>\n')
                f.write('  </channel>\n')

            for ch_id in sorted_ch:
                progs = merged[ch_id]
                safe_ch = safe_names[ch_id]

                spans = []
                n = len(progs)
                for i, p in enumerate(progs):
                    c_start = p["start"]
                    # [FIX-P0-2 配套] 与融合阶段共用同一套有效结束时间算法
                    base_stop_time = _effective_stop(p)

                    if i < n - 1:
                        n_start = progs[i + 1]["start"]
                        if n_start > c_start:
                            final_stop = min(base_stop_time, n_start)
                        else:
                            final_stop = c_start
                    else:
                        # 末条收口到次日 06:00
                        day_end = (c_start + timedelta(days=1)).replace(hour=6, minute=0, second=0)
                        final_stop = min(base_stop_time, day_end)
                    if final_stop <= c_start:
                        final_stop = c_start + timedelta(minutes=5)

                    spans.append((c_start, final_stop))
                    _write_programme(f, safe_ch, c_start, final_stop, p["title"])

                # [FIX-N1] 今天与明天的时间轴上，没有真实节目的时段一律补占位
                for seg_start, seg_stop in _gap_segments(spans, window_start):
                    _write_programme(f, safe_ch, seg_start, seg_stop, "精彩节目")
                    filler_count += 1

            f.write('</tv>\n')
            f.flush()
            os.fsync(f.fileno())

        os.replace(tmp_path, target_path)
        file_mb = os.path.getsize(target_path) / (1024 * 1024)
        log(f"[INFO] 原子写入完成: {target_path} ({file_mb:.2f} MB)")
        log(f"[STAT] {ch_count} 个频道 | 真实节目: {real_prog_count} | 写入总节点(含占位): {real_prog_count + filler_count}")
        log(f"[STAT] 有效频道覆盖率: {ch_with_prog}/{needed_count} ({coverage:.1%})")
        return True

    except Exception as e:
        log(f"[FATAL] 写入异常: {e}")
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        return False


def main():
    start_time = time.time()
    log("EPG 净化与融合引擎启动 (v16.4.6 稳定性修复版)")

    now_dt = datetime.now()
    if now_dt.year < 2020 or now_dt.year > 2099:
        log(f"[FATAL] 系统时间异常 ({now_dt})，拒绝执行以防止日期过滤错误！请检查 NTP 状态。")
        return 1

    # [FIX-A3] 时间归一化目标恒为 +0800。v16.4.1 起日期窗口已固定取 +0800 日期
    # （见下方 now_cst），不会再因本地时区非 +0800 而整体错一天；
    # 但日志时间戳与运行时刻仍按本地时区，故保留告警供运维核对设备时区配置。
    _local_off = None
    try:
        _local_off = now_dt.astimezone().utcoffset()
    except Exception:
        _local_off = None
    if _local_off is not None and _local_off != timedelta(hours=8):
        _off_h = _local_off.total_seconds() / 3600.0
        log(f"[WARN][!] 设备本地时区为 UTC{_off_h:+g}，与 EPG 归一化目标时区 +0800 不一致。"
            f"日期窗口已强制按 +0800 计算（不受影响），但日志时间戳与运行时刻仍为本地时区，"
            f"建议将系统时区设为 Asia/Shanghai（+0800）以免排障时混淆。")

    config = load_config()
    needed_channels = config["channels"]["needed"]

    # [FIX-C1] 节目时间一律归一化到 +0800，日期窗口必须用同一把尺子量。
    # 此前用设备本地日期：若本地时区不是 +0800，每天 08:00 之后会被算成"明天"，
    # 整天节目静默错位（丢掉明天、留着昨天），而年份检查拦不住这种错。
    # 设备时区本就是 +0800 时 now_cst.date() 与 now_dt.date() 完全相等，输出不变。
    now_cst = datetime.now(CST)

    # [FIX-P0-1] 日期窗口改用 date 对象集合，与归一化后的时间直接比对
    valid_dates = frozenset({
        now_cst.date(),
        (now_cst + timedelta(days=1)).date()
    })

    needed_ch = frozenset(needed_channels)
    pools = []
    truncated = []                         # [FIX-A2] 本次运行中解析中断的源
    for src in (BASE_SOURCE, FILE_C, FILE_A):
        pool, broken = process_source_file(src, valid_dates, needed_ch)
        if pool:
            pools.append(pool)
        if broken:
            truncated.append(src)

    merged = merge_pools(pools)

    # [FIX-A2] 汇总告警：只要有一个源解析中断，就在收尾处给出醒目提示。
    # 仅记录、不改变 success 判定 —— 保证不会把原本成功的任务变成失败。
    if truncated:
        log(f"[WARN][!] 本次有 {len(truncated)} 个源解析中断（{', '.join(truncated)}），"
            f"输出数据可能不完整。已按已读取部分继续处理，请核查上游源完整性。")

    # 补齐未覆盖频道（写盘阶段为其生成占位），needed_ch 去重后作为覆盖率分母
    # [FIX-C4] 按 needed_channels 的原始顺序遍历：此前直接遍历 frozenset，
    # 集合迭代序随进程 hash 随机化，同一份配置每次运行打印的顺序都不一样，
    # 不利于逐日比对日志定位"哪个频道新掉了"。
    seen_missing = set()
    missing_channels = []
    for ch in needed_channels:
        if ch in seen_missing:
            continue
        seen_missing.add(ch)
        if not merged.get(ch):
            missing_channels.append(ch)
    for ch in missing_channels:
        merged[ch] = []

    if missing_channels:
        log(f"[INFO] 探测到 {len(missing_channels)} 个频道无有效节目，将在写入时生成“精彩节目”兜底占位")

    # [FIX-C1] 传 now_cst 而非 now_dt：占位段起点必须与日期窗口同为 +0800 口径
    success = write_xml_atomic_stream(merged, now_cst, TARGET_EPG_PATH, len(needed_ch))

    elapsed = time.time() - start_time
    log(f"任务结束 ｜ 总耗时: {elapsed:.2f} 秒 ｜ 状态: {'成功' if success else '中断拦截'}")
    if not success:
        # [FIX-P2-20] 醒目收尾提示，便于 cron 日志/运维肉眼识别
        log("[ALERT] 本次未更新目标 EPG 文件，已保留上一版本。请检查上游源与系统时钟。")
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
