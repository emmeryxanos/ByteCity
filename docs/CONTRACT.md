# Contract checklist

Sources: supplied Problem Statement (PS), Rule Language (RL), and Byte-City Rulebook v1.0 (RB). Extracted source text is alongside this file; originals are in `../problem_set` relative to the repository.

| Contract | Reference | Implementation / verification |
|---|---|---|
| Only GET /health and POST /decide; JSON health `{"status":"ok"}`; no authentication | PS 5 p6 | app.py; practice.py |
| 8 seconds per request including compilation and gap waiting; health readiness 90 seconds; ~30 request bursts | PS 5–6 pp6–7, 12 p15 | asyncio session actors; compiler timeout; benchmarks |
| All envelope and per-type required fields; exact enums; ignore unknown fields; memo optional/null; first_seen required but nullable | PS 7 pp7–10 | validation.py |
| 400 MALFORMED_JSON, MISSING_FIELD, INVALID_FIELD, UNKNOWN_TYPE, UNKNOWN_SESSION, UNKNOWN_ACCOUNT | PS 8.4 p12 | validation.py, app.py |
| 400 changes no state and does not occupy sequence; 409 mismatch/stale; 422 compilation failure occupies sequence | PS 8.4 p12; RL 1.8 p9 | engine.py |
| ACK for non-money; exact array order/types; money balance and explanation; all enabled rule facts even after short-circuit/stop, no event.* echo | PS 8 pp11–12 | engine.py, rules.py |
| Independent sessions; duplicate replays own first response; increasing seq/ts; received_at never used in pipeline | PS 6–7 pp7–8 | engine.py |
| Credits, frozen-source rejection, funds rejection, rules, hold capacity, freeze, money effect in that order | PS 10.1–10.2 p13 | engine.py |
| Holds reserve; FRAUD releases; LEGIT captures and credits INTERNAL recipient; capacity never restored; freeze permanent | PS 10.3–10.5 p14 | engine.py |
| FRAUD verdict on earlier transfer marks payee regardless of earlier decision; repeated verdict no further money effect | PS 10.4 p14 | engine.py |
| Rules sorted by priority then id code-point; disabled ignored; stop on match; default only when none match | RL 1.2 p4 | rules.py |
| Strict JSON types; missing/null false except is_missing; not reverses false; NFC then lower-case contains; arbitrary integers | RL 1.3–1.5 pp4–6 | rules.py |
| Every defined feature, correct key/type/window/filter/current inclusion; history includes declined/frozen/insufficient events, not invalid/duplicates/lost | RL 1.6 p6, table pp9–15 | facts.py |
| English has free paraphrases and nesting depth <=5; unsupported meanings are missing | RL 1.7 pp7–8 | compiler.py; validate AST before use |
| Failed start retains config/accounts/default with no rules; failed update retains old rules | RL 1.8 p9 | engine.py. Partial failure: rules that translated are kept, an untranslatable rule reuses the live rule with the same id; 422 only when nothing is usable |
| Night 0: seven deliveries; wave sends seq4 before seq3 concurrently | PS 14 p16 and JSON | scripts/practice.py |

## Limits not supplied

No maximum session count, events per night, accounts, rules, rule-text size, integer magnitude, or body size. Synthetic benchmarks are therefore stress evidence, not a proof over a published maximum. Only nesting <=5 and bursts around 30 are specified.

## Open interpretations requiring organizer clarification

1. Multiple matching rules — **resolved by organizer clarification (10 Dec)**: the strictest decision wins (DECLINE > HOLD > APPROVE), and reason_codes holds only the reasons of matched rules whose decision equals that winning decision (evaluation order, no repeats). Implemented in rules.run; regression test `test_reasons_only_from_winning_decision`.
2. Gap timeout: config specifies 1500 ms but no timer algorithm. The wait for a missing seq starts at the later of (first higher-seq arrival, the moment that slot became the one blocking the night), so a slow RULES_UPDATE compile cannot use up a missing event's chance to arrive; it is capped at 6 s after the oldest waiting arrival to stay inside the 8 s request limit. The missing contiguous prefix is skipped together. Isolated in Session._drain.
3. Duplicate equality — **confirmed by organizer clarification (10 Dec)**: a duplicate has the same session_id, seq and payload, except that received_at may differ. Identity is canonical JSON of the defined fields minus received_at (key order ignored).
4. Integer fields require JSON integer tokens; booleans and fractional/float tokens are rejected. No coercion.
5. No restart persistence requirement is supplied. In-memory state requires one process/replica, without restarts during nights.

## Submission and missing material

- PS p4 references **Night Watch Participant Guidelines**; file is not in the supplied folder or Downloads search. Submission form, organizer GitHub account, video format/length and additional clarifications remain unverified.
- RB 3.1 p5: public HTTPS base URL, GitHub URL, deployed commit hash, README setup/stack/AI disclosures. PS 13 p15 additionally requires explanation video.
- PS 4/12 pp6/15 says uptime through Dec 12 22:00; RB p5 says unchanged through Dec 14 22:00. User requires the longer period; retain it.
- User requires no commits/deployments after Dec 10 22:00 Asia/Dhaka. The earlier private-during-round preference was explicitly overridden on Dec 10: the user directed that emmeryxanos/ByteCity stay public and authorized the push. No visibility change is planned. The claimed announcement for the earlier exact visibility window is not supplied.
- RB p8 presentation timings apply to onsite Mission 02, not the preliminary video.
