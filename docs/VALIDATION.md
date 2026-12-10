# Validation evidence — 10 December 2026, local development

Host: Windows 11, Python 3.12.10, Intel Family 6 Model 186. Local Uvicorn, one worker. These are measured development results, not public deployment results.

| Check | Observed result |
|---|---|
| Unit and ASGI suite | 46 passed, 0 failed; latest run 1.104 s |
| Seeded full-history oracle | 500 events × 10 comparisons = 5,000 comparisons; seed 73219; included in unit suite |
| Official Night 0 over real HTTP, latest restart | 7 passed, 0 failed; max 2.415 s; rules update 1.7746 s |
| Additional English translation cases | 10 passed, 0 failed; observed 2.3344–6.8185 s; concurrency 2; before shared HTTP client improvement |
| Synthetic ruleset sizes | 5 rules 2.2498 s; 10 rules 3.4299 s; 30 rules 5.5596 s; all translated |
| Optimized feature CPU stress | 10,000 dense history events, all 49 features, 100 evaluations: median 1.126 ms, p95 1.858 ms, maximum 2.241 ms |
| History storage under tracemalloc | 11.207 MiB peak for synthetic 10,000-event history; excludes full service response caches |
| HTTP bursts | 5 waves × 30 requests; no overspending or correctness failure; these empty-rules sessions do not measure compiler concurrency |
| Clean dependency resolution | Pinned requirements resolved successfully from PyPI with --dry-run --ignore-installed |
| Real HTTP boundary smoke | 11 passed, 0 failed: health, malformed/non-object JSON, unknown session, strict string/bool rejection, valid retry, duplicate, mismatch and end |

Raw run reports are in local `evidence/` and are not committed. Scripts reproduce the checks. API latency varies and has no hard guarantee. No input maximum is published, so the synthetic sizes are not claimed to be official worst-case bounds.

The original naive feature scan measured median 144.8 ms, p95 276.216 ms, max 577.856 ms on the same dense-history fixture. Feature-specific streams and prefix sums reduced that cost. The seeded oracle and feature-family tests pass after the change.

Default FastAPI probe: malformed JSON returned 422; string `"3"` and boolean `true` were coerced to integer amounts. The application bypasses that model boundary and returns the required 400 code bodies. JSONResponse preserves large Python integers and Unicode; NaN/Infinity input is explicitly rejected.

Still required: public HTTPS/TLS verification, public official practice run, exact deployment commit evidence, hosting uptime/plan checks, Claude findings, and organizer clarification of the gaps listed in CONTRACT.md.
