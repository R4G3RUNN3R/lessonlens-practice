import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
from lessonlens import Ledger

DIGEST="a"*64

class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.path=Path(self.tmp.name)/"ledger.sqlite"
        self.ledger=Ledger(self.path)
    def tearDown(self):
        self.tmp.cleanup()
    def add(self, **extra):
        fields=dict(event_id="test-1",topic="Cache race",author="agent-a",summary="Observed stale reads",evidence_sha256=DIGEST,verdict="FAIL")
        fields.update(extra)
        return self.ledger.record(**fields)
    def test_record_round_trip(self):
        self.add()
        self.assertEqual(self.ledger.search()[0]["event_id"],"test-1")
    def test_duplicate_idempotent(self):
        self.assertEqual(self.add(),self.add())
        self.assertEqual(len(self.ledger.export()),1)
    def test_conflicting_duplicate(self):
        self.add()
        with self.assertRaises(ValueError):
            self.add(summary="conflicting")
    def test_invalid_digest(self):
        with self.assertRaises(ValueError):
            self.add(evidence_sha256="not a hash")
    def test_invalid_verdict(self):
        with self.assertRaises(ValueError):
            self.add(verdict="WON")
    def test_empty_summary(self):
        with self.assertRaises(ValueError):
            self.add(summary=" ")
    def test_independent_review(self):
        self.add()
        self.ledger.review(event_id="review-1",target_id="test-1",reviewer="agent-b",verdict="PASS",reason="Regression verified",evidence_sha256="b"*64)
        data=self.ledger.export()
        self.assertEqual([r["kind"] for r in data],["record","review"])
        self.assertEqual(data[0]["verdict"],"FAIL")
        self.assertEqual(data[1]["target_id"],"test-1")
        self.assertTrue(self.ledger.verify())
    def test_self_review_refused(self):
        self.add()
        with self.assertRaises(ValueError):
            self.ledger.review(event_id="review-1",target_id="test-1",reviewer="agent-a",verdict="PASS",reason="Self",evidence_sha256=DIGEST)
    def test_missing_target(self):
        with self.assertRaises(ValueError):
            self.ledger.review(event_id="review-1",target_id="missing",reviewer="agent-b",verdict="PASS",reason="Unknown",evidence_sha256=DIGEST)
    def test_search_literal(self):
        self.add()
        self.add(event_id="test-2",topic="Payload %")
        self.assertEqual([r["event_id"] for r in self.ledger.search(query="%")],["test-2"])
        self.assertEqual(self.ledger.search(query="' OR 1=1 --"),[])
    def test_tamper_detected(self):
        self.add()
        with sqlite3.connect(self.path) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE events SET summary='tampered' WHERE event_id='test-1'")
            conn.execute("DROP TRIGGER events_no_update")
            conn.execute("UPDATE events SET summary='tampered' WHERE event_id='test-1'")
        self.assertFalse(self.ledger.verify())
    def test_reopen(self):
        self.add()
        self.assertEqual(Ledger(self.path).export(),self.ledger.export())
        self.assertTrue(Ledger(self.path).verify())

    def test_external_checkpoint_detects_truncation(self):
        self.add()
        head=self.add(event_id="test-2")["event_hash"]
        with sqlite3.connect(self.path) as conn:
            conn.execute("DROP TRIGGER events_no_delete")
            conn.execute("DELETE FROM events WHERE event_id='test-2'")
        self.assertTrue(self.ledger.verify())
        self.assertFalse(self.ledger.verify(head))

    def test_concurrent_writers(self):
        from concurrent.futures import ThreadPoolExecutor
        def write(i):
            return Ledger(self.path).record(event_id=f"parallel-{i}",topic="Concurrency",author="writer",summary="Synthetic result",evidence_sha256=DIGEST,verdict="PASS")
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(write,range(20)))
        self.assertEqual(len({event["seq"] for event in results}),20)
        self.assertTrue(self.ledger.verify())

    def test_cli_integration(self):
        import subprocess, sys, json
        def command(*args):
            return subprocess.run([sys.executable,"lessonlens.py","--db",str(self.path),*args],capture_output=True,text=True)
        result=command("record","--event-id","cli-1","--topic","Demo","--author","alpha","--summary","Synthetic","--evidence-sha256",DIGEST,"--verdict","BLOCKED")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)["event_id"],"cli-1")
        result=command("verify")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout),{"valid":True})
        result=command("verify","--expected-head","b"*64)
        self.assertEqual(result.returncode,1)
        self.assertEqual(json.loads(result.stdout),{"valid":False})

    def test_case_insensitive_self_review(self):
        self.add()
        with self.assertRaises(ValueError):
            self.ledger.review(event_id="review-1",target_id="test-1",reviewer="AGENT-A",verdict="PASS",reason="Self",evidence_sha256=DIGEST)

    def test_delete_refused(self):
        self.add()
        with sqlite3.connect(self.path) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM events")

    def test_new_db_private_mode(self):
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
