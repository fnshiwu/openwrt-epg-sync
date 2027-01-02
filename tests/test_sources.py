import os, subprocess, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Sources(unittest.TestCase):
    def run_block(self, **env):
        with open(f"{ROOT}/update_epg_only.sh", encoding="utf-8") as f:
            s = f.read()
        block = s[s.index('EPG_SRC_A="'):s.index('CHILD_PIDS=""')]
        return subprocess.run(["sh", "-c", block + 'echo "$EPG_SRC_A|$EPG_SRC_B|$EPG_SRC_C|$EPG_SRC_D"'],
                              env={"PATH": os.environ["PATH"], **env},
                              capture_output=True, text=True, check=True).stdout.strip()

    def test_override_and_empty(self):
        self.assertEqual(self.run_block(EPG_SRC_B="x", EPG_SRC_D=""),
                         "http://epg.112114.xyz/pp.xml.gz|x|"
                         "http://epg.51zmt.top:8000/e.xml.gz https://gitee.com/taksssss/tv/raw/main/epg/51zmt.xml.gz|")

    def test_defaults(self):
        a, b, c, d = self.run_block().split("|")
        self.assertEqual(a, "http://epg.112114.xyz/pp.xml.gz")
        self.assertEqual(b, "https://raw.githubusercontent.com/fanmingming/live/main/e.xml")
        self.assertIn("http://epg.51zmt.top:8000/e.xml.gz", c)
        self.assertEqual(d, "https://raw.githubusercontent.com/CCSH/IPTV/refs/heads/main/e.xml.gz")


if __name__ == "__main__":
    unittest.main()
