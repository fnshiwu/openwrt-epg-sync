import os, subprocess, sys, tempfile, unittest
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import clean_epg_only as c
import epgctl

DAYS = frozenset({date(2026, 12, 23), date(2026, 12, 24)})


def prog(start, stop, title, ch="CCTV1"):
    return (f'<programme start="{start} +0800" stop="{stop} +0800" channel="{ch}">\n'
            f'<title lang="zh">{title}</title></programme>\n')


def write(path, body):
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"<tv>\n{body}</tv>")


class CrossMidnight(unittest.TestCase):
    def test_keeps_only_programmes_reaching_into_window(self):
        with tempfile.TemporaryDirectory() as d:
            c.WORKDIR = d
            write(f"{d}/epg_b.xml",
                  prog("20261222233000", "20261223013000", "跨零点")
                  + prog("20261222200000", "20261222210000", "昨天")
                  + prog("20261222230000", "20261223000000", "零点结束")
                  + prog("20261222234000", "20261222235400", "早结束"))
            pool, _ = c.process_source_file("epg_b.xml", DAYS, frozenset({"CCTV1"}))
        # FIX-O1：23:55 之后结束（含恰好 00:00:00）纳入窗口；23:54 结束仍排除
        self.assertEqual([p["title"] for p in pool["CCTV1"]], ["跨零点", "零点结束"])

    def test_bridge_stop_absorbs_midnight_gap(self):
        # FIX-O2：上一条被上游切在 23:58，下一条 00:30 开始 → 跨零点 2 小时内衔接
        d = datetime(2026, 12, 23)
        stop_near_midnight = datetime(2026, 12, 22, 23, 58)
        self.assertEqual(
            c._bridge_stop(datetime(2026, 12, 22, 22, 0), stop_near_midnight, d.replace(hour=0, minute=30)),
            d.replace(hour=0, minute=30))
        self.assertEqual(
            c._bridge_stop(datetime(2026, 12, 22, 22, 0), stop_near_midnight, d.replace(hour=1, minute=58)),
            d.replace(hour=1, minute=58))    # 恰好 2 小时仍衔接
        self.assertEqual(
            c._bridge_stop(datetime(2026, 12, 22, 22, 0), stop_near_midnight, d.replace(hour=2, minute=0)),
            stop_near_midnight)              # 超过 2 小时不衔接，收口至零点
        self.assertEqual(
            c._bridge_stop(datetime(2026, 12, 22, 22, 0), stop_near_midnight, None),
            d)
        # 普通时段 5 分钟内碎缝吸收，超过 5 分钟不吸收
        self.assertEqual(
            c._bridge_stop(d.replace(hour=8), d.replace(hour=9, minute=3), d.replace(hour=9, minute=7)),
            d.replace(hour=9, minute=7))
        self.assertEqual(
            c._bridge_stop(d.replace(hour=8), d.replace(hour=9), d.replace(hour=9, minute=10)),
            d.replace(hour=9))

    def test_cross_midnight_programme_is_split_at_zero(self):
        # FIX-O3：跨零点节目在 00:00 拆两条，次日续段标题加「（续）」，之间不插占位
        with tempfile.TemporaryDirectory() as d:
            old = (c.SAFETY_PROGRAMME_THRESHOLD, c.MIN_PROG_PER_CHANNEL)
            c.SAFETY_PROGRAMME_THRESHOLD, c.MIN_PROG_PER_CHANNEL = 1, 1
            try:
                merged = {"CCTV1": [{
                    "start": datetime(2026, 12, 22, 23, 30),
                    "stop": datetime(2026, 12, 23, 0, 30),
                    "title": "跨零点", "prio": 1}]}
                ok = c.write_xml_atomic_stream(merged, datetime(2026, 12, 22, 0, 0),
                                               f"{d}/out.xml", 1)
                self.assertTrue(ok)
                xml = open(f"{d}/out.xml", encoding="utf-8").read()
            finally:
                c.SAFETY_PROGRAMME_THRESHOLD, c.MIN_PROG_PER_CHANNEL = old
        self.assertIn('start="20261222233000 +0800" stop="20261223000000 +0800"', xml)
        self.assertIn('<title lang="zh">跨零点</title>', xml)
        self.assertIn('start="20261223000000 +0800" stop="20261223003000 +0800"', xml)
        self.assertIn('<title lang="zh">跨零点（续）</title>', xml)
        self.assertNotIn('stop="20261223000000 +0800" start="20261223000000 +0800"', xml)

    def test_lower_priority_cannot_overlap_across_midnight(self):
        def p(s, e, t, prio):
            return {"start": s, "stop": e, "title": t, "prio": prio}
        hi = p(datetime(2026, 12, 22, 23, 30), datetime(2026, 12, 23, 1, 30), "高", 1)
        lo = p(datetime(2026, 12, 23, 0, 0), datetime(2026, 12, 23, 1, 0), "低", 2)
        out = c.merge_pools([{"CCTV1": [hi]}, {"CCTV1": [lo]}])
        self.assertEqual([x["title"] for x in out["CCTV1"]], ["高"])


class Merge(unittest.TestCase):
    def titles(self, items, strict=False):
        day = datetime(2026, 12, 23)
        progs = [{"start": day + timedelta(hours=a), "title": t, "prio": pr,
                  "stop": None if b is None else day + timedelta(hours=b)}
                 for a, b, t, pr in items]
        old, c.STRICT_PRIORITY = c.STRICT_PRIORITY, strict
        try:
            return [p["title"] for p in c.merge_pools([{"X": progs}])["X"]]
        finally:
            c.STRICT_PRIORITY = old

    def test_same_source_overlap_keeps_all(self):
        self.assertEqual(self.titles([(8, 9.1, "A", 1), (9, 10, "B", 1)]), ["A", "B"])
        self.assertEqual(self.titles([(0, 24, "整天", 1), (9, 10, "B", 1)]), ["整天", "B"])
        self.assertEqual(self.titles([(8, None, "A", 1), (8.5, None, "B", 1)]), ["A", "B"])

    def test_lower_priority_yields_and_fills(self):
        items = [(0, 24, "整天", 1), (9, 10, "B", 1), (9.5, 10.5, "撞", 2), (11, 12, "补", 2)]
        self.assertEqual(self.titles(items), ["整天", "B", "撞", "补"])

    def test_strict_cross_midnight(self):
        items = [(-0.5, 1, "低", 2), (0, 1, "高", 1)]
        self.assertEqual(self.titles(items, strict=True), ["低", "高"])   # 低优裁剪到零点为止


class Gaps(unittest.TestCase):
    def test_partial_day_is_filled(self):
        day = datetime(2026, 12, 23)
        spans = [(day - timedelta(hours=1), day + timedelta(minutes=30)),
                 (day + timedelta(hours=7), day + timedelta(hours=23))]
        segs = list(c._gap_segments(spans, day))
        self.assertEqual(segs[0], (day + timedelta(minutes=30), day + timedelta(hours=6)))
        self.assertEqual(segs[1], (day + timedelta(hours=6), day + timedelta(hours=7)))
        self.assertEqual(segs[-1][1], day + timedelta(days=2))

    def test_overlapping_lower_priority_is_clipped(self):
        day = datetime(2026, 12, 23)
        low = {"start": day, "stop": day + timedelta(hours=1), "title": "低", "prio": 2}
        high = {"start": day + timedelta(minutes=40), "stop": day + timedelta(hours=2),
                "title": "高", "prio": 1}
        out = c.merge_pools([{"X": [high]}, {"X": [low]}])["X"]
        self.assertEqual([(p["title"], p["stop"]) for p in out][0], ("低", high["start"]))

    def test_keyword_channels(self):
        need = frozenset({"CETV4", "江苏教育", "CCTV1"})
        def match(*names):
            return c._apply_keyword_channels({n: [n] for n in names}, need, "t")
        for n in ["中国教育4台", "中国教育四台", "中国教育-4", "中国教育电视台四套"]:
            self.assertEqual(match(n), {"CETV4": [n]}, n)
        for n in ["江苏教育电视台", "江苏教育台", "江苏教育频道"]:
            self.assertEqual(match(n), {"江苏教育": [n]}, n)
        self.assertEqual(match("中国教育40", "CETV4K", "浙江教育"), {})
        self.assertEqual(match("江苏教育", "江苏教育电视台"), {"江苏教育": ["江苏教育"]})

    def test_interleaved_source(self):
        with tempfile.TemporaryDirectory() as d:
            c.WORKDIR = d
            ch = lambda n: f'<channel id="{n}"><display-name>{n}</display-name></channel>\n'
            write(f"{d}/epg_b.xml",
                  ch("CCTV1") + prog("20261223080000", "20261223090000", "甲")
                  + ch("江苏教育电视台")
                  + prog("20261223080000", "20261223090000", "乙", "江苏教育电视台"))
            pool, _ = c.process_source_file("epg_b.xml", DAYS, frozenset({"CCTV1", "江苏教育"}))
        self.assertEqual(sorted(pool), ["CCTV1", "江苏教育"])


class Bridge(unittest.TestCase):
    def test_midnight_cut_and_tiny_gaps(self):
        t = lambda d, h, m: datetime(2026, 12, d, h, m)
        start, cut = t(26, 23, 1), t(26, 23, 59)
        self.assertEqual(c._bridge_stop(start, cut, t(27, 0, 30)), t(27, 0, 30))
        self.assertEqual(c._bridge_stop(start, cut, None), t(27, 0, 0))
        self.assertEqual(c._bridge_stop(start, cut, t(27, 1, 6)), t(27, 1, 6))
        self.assertEqual(c._bridge_stop(start, cut, t(27, 2, 0)), cut)   # 超过 2 小时不延续
        self.assertEqual(c._bridge_stop(t(26, 9, 0), t(26, 9, 58), t(26, 10, 0)), t(26, 10, 0))
        self.assertEqual(c._bridge_stop(t(26, 9, 0), t(26, 9, 30), t(26, 10, 0)), t(26, 9, 30))


class AfterMidnightSync(unittest.TestCase):
    def test_truncated_movie_survives_sync_after_midnight(self):
        with tempfile.TemporaryDirectory() as d:
            c.WORKDIR = d
            write(f"{d}/epg_b.xml",
                  prog("20261222230100", "20261222235900", "下集")
                  + prog("20261223003000", "20261223020000", "下一部"))
            pool, _ = c.process_source_file("epg_b.xml", DAYS, frozenset({"CCTV1"}))
        first, second = c.merge_pools([pool])["CCTV1"]
        self.assertEqual(c._bridge_stop(first["start"], first["stop"], second["start"]),
                         datetime(2026, 12, 23, 0, 30))


class SplitAtMidnight(unittest.TestCase):
    def test_bridged_programme_is_written_as_two(self):
        from unittest import mock
        t = lambda d, h, m: datetime(2026, 12, d, h, m)
        progs = [{"start": t(22, 22, 55), "stop": t(22, 23, 59), "title": "英超", "prio": 1},
                 {"start": t(23, 1, 6), "stop": t(23, 2, 36), "title": "决赛", "prio": 1}]
        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(
                c, SAFETY_PROGRAMME_THRESHOLD=0, MIN_PROG_PER_CHANNEL=0, log=lambda m: None):
            c.write_xml_atomic_stream({"X": progs}, t(23, 0, 8), f"{d}/o.xml", 1)
            with open(f"{d}/o.xml", encoding="utf-8") as fh:
                out = fh.read()
        self.assertIn('stop="20261223000000 +0800" channel="X">\n    <title lang="zh">英超<', out)
        self.assertIn('start="20261223000000 +0800" stop="20261223010600 +0800" channel="X">\n'
                      '    <title lang="zh">英超（续）<', out)


class AttemptCap(unittest.TestCase):
    def doctor(self, ok):
        from unittest import mock
        today = epgctl._now().strftime("%F")
        st = {"ok": ok, "remain_hours": 1.0, "reason": "x",
              "attempts": 4, "attempts_date": today}
        alerts, syncs = [], []
        with mock.patch.multiple(
                epgctl, load_state=lambda: st, observe=lambda: (st, False),
                save_state=lambda s: None, crond_alive=lambda: True, log=lambda m: None,
                alert=alerts.append, run_sync=lambda s: syncs.append(1)):
            epgctl.cmd_doctor(None)
            epgctl.cmd_doctor(None)
        return len(alerts), len(syncs)

    def test_low_remain_respects_cap_and_alerts_once(self):
        self.assertEqual(self.doctor(ok=True), (1, 0))

    def test_missing_output_bypasses_cap(self):
        self.assertEqual(self.doctor(ok=False)[1], 2)


class Titles(unittest.TestCase):
    def clean(self, t):
        return c.TITLE_CLEAN_REGEX.sub("", t).strip()

    def test_bare_numbers_kept(self):
        for t in ["Formula 1", "阿波罗 13", "巅峰对决2026", "12306服务台"]:
            self.assertEqual(self.clean(t), t)

    def test_episode_and_date_suffixes_removed(self):
        for t in ["剧名(12)", "剧名（第8期）", "剧名第25集", "剧名-20261223", "剧名20261223"]:
            self.assertEqual(self.clean(t), "剧名")


class Remain(unittest.TestCase):
    def test_one_long_channel_does_not_mask_others(self):
        now = epgctl._now()
        f = lambda h: (now + timedelta(hours=h)).strftime("%Y%m%d%H%M%S")
        with tempfile.TemporaryDirectory() as d:
            write(f"{d}/e.xml", "".join(prog(f(-1), f(h), "节目", ch)
                                        for ch, h in [("A", 3), ("B", 4), ("C", 40)]))
            self.assertAlmostEqual(epgctl.scan(f"{d}/e.xml")["remain_hours"], 4, delta=0.1)


class Paths(unittest.TestCase):
    def shell_paths(self, **env):
        with open(f"{ROOT}/update_epg_only.sh", encoding="utf-8") as f:
            s = f.read()
        block = s[s.index('EPG_TARGET="${'):s.index('WORKDIR="/tmp')]
        return subprocess.run(["sh", "-c", block + 'echo "$EPG_TARGET $OUTPUT_DIR"'],
                              env={"PATH": os.environ["PATH"], **env},
                              capture_output=True, text=True, check=True).stdout.split()

    def test_paths(self):
        self.assertEqual(self.shell_paths(), ["/mnt/sda1/epg_mini.xml", "/mnt/sda1"])
        self.assertEqual(self.shell_paths(TARGET_EPG_PATH="/mnt/usb/a/e.xml"),
                         ["/mnt/usb/a/e.xml", "/mnt/usb"])
        self.assertEqual(self.shell_paths(EPG_TARGET="/srv/x/e.xml", TARGET_EPG_PATH="/y"),
                         ["/srv/x/e.xml", "/srv/x"])


if __name__ == "__main__":
    unittest.main()
