import os, sys, tempfile, unittest
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import clean_epg_only as c
import epgctl


class Contract(unittest.TestCase):
    def test_shell_and_python_agree_on_source_names(self):
        with open(f"{ROOT}/update_epg_only.sh", encoding="utf-8") as f:
            sh = f.read()
        for var, name in (("SRC_A", c.FILE_A), ("SRC_B", c.BASE_SOURCE),
                          ("SRC_C", c.FILE_C), ("SRC_D", c.FILE_D)):
            self.assertIn(f'{var}="{name}"', sh)
        self.assertIn(f'"D $SRC_D 51200"', sh)
        self.assertEqual(set(c.SOURCE_PRIORITY), {c.BASE_SOURCE, c.FILE_D, c.FILE_C, c.FILE_A})
        self.assertEqual(c.SOURCE_PRIORITY, {c.BASE_SOURCE: 1, c.FILE_D: 2, c.FILE_C: 3, c.FILE_A: 4})

    def test_placeholder_matches_epgctl(self):
        title = epgctl.PLACEHOLDER.decode("utf-8")
        with open(f"{ROOT}/clean_epg_only.py", encoding="utf-8") as f:
            src = f.read()
        self.assertIn(f'"{title}"', src)

    def test_scanner_parses_what_the_writer_writes(self):
        start = datetime(2026, 12, 23, 10, 0)
        with tempfile.TemporaryDirectory() as d:
            path = f"{d}/out.xml"
            with open(path, "w", encoding="utf-8") as f:
                c._write_programme(f, "CCTV1", start, start + timedelta(hours=1), "新闻")
                c._write_programme(f, "CCTV1", start + timedelta(hours=1),
                                   start + timedelta(hours=2), epgctl.PLACEHOLDER.decode("utf-8"))
            with open(path, "rb") as f:
                data = f.read()
        hits = list(epgctl._PROG_RE.finditer(data))
        self.assertEqual(len(hits), 2)
        self.assertEqual(sum(m.group(m.re.groups) == epgctl.PLACEHOLDER for m in hits), 1)


if __name__ == "__main__":
    unittest.main()
