# DU_STSR — Night Watch

Mission 01 HTTP API for Byte City, RUET CSE Fest 2K27. Built during the 10 December 2026 round.

## Run

Python 3.12. Install dependencies in a virtual environment:

```sh
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1
# Linux: . .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn nightwatch.app:app --host 0.0.0.0 --port 8000 --workers 1
```

Set provider keys securely in the runtime environment (`ANTHROPIC_API_KEY`; optional backups `GEMINI_API_KEY`/`GEMINI_API_KEYS`, `OPENAI_API_KEY`). The default translator is `claude-sonnet-5-5` (`ANTHROPIC_MODEL`) with thinking off (`ANTHROPIC_THINKING=between_tools`) and `ANTHROPIC_EFFORT=low`. Each enabled rule is translated in its own parallel call, cached by its exact text; the ~10K-token language spec is prompt-cached. If an attempt fails or has not answered within 3.5 s, a backup attempt starts (next provider, finally a second Anthropic call); the first valid translation wins, within a 7 s budget. Only rule texts and the official language definitions are sent to the provider; banking events are evaluated locally. `python -m scripts.hard_translations` benchmarks 31 multi-rule cases (62/62 on the default configuration, 10 Dec 2026).

Endpoints: `GET /health` returns `{"status":"ok"}`; `POST /decide` accepts an event. No frontend or extra application endpoints.

## Verify

```sh
python -m unittest discover -v
python -m scripts.practice http://127.0.0.1:8000 --output evidence/practice-local.json
python -m scripts.benchmark_compiler
python -m scripts.smoke http://127.0.0.1:8000 --output evidence/smoke-local.json
python -m scripts.stress
python -m scripts.check_translations
```

The practice replay uses all seven official deliveries, including concurrent seq4-before-seq3 delivery. It compares status and all scored fields/types/order, requires an explanation, and ignores explanation wording because PS 8.2 says it is not scored.

## Design and limits

Python integers retain precision above 32/53 bits. FastAPI receives raw bodies; explicit parsing and validation avoid default 422 errors and coercion. The installed framework's default behavior and customized responses were exercised before selection. See `docs/CONTRACT.md` for exact contract references and unresolved interpretations.

One asynchronous actor processes each session in seq order. It retains original payloads and responses, shares pending duplicate futures, and waits for missing sequences with a monotonic timer. Ledger changes and history insertion happen in that single actor. Separate sessions may wait/compile concurrently. Each account's available balance equals opening balance + credits - approved debits - open/captured reservations + released reservations. INTERNAL transfer credits occur only on approval/capture.

History indexes retain feature-qualified streams keyed by account, customer, card, device or payee. Counts and sums use binary search and prefix totals; latest/since use the last qualifying entry. Maxima and distinct counts scan only their qualified windows. For H retained events and F distinct facts, worst-case evaluation remains O(F*H + R log R + C), with R enabled rules and C condition nodes, but count/sum/latest queries cost O(log H). History insertion is O(F), and indexed history memory is O(F*H); F is the fixed 49-feature table. Cached responses/payloads and rule trees add their own retained sizes. No official H/R/body/integer maxima are supplied. Benchmarks cannot certify an unpublished upper bound.

English rules are compiled once per unique ruleset, structurally validated, and evaluated deterministically. Pure compilation can start on arrival while a gap is pending, but rules are installed only at that sequence's turn. Translation correctness and API latency/quota remain material risks; successful practice translation does not prove unseen wording. If some rules of a ruleset cannot be translated, the rules that did translate are installed and each failed rule falls back to the live rule with the same id (the desk often re-says a rule in new words); only when nothing usable remains is the specified 422 returned, preserving prior rules/default semantics. There is no heuristic fraud scoring or hard-coded practice response.

No disk/database persistence is required by the supplied contract. Run **exactly one worker and one replica**. A restart loses sessions; do not restart during evaluation. Do not deploy with autoscaling across processes, development reload, or a host that shuts down an active session. Hosting is not yet selected or verified.

## Submission

Target GitHub repository: https://github.com/emmeryxanos/ByteCity. Public API URL and deployed SHA are pending. The local implementation is not a submitted release. The user requires no source/deployment changes after 10 December 22:00 Asia/Dhaka and uptime through 14 December 22:00. Do not enable automatic deployments or mutable image tags after freeze. Repository visibility changes require the team leader's explicit authorization.

## Credits and AI disclosure

- Python standard library; FastAPI, Starlette, Uvicorn, Pydantic and HTTPX (versions pinned in requirements.txt).
- Anthropic Claude Sonnet 5.5 for primary runtime English-to-rule translation; Google Gemini 3.5 Flash-Lite as fallback. Model names are configurable.
- OpenAI Codex for implementation, document reading, test development and review. The OpenAI Responses API is an optional runtime fallback for rule translation.
- pypdf for specification text extraction; pypdfium2 and Pillow for development-only PDF visual inspection.
- Official Byte City problem statement, Rule Language, rulebook and Night 0 fixture supplied by the organizers.
- Claude review has been requested via the team leader; add the review details here after it is actually used.

Official framework references: https://fastapi.tiangolo.com/tutorial/handling-errors/ and https://starlette.dev/requests/. Installed FastAPI 0.162.2 / Starlette 1.10.0 source and executable probes were checked for version-specific behavior. Gemini API availability was verified against the configured account; older models listed by the API rejected generation requests.
