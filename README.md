# F6U — Intelligent Donation Allocation Assistant

## Phase 1 — V3 integrated test candidate

This branch implements the six Phase 1 modules. Start with [setup and acceptance checklist](donation-web/docs/START_HERE_V3.md), [shared contract](donation-web/docs/CONTRACT_V3.md), [Git workflow](donation-web/docs/GIT_V3.md), and [test evidence](donation-web/docs/TEST_EVIDENCE.md).

- Use `donation-web/main.py` for V3 and an **isolated test database**. V2 is retained in `legacy_main.py` for regression only.
- Follow the setup guide to create an explicitly opted-in test profile, administrator, and a local server. No default administrator password is supplied. The schedule worker is a separate process.
- A/B/C use the same hard compatibility model. C has a bounded recovery for an infeasible secondary solver stage; the objective, constraints and independent verifier are unchanged.
- Do not claim final acceptance until the team has checked the merged commit on macOS, the live Groq text/vision paths, and the browser workflows. The active demo policy is a test configuration until approved by the team.
- Phase 2 extensions (physical intake confirmation, richer notification/diagnostics/export, dynamic aliases) are not part of this correction. Online review does not prove physical stock or delivery.
- Never commit `.env`, credentials, real SQLite databases, or private uploads.

## Phase 2 — integrated demo candidate (2026-12-04)
Use [Phase 2 setup and demo](donation-web/docs/phase2/INTEGRATED_DEMO_RUN.md) and [delegated demo policy decisions](donation-web/docs/phase2/DEMO_POLICY_DECISIONS_2026-12-04.md). Phase 2 uses `phase2_main:app`, an explicit isolated V4 database and server configuration. Phase 1 instructions above remain valid for V3. This candidate is not a claim of live Groq, full browser, or production acceptance.
