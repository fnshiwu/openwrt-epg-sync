import os, subprocess, sys, tempfile, unittest
from datetime import date, datetime, timedelta
from xml.etree import ElementTree as ET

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
                  + prog("20261222230000", "20261223000000", "零点结束"))
            pool, _ = c.process_source_file("epg_b.xml", DAYS, frozenset({"CCTV1"}))
        self.assertEqual([p["title"] for p in pool["CCTV1"]], ["跨零点"])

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
        # [FIX-M4] 部分重叠裁剪保留：低优先级「撞」(9.5-10.5) 让开高优先级
        # 10.0 之前的时段后剩余 30 分钟 >=15 分钟，故裁剪为 (10.0,10.5) 保留。
        items = [(0, 24, "整天", 1), (9, 10, "B", 1), (9.5, 10.5, "撞", 2), (11, 12, "补", 2)]
        self.assertEqual(self.titles(items), ["整天", "B", "撞", "补"])
        day = datetime(2026, 12, 23)
        progs = [{"start": day + timedelta(hours=a), "title": t, "prio": pr,
                  "stop": None if b is None else day + timedelta(hours=b)}
                 for a, b, t, pr in items]
        hit = [p for p in c.merge_pools([{"X": progs}])["X"] if p["title"] == "撞"][0]
        self.assertEqual((hit["start"], c._effective_stop(hit)),
                         (day + timedelta(hours=10), day + timedelta(hours=10.5)))

    def test_strict_cross_midnight(self):
        # STRICT_PRIORITY 按 start.date() 分天选层：跨零点低优先级归前一天，
        # 与当天的高优先级互不压制，两者均保留。
        items = [(-0.5, 1, "低", 2), (0, 1, "高", 1)]
        self.assertEqual(self.titles(items, strict=True), ["低", "高"])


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


class KeywordChannels(unittest.TestCase):
    def test_education_alias_candidates(self):
        for name in ("中国教育4", "中国教育电视台4", "中国教育-4", "CETV-4", "CETV4 高清", "中国教育四"):
            self.assertTrue(c._is_keyword_candidate(name), name)
        for name in ("江苏教育", "江苏教育频道", "江苏教育卫视", "江苏教育 HD"):
            self.assertTrue(c._is_keyword_candidate(name), name)
        self.assertFalse(c._is_keyword_candidate("江苏体育休闲"))
        self.assertFalse(c._is_keyword_candidate("CETV4K"))

    def test_apply_keyword_channels_merges_and_prefers_exact(self):
        pool = {"中国教育4": [{"title": "A"}], "江苏教育频道": [{"title": "B"}]}
        needed = frozenset({"CETV4", "江苏教育"})
        got = c._apply_keyword_channels(dict(pool), needed, "test.xml")
        self.assertEqual(got, {"CETV4": [{"title": "A"}], "江苏教育": [{"title": "B"}]})

        # 同名目标已有真实节目时不覆盖
        pool2 = {"CETV4": [{"title": "exact"}], "中国教育4": [{"title": "alias"}]}
        got2 = c._apply_keyword_channels(dict(pool2), needed, "test.xml")
        self.assertEqual(got2, {"CETV4": [{"title": "exact"}]})

    def test_process_source_file_keeps_education_channels(self):
        with tempfile.TemporaryDirectory() as d:
            c.WORKDIR = d
            chans = ('<channel id="a1"><display-name>中国教育4</display-name></channel>'
                     '<channel id="a2"><display-name>江苏教育频道</display-name></channel>')
            body = (prog("20261223080000", "20261223090000", "教育节目1", "a1")
                    + prog("20261223090000", "20261223100000", "教育节目2", "a2"))
            write(f"{d}/epg_b.xml", chans + body)
            pool, broken = c.process_source_file("epg_b.xml", DAYS, frozenset({"CETV4", "江苏教育"}))
            self.assertIsNone(broken)
            self.assertEqual(sorted(pool), ["CETV4", "江苏教育"])
            self.assertEqual(pool["CETV4"][0]["title"], "教育节目1")
            self.assertEqual(pool["江苏教育"][0]["title"], "教育节目2")


class GapFill(unittest.TestCase):
    def test_gap_segments_covers_early_morning(self):
        ws = datetime(2026, 12, 23, 0, 0)
        spans = [(datetime(2026, 12, 23, 6, 0), datetime(2026, 12, 24, 6, 0))]
        segs = list(c._gap_segments(spans, ws))
        self.assertEqual(segs[0], (ws, datetime(2026, 12, 23, 6, 0)))
        self.assertEqual(segs[-1][1], datetime(2026, 12, 25, 0, 0))
        for a, b in segs:
            self.assertLess(a, b)

    def test_write_fills_gaps_for_channels_with_real_programmes(self):
        ws = datetime(2026, 12, 23, 0, 0)
        merged = {
            "CCTV1": [{"start": datetime(2026, 12, 23, 6, 0),
                       "stop": datetime(2026, 12, 24, 6, 0), "title": "真实节目", "prio": 1}],
            "CETV4": [],
        }
        old, old_min = c.SAFETY_PROGRAMME_THRESHOLD, c.MIN_PROG_PER_CHANNEL
        c.SAFETY_PROGRAMME_THRESHOLD, c.MIN_PROG_PER_CHANNEL = 1, 1
        try:
            with tempfile.TemporaryDirectory() as d:
                target = f"{d}/epg_mini.xml"
                self.assertTrue(c.write_xml_atomic_stream(merged, ws.replace(tzinfo=c.CST), target, 1))
                root = ET.parse(target).getroot()
                for ch in ("CCTV1", "CETV4"):
                    ps = sorted((datetime.strptime(e.get("start")[:14], "%Y%m%d%H%M%S"),
                                 datetime.strptime(e.get("stop")[:14], "%Y%m%d%H%M%S"))
                                for e in root.findall("programme") if e.get("channel") == ch)
                    self.assertEqual(ps[0][0], ws, f"{ch} 窗口起点未覆盖")
                    self.assertEqual(ps[-1][1], datetime(2026, 12, 25, 0, 0), f"{ch} 窗口终点未覆盖")
                    for (_, e1), (s2, _) in zip(ps, ps[1:]):
                        self.assertLessEqual(e1, s2, f"{ch} 存在重叠")
        finally:
            c.SAFETY_PROGRAMME_THRESHOLD, c.MIN_PROG_PER_CHANNEL = old, old_min


if __name__ == "__main__":
    unittest.main()
