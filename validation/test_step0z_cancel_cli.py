import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "workflows"))
import phase1_live as pl


class Drv:
    def close(self): pass


class Rd:
    def read_all_rows(self): return {}


class CancelCli(unittest.TestCase):
    def _run(self, argv, env):
        out = []
        built = []
        rc = pl.main(argv, env=env, build=lambda *a, **k: (built.append(1) or (Rd(), Drv())), out=out.append)
        return rc, out, built

    def test_live_flags_refused_without_contact(self):
        rc, out, built = self._run(["x", "cancel", "--live", "--approval", "approved:MOCK-1"], {"OM_BASE_URL": "http://example.test"})
        self.assertEqual(rc, 2); self.assertFalse(built)

    def test_plan_is_read_only(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write("MOCK-1\n")
        try:
            rc, out, built = self._run(["x", "cancel", "--numbers-file", f.name], {"OM_BASE_URL": "http://example.test"})
        finally:
            os.unlink(f.name)
        self.assertEqual(rc, 0); self.assertIn("nothing cancelled", out[0])


if __name__ == "__main__":
    unittest.main()
