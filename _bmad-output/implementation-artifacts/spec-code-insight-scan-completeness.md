---
title: 'Code Insight: inline-SQL detection hardening'
type: 'bugfix'
created: '2026-08-12'
status: 'in-progress'
context: []
baseline_commit: 'd43e7b92f24e19b9dc2cc18e6c48f92f261007c5'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `pre_parser.parse_sql()` regex-scans the whole raw `.cs` file text blindly for `cs_file` sources — it can't tell a JOIN/WHERE match came from a live comment vs. a recognized SQL call site (SqlCommand/CommandText, Dapper, `.FromSqlRaw`) vs. an interpolated/concatenated string. Result: false positives from commented-out SQL, and missed matches wherever interpolation or concatenation breaks the table/column regexes.

**Approach:** Before `parse_sql`'s existing JOIN/WHERE/ORDER BY/GROUP BY/alias logic runs on a `cs_file` source, insert a preprocessing step that strips comments, isolates SQL string literals (preferring ones passed to a recognized call site), and unwraps interpolation/concatenation — so the *text fed into* the untouched downstream logic is clean SQL, not raw C#. `stored_proc`/`edmx_file` handling is unchanged.

## Boundaries & Constraints

**Always:**
- No raw text or extracted fragments leave `pre_parser.py` — no new LLM/network calls.
- Every currently-passing `test_pre_parser.py` test keeps passing unmodified.
- The existing alias-resolution, ambiguity, self-join, and partial-ON-clause logic is untouched — only the text fed into it changes, for `cs_file` sources only.
- A string literal is never truncated by comment-stripping (e.g. `"http://x/y"` must survive intact).
- **The call-site-vs-fallback decision is made per literal, independently — never file-wide.** For each literal in the file: if IT is at a recognized call site, include it (joined/unwrapped). If it is NOT at a call site, independently check whether its own text contains a SQL keyword and include it if so. A file may contain both kinds of segments simultaneously; one call-site literal elsewhere in the file must never suppress detection of an unrelated bare SQL literal, and vice versa. (This is what "preserves today's recall" in the previous bullet actually requires — a whole-file gate does not satisfy it.)
- The SQL-keyword fallback list includes `ORDER BY` and `GROUP BY` in addition to `SELECT`/`INSERT`/`UPDATE`/`DELETE`/`JOIN`/`WHERE` — a bare literal containing only a sort/group fragment must not be silently dropped.
- `{{` and `}}` (C#'s escaped literal-brace syntax inside interpolated strings) are collapsed to `{`/`}` before interpolation-hole unwrapping, so a real `{expr}` hole adjacent to an escaped brace is not corrupted.
- `JoinSignal`/`FilterSignal`/`SortSignal` `line_no` values for `cs_file` sources reference the position in the **original** `raw.text`, not the synthetic scan blob — a Tech Lead reviewing a flagged join must land on the real line in their real file.

**Ask First:** none identified.

**Never:**
- No real C# lexer — a scanner that tracks string/comment boundaries, not full-language parsing. Known limitation, not a defect.
- No data-flow analysis (a SQL string assigned to a variable elsewhere and passed by reference stays undetected — unchanged from today).
- No `.sql`/`.vb`/`.cshtml` file-type expansion — deferred, see `deferred-work.md`.
- No changes to `scorer.py`, `dotnet.py`, or any frontend code.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Commented-out SQL (`//` or `/* */`) | SQL-shaped text inside a comment | No signal emitted from it | N/A |
| Real string literal contains `//` or `/*` | `var url = "http://x/y";` alongside real SQL elsewhere | Literal preserved intact; unrelated real SQL elsewhere still parses | N/A |
| Recognized call site (`SqlCommand`/`CommandText`/Dapper `Query<T>`/`.FromSqlRaw`/`.FromSqlInterpolated`) with literal SQL argument containing a JOIN | e.g. `conn.Query<T>("SELECT * FROM A JOIN B ON a.Id=b.AId")` | `JoinSignal(A,B)` emitted from the literal only, not from other arguments | N/A |
| Interpolated placeholder | `$"SELECT * FROM {tbl} WHERE Id=@id"` | `{tbl}` unwrapped to `tbl`; signal uses it as the table token instead of failing to match | N/A |
| Concatenated literals | `"SELECT * FROM A " + "JOIN B ON a.Id=b.AId"` | Fragments joined before matching; JOIN spanning the boundary is detected | N/A |
| Bare literal, no recognized call site | `string sql = "SELECT ... JOIN ...";` never passed to a known API | Still detected via SQL-keyword fallback (no regression) | N/A |
| Mixed file: recognized call site + unrelated bare literal in the same `.cs` file | `conn.Query<A>("SELECT...JOIN...")` and, elsewhere in the same file, `string sql2 = "SELECT...JOIN...";` with no call site | **Both** JOINs are detected — the call-site literal via call-site extraction, the bare literal via its own keyword fallback; neither suppresses the other | N/A |
| Bare literal containing only `ORDER BY`/`GROUP BY`, no other keyword | `string s = "ORDER BY Patient.LastName";` never passed to a known API | Still detected via fallback (keyword list includes `ORDER BY`/`GROUP BY`) | N/A |

</frozen-after-approval>

## Code Map

- `agenticdbmigrator/backend/app/services/code_insight/pre_parser.py` -- add comment-stripping + string-literal extraction + call-site/interpolation/concatenation handling; `parse_sql` uses the result as its scan text for `cs_file` sources only
- `agenticdbmigrator/backend/tests/services/code_insight/test_pre_parser.py` -- one new test per I/O matrix row

## Tasks & Acceptance

**Execution:**
- [x] `pre_parser.py` -- add a comment-and-string-boundary scanner covering `"..."`/`@"..."`/`$"..."`/`$@"..."` C# literal forms, used to (a) strip `//` and `/* */` outside of live strings, and (b) yield each literal's text, its position in both the stripped text AND the original `raw.text` (needed for accurate `line_no`)
- [x] `pre_parser.py` -- before generic `{expr}` interpolation-hole unwrapping, collapse `{{` → `{` and `}}` → `}` (C#'s escaped-brace syntax) so a real hole adjacent to an escaped brace isn't corrupted
- [x] `pre_parser.py` -- classify each literal **independently** by checking the text preceding it for a recognized call-site marker (`SqlCommand(`, `CommandText =`, `.Query`/`.QueryAsync`/`.QueryFirst(OrDefault)?`/`.QuerySingle(OrDefault)?`/`.Execute(Async)?`, `.FromSqlRaw(`, `.FromSqlInterpolated(`); for a call-site literal, unwrap `{expr}` holes and join with any `+`-concatenated literal immediately following it; for a non-call-site literal, include it on its own if its text matches the SQL-keyword fallback list (now including `ORDER BY`/`GROUP BY`)
- [x] `pre_parser.py` -- in `parse_sql`, for `raw.source_type == "cs_file"`: build the scan blob by concatenating, per literal, whichever of the two rules above applies to it (no whole-file gate — a file may mix call-site and fallback segments); feed the blob into the existing JOIN/WHERE/ORDER BY/GROUP BY/alias logic unchanged, but resolve `line_no` for matches against each segment's original `raw.text` offset, not the synthetic blob. Leave `stored_proc`/`edmx_file` scanning `raw.text` directly, unchanged.
- [x] `test_pre_parser.py` -- add one test per I/O matrix row (including the new mixed-file and `ORDER BY`-only rows), plus a `/* */`-specific comment test and a multi-line call-site-argument test, following existing `RawSource(source_type="cs_file", ...)` fixture conventions

**Acceptance Criteria:**
- Given SQL text inside a `//` or `/* */` comment in a `.cs` source, when `parse_sql` runs, then no signal is emitted from it, and unrelated real SQL elsewhere in the same file still parses.
- Given a string literal containing `//`/`/*` that isn't a comment, when `parse_sql` runs, then it is preserved intact.
- Given a recognized call site with a literal SQL argument containing a JOIN, when `parse_sql` runs, then a `JoinSignal` is emitted from that literal.
- Given an interpolated or concatenated SQL string at a recognized call site, when `parse_sql` runs, then the JOIN/filter across the placeholder or concatenation boundary is still detected.
- Given a bare SQL literal not tied to any recognized call site, when `parse_sql` runs, then it is still detected via the existing keyword fallback (no regression).
- Given a `.cs` file containing both a recognized call-site literal and, elsewhere, an unrelated bare SQL literal with no call site, when `parse_sql` runs, then both JOINs are detected — neither literal's classification suppresses the other.
- Given a `JoinSignal` emitted from a `cs_file` source, when its `line_no` is compared to the literal's actual line in `raw.text`, then they match.

## Spec Change Log

- **2026-08-12 — Loopback 1 (bad_spec).** Triggered by: three independent review passes (blind adversarial, edge-case hunter, acceptance auditor) all identifying the same defect from different angles — the fallback selection was computed once for the whole file, so a single recognized call site anywhere in a `.cs` file silently disabled fallback detection for every other, unrelated bare literal in that same file (concrete repro: a file with `conn.Query<A>("...JOIN...")` plus a separate `string sql2 = "...JOIN...";` only detected the first). This violated the spec's own "preserves today's recall" requirement — a real regression versus the pre-change whole-file scan, not a hypothetical. Amended: Boundaries & Constraints now states the call-site/fallback decision is made **per literal, independently**, never file-wide; also folded in three smaller, related findings surfaced by the same reviews (fallback keyword list missing `ORDER BY`/`GROUP BY`; `{{`/`}}` escaped-brace mishandling in interpolation unwrapping — flagged independently by two reviewers; `line_no` resolving against the synthetic scan blob instead of the original file). Known-bad state avoided: silent, file-scope-dependent loss of real SQL signals, especially likely in exactly the legacy `.cs` files this feature targets (files mixing modern Dapper calls with older inline SQL). **KEEP:** the character-boundary scanner's string-literal handling (verbatim/interpolated/regular forms, comment-vs-string disambiguation, quote-escaping) was verified correct by all three reviewers and is unchanged in the corrected design — only the call-site/fallback *selection* logic and its file-vs-literal scope changes. The recognized call-site marker list, the 200-char lookback window, and all 6 originally-shipped tests are also kept as-is (new tests are additive, not replacements).

## Design Notes

Pipeline for `cs_file` sources, inside `parse_sql`, before the existing regex/alias logic: strip comments → extract string literals (each carrying its original-file offset) → for **each literal independently**, either (a) it's at a recognized call site → unwrap interpolation, join adjacent concatenation, include it, or (b) it's not → include it only if its own text contains a fallback SQL keyword → concatenate all included segments (in original order) into the scan blob → hand the assembled blob to the unchanged downstream logic, mapping match positions back to original-file offsets for `line_no`. `stored_proc`/`edmx_file` sources skip this pipeline entirely.

The previous iteration of this spec described the fallback as an "else" branch gated on whether *any* call-site literal existed anywhere in the file — code review (three independent passes) confirmed this makes one Dapper call anywhere in a file silently suppress detection of unrelated bare SQL literals elsewhere in the same file, which directly contradicts this spec's own "preserves today's recall" requirement. The corrected design above makes the decision per literal; there is no whole-file gate.

## Verification

**Commands:**
- `cd agenticdbmigrator/backend && python -m pytest tests/services/code_insight/test_pre_parser.py -q` -- expected: all existing + new tests pass
