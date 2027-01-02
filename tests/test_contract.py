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
        for var, name in (("SRC_A", c.FILE_A), ("SRC_B", c.BASE_SOURCE), ("SRC_C", c.FILE_C)):
            self.assertIn(f'{var}="{name}"', sh)

    def test_placeholder_is_shared(self):
        self.assertEqual(c.PLACEHOLDER_TITLE.encode("utf-8"), epgctl.PLACEHOLDER)

    def test_scanner_parses_what_the_writer_writes(self):
        start = datetime(2026, 12, 23, 10, 0)
        with tempfile.TemporaryDirectory() as d:
            path = f"{d}/out.xml"
            with open(path, "w", encoding="utf-8") as f:
                c._write_programme(f, "CCTV1", start, start + timedelta(hours=1), "新闻")
                c._write_programme(f, "CCTV1", start + timedelta(hours=1),
                                   start + timedelta(hours=2), c.PLACEHOLDER_TITLE)
            with open(path, "rb") as f:
                data = f.read()
        hits = list(epgctl._PROG_RE.finditer(data))
        self.assertEqual(len(hits), 2)
        self.assertEqual(sum(m.group(m.re.groups) == epgctl.PLACEHOLDER for m in hits), 1)


if __name__ == "__main__":
    unittest.main()
