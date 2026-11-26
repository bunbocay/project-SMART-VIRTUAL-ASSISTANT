# Test evidence — foundation build

Ran from donation-web in the available local Python environment:
```
python -m pytest -q tests tests_v3 --disable-warnings
232 passed in 3.16s
```
219 legacy V2 regression tests and 13 new V3 foundation tests. Legacy tests use legacy_main to avoid mounting V2 in default V3. The original V2 AI service removes unused Google SDK import and only reads GROQ_API_KEY, importing Groq lazily; existing offline parser tests still pass. No live Groq calls. The environment has no Groq SDK installed; package installation, vision model and live API must be verified by G2. No GitHub access or push performed.

V3 tests check schema creation/idempotency/foreign keys/integrity, refusal to overwrite V2, rollback, catalog alias/scope and strict validation, role isolation, no public admin registration, hashed credentials, logout, 501 stubs, admin snapshot, unapproved source gate, split-lot capacity, auto review PASS gate, proposal vs reserved, multi-run commitments, oversubscription rollback and token ledger negative/duplicate prevention. These are foundation tests, not end-to-end tests of final business modules. Tests use synthetic data and isolated tmp DB. They do not prove real delivery, all security properties, policy calibration or algorithm optimality.

Environment: Python 3.13.5, SQLite 3.46.1, FastAPI 0.128.2, Pydantic 2.13.5, httpx 0.28.1, pytest 9.0.2. Python 3.12 on macOS not directly tested in this run.
