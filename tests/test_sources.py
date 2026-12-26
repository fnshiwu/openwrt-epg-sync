import os, subprocess, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Sources(unittest.TestCase):
    def run_block(self, **env):
        with open(f"{ROOT}/update_epg_only.sh", encoding="utf-8") as f:
            s = f.read()
        block = s[s.index('EPG_SRC_A="'):s.index('CHILD_PIDS=""')]
        return subprocess.run(["sh", "-c", block + 'echo "$EPG_SRC_B|$EPG_SRC_C"'],
                              env={"PATH": os.environ["PATH"], **env},
                              capture_output=True, text=True, check=True).stdout.strip()

    def test_override_and_empty(self):
        self.assertEqual(self.run_block(EPG_SRC_B="x", EPG_SRC_C=""), "x|")

    def test_defaults(self):
        urls = self.run_block().replace("|", " ").split()
        self.assertTrue(all(u.startswith("https://raw.githubusercontent.com/") for u in urls))


if __name__ == "__main__":
    unittest.main()
