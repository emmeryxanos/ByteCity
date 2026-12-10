# Claude review packet — first passing local milestone

Update after initial handoff: see `docs/VALIDATION.md` for 46 passing tests, the latest 7/7 HTTP practice run (max 2.415 s), 11/11 real HTTP boundary checks, and additional compiler/CPU measurements. `facts.py` now uses feature-specific streams and prefix sums. Compilation starts on arrival but installation remains seq-ordered; new regression tests cover ordering and cancelled callers. The original handoff evidence below remains a record of the first milestone.

Please review only; Codex remains the sole code editor. Verify findings against the supplied official documents, give a minimal reproducer and reference the exact section. Do not infer additional fraud checks.

## Evidence at handoff

- Official Night 0 over actual Uvicorn HTTP: **7 passed, 0 failed**; maximum observed request 5.187 seconds (cold start rule compilation), update compilation 4.2171 seconds; limit 8 seconds. Evidence: `evidence/practice-local.json` (local, not tracked).
- **39 tests passed**, including 5,000 seeded independent full-history comparisons over 500 events (seed 73219), 30 concurrent requests, duplicate/mismatch/stale behavior, holds/freezes/credits, strict types, Unicode and large integers.
- Not deployed; hosting account/plan and public verification remain pending.

## Read these official sections

1. PS 5–8, pp6–12: HTTP, timing, all request/response fields and exact errors.
2. PS 10, pp13–14: ledger pipeline, holds, analyst verdicts and freeze.
3. RL 1.2–1.6, pp4–6: ordering, comparisons, missing facts and history semantics.
4. RL 1.7–1.8, pp7–9: paraphrasing conventions, official compiled practice example and failed-compilation state.
5. RL 2, pp9–15: complete keyword table, especially include-current and grouping-key exceptions.
6. PS 12/14, pp15–16: request deadline and practice delivery format.

Full extracted documents: `docs/Night_Watch_Problem_Statement.txt`, `docs/Night_Watch_Rule_Language.txt`. Original PDFs: `D:\Downloads\BYTECITY_AIHackathon_RUET_CSEFEST_2K27\problem_set`.

## Code paths (repository-relative)

- `nightwatch/engine.py`: session sequencing, duplicate cache, gaps, ledger and verdicts.
- `nightwatch/facts.py`: core history indexes, all feature definitions and built-ins.
- `nightwatch/rules.py`: typed comparisons, recursive condition evaluation, ordering/stop and provisional aggregation.
- `nightwatch/compiler.py`: Gemini prompt, timeout, cache and AST checks.
- `nightwatch/validation.py`: strict field validation, JSON parsing and account checks.
- `nightwatch/app.py`: exact HTTP boundary, only two routes.
- `tests/test_core.py`: independent oracle, unit/ASGI tests.
- `scripts/practice.py`: actual HTTP official-wave replay.

Repository root: `D:\Downloads\BYTECITY_AIHackathon_RUET_CSEFEST_2K27\night-watch`.

## Assumptions and open edges

- **Missing specification:** how multiple matching decisions/reasons combine. Current provisional rule: DECLINE > HOLD > APPROVE, unique reasons from all matches in evaluation order. No supplied sentence establishes this. Organizer clarification requested.
- **Missing specification:** exact gap timer and how multiple missing slots are abandoned. Current timer starts on first higher arrival and skips the missing prefix together after 1500 ms. Organizer clarification requested.
- Canonical full JSON determines duplicate equality; key order ignored, unknown fields included. Integer tokens required, no boolean/float/string coercion. These interpretations need scrutiny.
- Session state is in memory, one worker/replica; no restart persistence promised by contract. Completed session caches retained for duplicate replay.
- Gemini compilation is probabilistic and may fail quota/latency/translation checks. Only initial official translations have been verified so far; additional paraphrase tests are in progress.
- No maximum history/ruleset/body size is published. Feature evaluation worst case O(F*H + R log R + C); memory grows with retained session histories/responses.
- Missing Participant Guidelines, submission form, video length and organizer clarifications. Longer uptime through Dec 14 is retained per user despite PS's shorter evaluation window.

Prioritize correctness failures with reproductions, concurrency/gap cancellation, every feature's exact domain and strict type semantics. Separate confirmed spec violations from undocumented assumptions and speculative improvements.
