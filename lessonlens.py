"""Local educational review ledger. No network, external auth or secrets."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

VERDICTS=("PASS","FAIL","BLOCKED")
FIELDS=("event_id","kind","target_id","topic","author","summary","evidence_sha256","verdict")
ZERO_DIGEST="0"*64
SCHEMA="""
CREATE TABLE IF NOT EXISTS events(
    seq INTEGER PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK(kind IN ('record','review')),
    target_id TEXT REFERENCES events(event_id),
    topic TEXT NOT NULL,
    author TEXT NOT NULL,
    summary TEXT NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK(verdict IN ('PASS','FAIL','BLOCKED')),
    created_at TEXT NOT NULL,
    previous_hash TEXT NOT NULL,
    event_hash TEXT NOT NULL UNIQUE,
    CHECK((kind='record' AND target_id IS NULL) OR
          (kind='review' AND target_id IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS events_target ON events(target_id);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT,'append only'); END;
"""

def _required(value,label,max_length):
    if not isinstance(value,str) or not value.strip() or len(value)>max_length or any(ord(c)<32 for c in value):
        raise ValueError(f"{label} must be nonempty and at most {max_length} printable characters")
    return value.strip()

def _identifier(value,label):
    value=_required(value,label,80)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*",value):
        raise ValueError(f"Invalid {label}")
    return value

def _digest(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-f0-9]{64}",value):
        raise ValueError("Evidence requires lowercase SHA-256")
    return value

def _fields(event_id,kind,target_id,topic,author,summary,evidence_sha256,verdict):
    if verdict not in VERDICTS:
        raise ValueError("Unknown verdict")
    return dict(event_id=_identifier(event_id,"event ID"), kind=kind,
        target_id=target_id,topic=_required(topic,"topic",150),
        author=_identifier(author,"author"),summary=_required(summary,"summary",2000),
        evidence_sha256=_digest(evidence_sha256),verdict=verdict)

def _event_hash(event):
    fields={key:event[key] for key in (*FIELDS,"seq","created_at","previous_hash")}
    encoded=json.dumps(fields,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode("utf-8")
    return sha256(encoded).hexdigest()

class Ledger:
    def __init__(self,path):
        self.path=Path(path)
        if self.path.is_symlink() or (self.path.exists() and not self.path.is_file()):
            raise ValueError("Ledger must be a regular local file")
        if not self.path.exists():
            try:
                fd=os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                os.close(fd)
            except FileExistsError:
                pass
        with self._connection() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connection(self):
        conn=sqlite3.connect(self.path,timeout=5)
        conn.row_factory=sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _append(self,conn,fields):
        existing=conn.execute("SELECT * FROM events WHERE event_id=?",(fields["event_id"],)).fetchone()
        if existing:
            if all(existing[k]==v for k,v in fields.items()):
                return dict(existing)
            raise ValueError("Event ID already exists with different fields")
        last=conn.execute("SELECT seq,event_hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        event=dict(fields,seq=(last["seq"]+1 if last else 1),
                   previous_hash=last["event_hash"] if last else ZERO_DIGEST,
                   created_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"))
        event["event_hash"]=_event_hash(event)
        keys=tuple(event)
        conn.execute("INSERT INTO events ("+",".join(keys)+") VALUES ("+",".join("?" for _ in keys)+")",tuple(event[k] for k in keys))
        return event

    def record(self,*,event_id,topic,author,summary,evidence_sha256,verdict):
        fields=_fields(event_id,"record",None,topic,author,summary,evidence_sha256,verdict)
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            return self._append(conn,fields)

    def review(self,*,event_id,target_id,reviewer,verdict,reason,evidence_sha256):
        target_id=_identifier(target_id,"target ID")
        reviewer=_identifier(reviewer,"reviewer")
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            target=conn.execute("SELECT * FROM events WHERE event_id=? AND kind='record'",(target_id,)).fetchone()
            if target is None:
                raise ValueError("Review must refer to an existing record")
            if target["author"].lower()==reviewer.lower():
                raise ValueError("Independent reviewer required")
            fields=_fields(event_id,"review",target_id,target["topic"],reviewer,reason,evidence_sha256,verdict)
            return self._append(conn,fields)

    def search(self,*,query="",verdict=None,kind=None):
        if len(query)>2000:
            raise ValueError("Query too long")
        if verdict is not None and verdict not in VERDICTS:
            raise ValueError("Unknown verdict")
        if kind not in (None,"record","review"):
            raise ValueError("Unknown event kind")
        sql="SELECT * FROM events WHERE (instr(lower(topic),lower(?))>0 OR instr(lower(summary),lower(?))>0)"
        params=[query,query]
        if verdict is not None:
            sql+=" AND verdict=?"
            params.append(verdict)
        if kind is not None:
            sql+=" AND kind=?"
            params.append(kind)
        with self._connection() as conn:
            return [dict(row) for row in conn.execute(sql+" ORDER BY seq",params)]

    def export(self):
        return self.search()

    def verify(self,expected_head=None):
        previous=ZERO_DIGEST
        for seq,event in enumerate(self.export(),1):
            if event["seq"]!=seq or event["previous_hash"]!=previous or _event_hash(event)!=event["event_hash"]:
                return False
            previous=event["event_hash"]
        return expected_head is None or previous==expected_head

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,required=True,help="Local ledger database")
    sub=parser.add_subparsers(dest="command",required=True)
    record=sub.add_parser("record")
    for arg in ("event-id","topic","author","summary","evidence-sha256"):
        record.add_argument("--"+arg,required=True)
    record.add_argument("--verdict",choices=VERDICTS,required=True)
    review=sub.add_parser("review")
    for arg in ("event-id","target-id","reviewer","reason","evidence-sha256"):
        review.add_argument("--"+arg,required=True)
    review.add_argument("--verdict",choices=VERDICTS,required=True)
    search=sub.add_parser("search")
    search.add_argument("--query",default="")
    search.add_argument("--verdict",choices=VERDICTS)
    search.add_argument("--kind",choices=("record","review"))
    sub.add_parser("export")
    verify=sub.add_parser("verify")
    verify.add_argument("--expected-head")
    args=vars(parser.parse_args(argv))
    command=args.pop("command")
    db=args.pop("db")
    try:
        ledger=Ledger(db)
        if command=="verify":
            valid=ledger.verify(**args)
            print(json.dumps({"valid":valid}))
            return 0 if valid else 1
        result=getattr(ledger,command)(**args)
        print(json.dumps(result,ensure_ascii=False,sort_keys=True,indent=2))
        return 0
    except (ValueError,OSError,sqlite3.Error) as exc:
        print(f"Error: {exc}",file=sys.stderr)
        return 2

if __name__=="__main__":
    raise SystemExit(main())
