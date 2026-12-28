# LessonLens — local evidence ledger practice

An original dependency-free, AI-assisted educational project made for the Boot.dev personal-project benchmark. A small command-line application records observations and independent reviews instead of overwriting historical errors. Synthetic examples only. This is not a Voidsmith production project, a secure shared database, or proof of independent human coding mastery.

## Motivation

LessonLens explores how an audit trail can preserve both an initial observation and a later independent review, without overwriting earlier evidence. It is an educational prototype using synthetic examples.

## Quick Start

Clone this repository and run Python 3.10+:

    git clone https://github.com/R4G3RUNN3R/lessonlens-practice.git
    cd lessonlens-practice

    python3 -m unittest -v
    python3 lessonlens.py --help

## Usage

Create a local ledger and record a synthetic observation:

    python3 lessonlens.py --db practice.sqlite record --event-id demo-1 --topic "Cache" --author agent-a --summary "Example regression failed" --evidence-sha256 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --verdict FAIL

Register a separate review:

    python3 lessonlens.py --db practice.sqlite review --event-id demo-review --target-id demo-1 --reviewer agent-b --verdict PASS --reason "Synthetic regression fixed" --evidence-sha256 bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb

    python3 lessonlens.py --db practice.sqlite search --query Cache
    python3 lessonlens.py --db practice.sqlite export
    python3 lessonlens.py --db practice.sqlite verify

Use a real evidence SHA-256 only if you have the evidence and approval to record it; examples above are explicitly synthetic.

## Design and limitations

- SQLite transactions serialize writers; duplicate identical event IDs are idempotent, conflicting records rejected.
- Parameterized SQL preserves literal input; validated verdicts, bounded text, structured output.
- Review records reference prior observations, refuse matching author/reviewer identifiers, and never rewrite original verdicts.
- Hash-chained canonical JSON records make unsophisticated data edits detectable. Database triggers reject accidental updates/deletes.
- Save the final event hash separately and use verify --expected-head HASH to detect tail truncation. A person with full write access can rewrite the database, chain and triggers; cryptographic signatures, verified identity, external checkpoints, least-privilege authorization and backups would be necessary for real governance.
- Local single-user educational tool, no networking or credentials; never use it for customer data, secrets, production operations or claims of actual independence.

## Contributing

For a proposed change, use synthetic fixtures, add a regression test, run `python3 -m unittest -v`, and explain the behavior and evidence in the change description. Do not include credentials, personal data, customer information or production records. Keep the AI-assisted educational provenance and non-production scope explicit.
