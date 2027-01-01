import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "workflows"))
import avasam_import as ai
import avasam_import_run as ir


class Spy:
    def __init__(self): self.calls = []
    def upload(self, path, flag): self.calls.append((path, flag))


class ImportRun(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.csv = os.path.join(self.d.name, "mock.csv")
        with open(self.csv, "w", encoding="utf-8", newline="") as f:
            f.write("Order Id,Order Status\nMOCK-1,Dispatch\nMOCK-1,Dispatch\nMOCK-2,Dispatch\nMOCK-3,Cancelled\n")
        self.ledger = ai.ImportLedger(os.path.join(self.d.name, "led.json"))
        self.env = {ir.LIVE_ENV: "1"}

    def tearDown(self): self.d.cleanup()

    def run_(self, **kw):
        a = dict(path=self.csv, column="Order Id", booking_flag="Book from UK", allowed_statuses=["Dispatch"], ledger=self.ledger,
                 om_numbers=set(), importer=Spy(), read_after=lambda: {"In Progress": ["MOCK-1", "MOCK-2"]}, env=self.env)
        a.update(kw)
        return ir.execute(**a), a["importer"]

    def test_dry_run_uploads_nothing(self):
        r, imp = self.run_()
        self.assertEqual(r["result"], "VERIFIED_DRY_RUN"); self.assertEqual(r["count"], 2); self.assertEqual(imp.calls, [])

    def test_flag_never_inferred_or_unknown(self):
        for f in (None, "Book from XX"):
            with self.assertRaises(ir.ImportRunError): self.run_(booking_flag=f)

    def test_statuses_must_be_named(self):
        with self.assertRaises(ir.ImportRunError): self.run_(allowed_statuses=None)

    def test_non_csv_refused(self):
        with self.assertRaises(ir.ImportRunError): self.run_(path=self.csv.replace(".csv", ".xlsx"))

    def test_orders_already_in_om_refused(self):
        with self.assertRaises(ir.ImportRunError): self.run_(om_numbers={"MOCK-2"})

    def test_live_needs_flag_env_and_exact_approval(self):
        with self.assertRaises(ir.ImportRunError): self.run_(dry_run=False, allow_live=False, approval=ir.approval_for(self.csv))
        with self.assertRaises(ir.ImportRunError): self.run_(dry_run=False, allow_live=True, env={}, approval=ir.approval_for(self.csv))
        with self.assertRaises(ir.ImportRunError): self.run_(dry_run=False, allow_live=True, approval="approved")
        self.assertEqual(self.ledger._load()["orders"], [])

    def test_live_with_mock_uploader_claims_then_verifies_and_blocks_repeat(self):
        r, imp = self.run_(dry_run=False, allow_live=True, approval=ir.approval_for(self.csv))
        self.assertEqual(r["result"], "IMPORT_VERIFIED"); self.assertEqual(len(imp.calls), 1)
        with self.assertRaises(ir.ImportRunError):                       # same file again: blocked by the ledger
            self.run_(dry_run=False, allow_live=True, approval=ir.approval_for(self.csv))

    def test_failed_upload_stays_claimed_no_retry(self):
        class Boom:
            def upload(self, *a): raise RuntimeError("x")
        with self.assertRaises(RuntimeError):
            self.run_(dry_run=False, allow_live=True, approval=ir.approval_for(self.csv), importer=Boom())
        self.assertEqual(sorted(self.ledger._load()["orders"]), ["MOCK-1", "MOCK-2"])
        with self.assertRaises(ir.ImportRunError):
            self.run_()

    def test_edited_file_needs_new_approval(self):
        old = ir.approval_for(self.csv)
        with open(self.csv, "a", encoding="utf-8") as f: f.write("MOCK-4,Dispatch\n")
        with self.assertRaises(ir.ImportRunError):
            self.run_(dry_run=False, allow_live=True, approval=old)

    def test_verify_flags_missing_doubled_and_wrong_queue(self):
        self.assertEqual(ir.verify(["A", "B"], {"In Progress": ["A"]})["result"], "IMPORT_UNCONFIRMED")
        self.assertEqual(ir.verify(["A"], {"In Progress": ["A"], "Hold": ["A"]})["duplicated"], 1)
        self.assertEqual(ir.verify(["A"], {"New": ["A"]})["not_in_progress"], 1)

    def test_real_importer_is_a_stub(self):
        with self.assertRaises(ir.ImportRunError): ir.OMImporter().upload(self.csv, "Book from UK")


if __name__ == "__main__":
    unittest.main()
