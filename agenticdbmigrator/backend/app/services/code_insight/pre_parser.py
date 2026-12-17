"""Local pre-parser — extracts structural patterns from raw source text.

No LLM, no network calls. Raw text (SPs, .cs, .edmx) stays here and is never
forwarded to any external service. Only StructuredPayload and ImpliedFK objects
leave this module.
"""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import TYPE_CHECKING

from loguru import logger

from app.services.code_insight.models import (
    Child,
    DocumentShape,
    FilterSignal,
    ImpliedFK,
    JoinSignal,
    SortSignal,
    StructuredPayload,
)

if TYPE_CHECKING:
    from app.services.code_insight.adapters.base import RawSource

# ── Obsolescence markers ────────────────────────────────────────────────────
_OBSOLETE_MARKERS: tuple[str, ...] = (
    "[Obsolete]",
    "[Obsolete(",
    "// OBSOLETE",
    "// DEPRECATED",
    "// TODO: remove",
    "// TODO: delete",
    "#region LEGACY",
)

# ── Dynamic SQL markers ─────────────────────────────────────────────────────
_DYNAMIC_SQL_RE = re.compile(
    r"(EXEC\s*\(|sp_executesql|string\s+sql\s*=|StringBuilder|"
    r"string\.Format\s*\(|@sql\s*=|@query\s*=)",
    re.IGNORECASE,
)

# ── SQL structural patterns ─────────────────────────────────────────────────
_JOIN_RE = re.compile(
    r"\bJOIN\s+"
    r"(?:[\[\"]?(\w+)[\]\"]?\s*\.\s*)?"               # 1: optional joined schema (e.g. SalesLT)
    r"[\[\"]?(\w+)[\]\"]?"                             # 2: joined table
    r"\s+(?:(?:AS\s+)?[\[\"]?(\w+)[\]\"]?\s+)?ON\s+"  # 3: joined table's own alias (optional)
    r"[\[\"]?(\w+)[\]\"]?\.[\[\"]?(\w+)[\]\"]?\s*=\s*"  # 4.5: left  alias.column
    r"[\[\"]?(\w+)[\]\"]?\.[\[\"]?(\w+)[\]\"]?",        # 6.7: right alias.column
    re.IGNORECASE,
)
_WHERE_EXACT_RE = re.compile(
    r"\bWHERE\b.*?[\[\"]?(\w+)[\]\"]?\.[\[\"]?(\w+)[\]\"]?\s*=\s*@\w+",
    re.IGNORECASE | re.DOTALL,
)
_WHERE_LIKE_RE = re.compile(
    r"\bWHERE\b.*?[\[\"]?(\w+)[\]\"]?\.[\[\"]?(\w+)[\]\"]?\s+LIKE\s+",
    re.IGNORECASE | re.DOTALL,
)
_WHERE_BETWEEN_RE = re.compile(
    r"\bWHERE\b.*?[\[\"]?(\w+)[\]\"]?\.[\[\"]?(\w+)[\]\"]?\s+BETWEEN\s+",
    re.IGNORECASE | re.DOTALL,
)
_WHERE_IN_RE = re.compile(
    r"\bWHERE\b.*?[\[\"]?(\w+)[\]\"]?\.[\[\"]?(\w+)[\]\"]?\s+IN\s+\(",
    re.IGNORECASE | re.DOTALL,
)
_ORDER_BY_RE = re.compile(
    r"\bORDER\s+BY\s+[\[\"]?(\w+)[\]\"]?\.[\[\"]?(\w+)[\]\"]?",
    re.IGNORECASE,
)
_GROUP_BY_RE = re.compile(
    r"\bGROUP\s+BY\s+[\[\"]?(\w+)[\]\"]?\.[\[\"]?(\w+)[\]\"]?",
    re.IGNORECASE,
)
_TOP1_RE = re.compile(r"\bSELECT\s+TOP\s*[(\s]*1[)\s]", re.IGNORECASE)

# ── ON-clause "partial" detection (Story 11.1) ──────────────────────────────
# _JOIN_RE matches only the FIRST equality of an ON clause. When the clause has
# additional conditions (AND/OR) or a function expression, the parse is partial and
# the join-correctness validator must never report it as confidently "valid".
_ON_TAIL_STOP_RE = re.compile(
    r"\b(?:WHERE|INNER|LEFT|RIGHT|FULL|CROSS|JOIN|GROUP|ORDER|HAVING|UNION|SELECT)\b|;",
    re.IGNORECASE,
)
_EXTRA_COND_RE = re.compile(r"\b(?:AND|OR)\b", re.IGNORECASE)
_FUNC_CALL_RE = re.compile(r"\w+\s*\(")

# ── Table reference + alias extraction ──────────────────────────────────────
# Captures FROM/JOIN table declarations so the alias used in ON/WHERE/ORDER BY
# clauses (e.g. `p` in `p.PatientID`) can be resolved back to the real table name.
# Without this, JoinSignal.from_table and FilterSignal.table store SQL aliases,
# which never match real table names in schema_metadata (synthetic FKs are then
# dropped by topology, and field annotations never match in _resolve_es_type).
_TABLE_REF_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+"
    r"(?:[\[\"]?(\w+)[\]\"]?\s*\.\s*)?"          # optional schema (group 1)
    r"[\[\"]?(\w+)[\]\"]?"                          # table name (group 2)
    r"(?:\s+(?:AS\s+)?[\[\"]?(\w+)[\]\"]?)?",     # optional alias (group 3)
    re.IGNORECASE,
)
# Words that must never be treated as a table alias (they follow a table ref but
# are SQL keywords, not aliases — e.g. `FROM Patient WHERE ...`).
_ALIAS_STOPWORDS: frozenset[str] = frozenset({
    "ON", "WHERE", "INNER", "LEFT", "RIGHT", "FULL", "OUTER", "CROSS", "JOIN",
    "GROUP", "ORDER", "HAVING", "UNION", "WITH", "SELECT", "SET", "VALUES",
})

# ── Local / synthetic relation detection (Story 15.1) ───────────────────────
# A join whose source or target is a CTE, table variable, table-valued parameter
# type (READONLY), temp table, or system catalog view can never be a join-correctness
# bug. These relations are not in schema_metadata, so without this they leak as
# `table_unresolved` noise (e.g. the live `('ol','Warehouse.StockItems')` row, where
# `ol` aliases the TVP `@OrderLines`). We tag each join side so the validator excludes
# them. `@`/`#`-prefixed tokens also break the `\w+`-based base regexes above — which is
# exactly why their aliases never resolved — so we detect them separately here.
# Captures every CTE name defined in a WITH clause, generically across SQL dialects:
#   WITH cte AS ( ...                         — basic
#   WITH RECURSIVE cte AS ( ...               — ANSI / Postgres / MySQL
#   WITH cte (col1, col2, ...) AS ( ...       — explicit column list (recursive CTEs)
#   WITH [cte] AS (  /  "cte"  /  `cte`        — bracketed / quoted / backtick-quoted name
#   WITH a AS (...), b AS (...), c AS (...)    — chained (the leading `,` alternative)
# The optional `(col-list)` between the name and AS is what previously let column-list
# CTEs (e.g. a recursive category hierarchy) leak as base tables and get flagged as
# unresolved / column-missing by the join validator. group(1) is the bare CTE name.
_CTE_RE = re.compile(
    r"(?:\bWITH(?:\s+RECURSIVE)?|,)\s+[\[\"`]?(\w+)[\]\"`]?\s*(?:\([^)]*\))?\s*AS\s*\(",
    re.IGNORECASE,
)
_TABLE_VAR_RE = re.compile(r"\bDECLARE\s+@(\w+)\s+(?:AS\s+)?TABLE\b", re.IGNORECASE)
# TVP parameters are passed READONLY: `@name <schema>.<type> READONLY`.
_TVP_PARAM_RE = re.compile(r"@(\w+)\s+[\w.\[\]]+\s+READONLY\b", re.IGNORECASE)
# FROM/JOIN of a sigil (@/#) or CTE relation — capture its alias so ON-clause
# references resolve to "local". Base tables fall through (handled by alias_map).
_LOCAL_REF_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+([@#]{1,2}\w+|[\[\"`]?\w+[\]\"`]?)(?:\s+(?:AS\s+)?[\[\"`]?(\w+)[\]\"`]?)?",
    re.IGNORECASE,
)
_SYSTEM_SCHEMAS: tuple[str, ...] = ("sys.", "information_schema.")

# ── LINQ Include patterns ───────────────────────────────────────────────────
_INCLUDE_RE = re.compile(
    r"\.Include\s*\(\s*\w+\s*=>\s*\w+\.(\w+)\s*\)",
    re.IGNORECASE,
)
_THEN_INCLUDE_RE = re.compile(
    r"\.ThenInclude\s*\(\s*\w+\s*=>\s*\w+\.(\w+)\s*\)",
    re.IGNORECASE,
)
_CONTEXT_ENTITY_RE = re.compile(
    r"\b_?context\s*\.\s*(\w+)\s*(?:\n|\.(?:Include|Where|First|Single|ToList))",
    re.IGNORECASE,
)

# ── cs_file inline-SQL scan-completeness (spec-code-insight-scan-completeness) ──
# Problem: `parse_sql` used to regex-scan a .cs file's whole raw text directly — no
# comment/string-boundary awareness, so commented-out SQL false-positived and any
# interpolation/concatenation broke the table/column regexes. The pipeline below
# runs ONLY for `cs_file` sources (stored_proc/edmx_file keep scanning raw.text
# directly, unchanged): strip comments -> extract string literals (each carrying its
# original-file offset) -> classify EACH LITERAL INDEPENDENTLY as call-site or
# fallback -> concatenate the included segments into a scan blob -> hand the blob to
# the untouched downstream JOIN/WHERE/alias logic, mapping match offsets back to
# raw.text for accurate line_no.
#
# CRITICAL (this is exactly what a prior, reverted attempt got wrong): the call-site
# vs. fallback decision must never be a whole-file gate. A single recognized call
# site anywhere in the file must not suppress fallback detection of an unrelated
# bare literal elsewhere in that same file, and vice versa — see
# `_build_cs_scan_blob`, which decides per literal, independently.

# Recognized call-site markers. The 200-char lookback window (see
# `_CALL_SITE_LOOKBACK_CHARS`) is searched for one of these immediately before a
# literal; if found, the literal is treated as a call-site argument rather than a
# bare fallback candidate. Longer/more-specific alternatives are listed before their
# prefixes (e.g. QueryFirstOrDefault before QueryFirst) so alternation matches the
# intended method name rather than stopping at a shared prefix.
_CALL_SITE_RE = re.compile(
    r"SqlCommand\s*\("
    r"|CommandText\s*="
    r"|\.(?:QueryFirstOrDefault|QueryFirst|QuerySingleOrDefault|QuerySingle|"
    r"QueryAsync|Query|ExecuteAsync|Execute|FromSqlRaw|FromSqlInterpolated)"
    r"\s*(?:<[^>]*>)?\s*\(",
    re.IGNORECASE,
)
_CALL_SITE_LOOKBACK_CHARS = 200

# Fallback SQL-keyword list for literals NOT at a recognized call site. Includes
# ORDER BY / GROUP BY so a bare sort/group-only fragment isn't silently dropped.
_FALLBACK_KEYWORD_RE = re.compile(
    r"\b(?:SELECT|INSERT|UPDATE|DELETE|JOIN|WHERE|ORDER\s+BY|GROUP\s+BY)\b",
    re.IGNORECASE,
)

# A literal is "immediately concatenated" with the next one when only whitespace
# and a single `+` separate them (`"A" + "B"`, possibly spanning lines).
_CONCAT_GAP_RE = re.compile(r"^\s*\+\s*$", re.DOTALL)


@dataclass(frozen=True)
class _CsLiteral:
    """A single C# string literal found while scanning a .cs file.

    `content` is the raw (undecoded) text between the delimiting quotes — comments
    and other literals are never included. `content_start` is that text's offset in
    the ORIGINAL raw.text, used to map matches back for accurate line_no. `token_start`
    /`token_end` span the whole literal including its prefix (`$`/`@`) and quotes, used
    for call-site lookback and concatenation-gap checks.
    """

    content: str
    content_start: int
    token_start: int
    token_end: int


def _scan_cs_literals(text: str) -> list[_CsLiteral]:
    """Single-pass comment/string-boundary scanner for C# source.

    Strips `//` and `/* */` comments and yields every string literal (`"..."`,
    `@"..."`, `$"..."`, `$@"..."`/`@$"..."`) with its position in the original text.
    Comments and literals are mutually exclusive by construction: once a literal's
    opening delimiter is recognized, scanning jumps straight to its closing quote
    using that literal form's own escaping rule, so `//`/`/*` inside a live literal
    (e.g. `"http://x/y"`) is never mistaken for a comment, and text inside a real
    comment (including any quotes it contains) is never mistaken for a literal.
    """
    literals: list[_CsLiteral] = []
    n = len(text)
    i = 0
    while i < n:
        two = text[i : i + 2]
        if two == "//":
            nl = text.find("\n", i)
            i = nl if nl != -1 else n
            continue
        if two == "/*":
            end = text.find("*/", i + 2)
            i = end + 2 if end != -1 else n
            continue

        if text[i : i + 3] in ("$@\"", "@$\""):
            prefix_len, is_verbatim = 3, True
        elif two == '@"':
            prefix_len, is_verbatim = 2, True
        elif two == '$"':
            prefix_len, is_verbatim = 2, False
        elif text[i : i + 1] == '"':
            prefix_len, is_verbatim = 1, False
        else:
            i += 1
            continue

        token_start = i
        content_start = i + prefix_len
        j = content_start
        while j < n:
            c = text[j]
            if is_verbatim:
                if c == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        j += 2
                        continue
                    break
                j += 1
            else:
                if c == "\\":
                    j += 2
                    continue
                if c == '"':
                    break
                j += 1
        content_end = min(j, n)
        token_end = content_end + 1 if content_end < n else n
        literals.append(
            _CsLiteral(
                content=text[content_start:content_end],
                content_start=content_start,
                token_start=token_start,
                token_end=token_end,
            )
        )
        i = token_end

    return literals


def _unwrap_interp_holes(content: str, base_offset: int) -> list[tuple[str, int]]:
    """Collapse `{{`/`}}` and unwrap `{expr}` interpolation holes, preserving offsets.

    Returns a list of (chunk_text, original_offset) pairs whose concatenation is the
    unwrapped text; every chunk maps 1:1 to a contiguous run of `content` (escaped
    braces and hole delimiters are handled as their own single-char/hole chunks), so
    match positions inside a chunk can be mapped back to the original file exactly.
    `{{` and `}}` are collapsed BEFORE generic `{expr}` unwrapping runs (a single
    left-to-right pass naturally gives escaped pairs priority over hole detection),
    so a real hole adjacent to an escaped brace is never corrupted.
    """
    chunks: list[tuple[str, int]] = []
    n = len(content)
    i = 0
    buf_start = 0

    def flush(end_idx: int) -> None:
        if end_idx > buf_start:
            chunks.append((content[buf_start:end_idx], base_offset + buf_start))

    while i < n:
        if content[i] == "{" and i + 1 < n and content[i + 1] == "{":
            flush(i)
            chunks.append(("{", base_offset + i))
            i += 2
            buf_start = i
            continue
        if content[i] == "}" and i + 1 < n and content[i + 1] == "}":
            flush(i)
            chunks.append(("}", base_offset + i))
            i += 2
            buf_start = i
            continue
        if content[i] == "{":
            flush(i)
            j = i + 1
            depth = 1
            while j < n and depth > 0:
                if content[j] == "{":
                    depth += 1
                elif content[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            hole_end = j if j < n else n
            hole_text = content[i + 1 : hole_end]
            if hole_text:
                chunks.append((hole_text, base_offset + i + 1))
            i = hole_end + 1 if hole_end < n else n
            buf_start = i
            continue
        i += 1

    flush(n)
    return chunks


def _build_cs_scan_blob(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Build the scan blob for a `cs_file` source's `parse_sql` pass.

    For each string literal found by `_scan_cs_literals`, INDEPENDENTLY (never as a
    whole-file gate):
      (a) if it's immediately preceded by a recognized call-site marker -> unwrap its
          interpolation holes, join it with any immediately-following
          `+`-concatenated literal(s), and include the joined result;
      (b) otherwise -> include it on its own only if its own text matches the
          SQL-keyword fallback list.
    Included segments are concatenated in original file order (separated by a
    newline between segments, so unrelated fragments never accidentally fuse into a
    new keyword) into one blob, alongside an offset map from blob position to the
    original raw.text position, so callers can resolve accurate line numbers.
    """
    literals = _scan_cs_literals(text)
    blocks: list[list[tuple[str, int]]] = []
    consumed: set[int] = set()

    for i, lit in enumerate(literals):
        if i in consumed:
            continue

        # Clip the lookback window at the previous literal's end (not just 200 chars
        # back) so a call-site marker belonging to an earlier, unrelated literal can
        # never leak across a literal boundary and be misattributed to this one —
        # each literal's classification must depend only on the code between it and
        # its nearest preceding literal, never on a farther-away, already-consumed
        # call site (that would smuggle a whole-file-ish gate back in).
        prev_end = literals[i - 1].token_end if i > 0 else 0
        window_start = max(prev_end, lit.token_start - _CALL_SITE_LOOKBACK_CHARS)
        is_call_site = bool(_CALL_SITE_RE.search(text[window_start : lit.token_start]))

        if is_call_site:
            chain = [i]
            j = i + 1
            while j < len(literals):
                gap = text[literals[chain[-1]].token_end : literals[j].token_start]
                if _CONCAT_GAP_RE.match(gap):
                    chain.append(j)
                    j += 1
                else:
                    break
            block: list[tuple[str, int]] = []
            for idx in chain:
                block.extend(
                    _unwrap_interp_holes(literals[idx].content, literals[idx].content_start)
                )
                if idx != i:
                    consumed.add(idx)
            if block:
                blocks.append(block)
        else:
            if _FALLBACK_KEYWORD_RE.search(lit.content):
                blocks.append([(lit.content, lit.content_start)])

    blob_parts: list[str] = []
    offset_map: list[tuple[int, int]] = []
    pos = 0
    for block_idx, block in enumerate(blocks):
        if block_idx > 0:
            blob_parts.append("\n")
            pos += 1
        for chunk_text, chunk_original_offset in block:
            offset_map.append((pos, chunk_original_offset))
            blob_parts.append(chunk_text)
            pos += len(chunk_text)

    return "".join(blob_parts), offset_map


def _map_blob_offset_to_original(pos: int, offset_map: list[tuple[int, int]]) -> int:
    """Map a position in the synthetic scan blob back to its original raw.text offset.

    `offset_map` is a list of (blob_offset, original_offset) breakpoints in ascending
    blob_offset order (one per contiguous chunk copied verbatim from the original
    text). Binary-search for the rightmost breakpoint at or before `pos`, then add
    the in-chunk delta — exact, since each chunk is a verbatim, unmodified slice.
    An empty offset_map means no cs_file preprocessing occurred (non-cs_file source),
    so `pos` is already a raw.text offset and is returned unchanged.
    """
    if not offset_map:
        return pos
    lo, hi = 0, len(offset_map) - 1
    blob_offset, original_offset = offset_map[0]
    while lo <= hi:
        mid = (lo + hi) // 2
        if offset_map[mid][0] <= pos:
            blob_offset, original_offset = offset_map[mid]
            lo = mid + 1
        else:
            hi = mid - 1
    return original_offset + (pos - blob_offset)


# Heuristic: plural entity name → singular table name
def _depluralize(name: str) -> str:
    if name.endswith("ies"):
        return name[:-3] + "y"
    if name.endswith("ses") or name.endswith("xes") or name.endswith("zes"):
        return name[:-2]
    if name.endswith("s") and not name.endswith("ss"):
        return name[:-1]
    return name


class StructureExtractor:
    """Deterministic, local-only parser. No LLM, no network."""

    def extract_all(
        self, raw_sources: list[RawSource]
    ) -> tuple[list[StructuredPayload], list[DocumentShape]]:
        payloads: list[StructuredPayload] = []
        shapes: list[DocumentShape] = []

        for src in raw_sources:
            try:
                if src.source_type == "edmx_file":
                    implied = self.parse_edmx(src)
                    if implied:
                        payloads.extend(self._implied_fks_to_payloads(implied, src))
                elif src.source_type == "cs_file":
                    cs_shapes = self.parse_cs_linq(src)
                    shapes.extend(cs_shapes)
                    payload = self.parse_sql(src)
                    if payload.joins or payload.filters:
                        payloads.append(payload)
                elif src.source_type == "stored_proc":
                    payload = self.parse_sql(src)
                    # Skip signal-free SPs (utility/DDL/logging procedures) — they
                    # add nothing for the LLM but inflate batch token counts toward
                    # the Groq TPM cap. Mirrors the cs_file guard above.
                    if payload.joins or payload.filters:
                        payloads.append(payload)
            except Exception as exc:
                logger.warning("pre_parser: error processing {}: {}", src.name, exc)

        return payloads, shapes

    # ── .edmx parser ─────────────────────────────────────────────────────────

    def parse_edmx(self, raw: RawSource) -> list[ImpliedFK]:
        """Extract Association cardinality from .edmx XML. Namespace-aware (M1 fix)."""
        implied: list[ImpliedFK] = []
        try:
            root = ET.fromstring(raw.text)
        except ET.ParseError as exc:
            logger.warning("edmx parse error in {}: {}", raw.name, exc)
            return implied

        # Walk all elements looking for Association tags (namespace-agnostic fallback)
        for elem in root.iter():
            local = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
            if local != "Association":
                continue
            ends = [
                c for c in elem
                if (c.tag.split("}")[-1] if "}" in c.tag else c.tag) == "End"
            ]
            if len(ends) != 2:
                continue
            mult = {e.get("Role"): e.get("Multiplicity", "1") for e in ends}
            roles = list(mult.keys())
            if len(roles) != 2:
                continue

            # Determine one/many sides
            many_role = next(
                (r for r, m in mult.items() if m in ("*", "0..*")), None
            )
            one_role = next(
                (r for r, m in mult.items() if m in ("1", "0..1")), None
            )
            # EDMX Role attributes are entity class names — already singular.
            # Do NOT depluralize them: that corrupts any name ending in "s"
            # (e.g. "Address" -> "Addres", "Status" -> "Statu"), so the resulting
            # ImpliedFK never matches a real table in schema_metadata and the
            # synthetic FK is silently dropped by topology wiring.
            if many_role and one_role:
                cardinality = "one_to_many"
                from_table = many_role
                to_table = one_role
            else:
                cardinality = "one_to_one"
                from_table = roles[0]
                to_table = roles[1]

            implied.append(
                ImpliedFK(
                    from_table=from_table,
                    to_table=to_table,
                    cardinality=cardinality,
                    source_type="edmx_association",
                )
            )

        return implied

    # ── .cs LINQ parser ───────────────────────────────────────────────────────

    def parse_cs_linq(self, raw: RawSource) -> list[DocumentShape]:
        """Extract .Include()/.ThenInclude() chains from C# source."""
        shapes: list[DocumentShape] = []
        text = raw.text

        # Find root entity from _context.EntityName.Include(...)
        for ctx_match in _CONTEXT_ENTITY_RE.finditer(text):
            entity_name = ctx_match.group(1)
            root_table = _depluralize(entity_name)

            # Find the chain starting at this context access
            chain_start = ctx_match.start()
            # Get the rest of the line/statement (up to semicolon or end of line block)
            chain_text = text[chain_start:chain_start + 2000]

            # Walk Include / ThenInclude tokens in positional order so each
            # ThenInclude nests under its immediately preceding navigation, not
            # under the first Include. A bare findall() lumps every ThenInclude
            # in the statement under Include #1 and loses the nesting for any
            # later .Include(...).ThenInclude(...) chain.
            tokens: list[tuple[int, str, str]] = []
            for m in _INCLUDE_RE.finditer(chain_text):
                tokens.append((m.start(), "include", m.group(1)))
            for m in _THEN_INCLUDE_RE.finditer(chain_text):
                tokens.append((m.start(), "then", m.group(1)))
            tokens.sort(key=lambda t: t[0])

            if not any(kind == "include" for _pos, kind, _name in tokens):
                continue

            children: list[Child] = []
            # current_chain tracks the active Include -> ThenInclude -> ... path
            # so a ThenInclude attaches to the deepest node of that path.
            current_chain: list[Child] = []
            for _pos, kind, name in tokens:
                node = Child(table=_depluralize(name), cardinality="one_to_many")
                if kind == "include":
                    children.append(node)
                    current_chain = [node]
                else:  # "then" — nest under the deepest node of the current chain
                    if current_chain:
                        current_chain[-1].children.append(node)
                        current_chain.append(node)
                    else:
                        # ThenInclude with no preceding Include — treat as top-level
                        children.append(node)
                        current_chain = [node]

            if children:
                shapes.append(DocumentShape(root=root_table, children=children))

        return shapes

    # ── SQL parser (stored procs + Dapper strings in .cs) ────────────────────

    @staticmethod
    def _build_alias_map(text: str) -> dict[str, str]:
        """Map every table alias (and bare table name) to its real table name.

        Both `alias` → table and `table` → table are recorded so that ON/WHERE/
        ORDER BY references resolve whether they use an alias or the full name.
        Schema-qualified declarations (`dbo.Patient p`) resolve to `dbo.Patient`.
        """
        alias_map: dict[str, str] = {}
        for m in _TABLE_REF_RE.finditer(text):
            schema, table, alias = m.group(1), m.group(2), m.group(3)
            full = f"{schema}.{table}" if schema else table
            alias_map[table.lower()] = full
            if alias and alias.upper() not in _ALIAS_STOPWORDS:
                alias_map[alias.lower()] = full
        return alias_map

    @staticmethod
    def _ambiguous_aliases(text: str) -> set[str]:
        """Aliases (and bare table names) bound to MORE THAN ONE distinct table across the
        proc. Resolving such a token through the proc-global alias map is unreliable, so a
        join that depends on one (other than via its own join-local binding) is degraded to
        `partial` rather than emitting a confident — possibly phantom — finding.
        """
        seen: dict[str, set[str]] = {}
        for m in _TABLE_REF_RE.finditer(text):
            schema, table, alias = m.group(1), m.group(2), m.group(3)
            full = (f"{schema}.{table}" if schema else table).lower()
            seen.setdefault(table.lower(), set()).add(full)
            if alias and alias.upper() not in _ALIAS_STOPWORDS:
                seen.setdefault(alias.lower(), set()).add(full)
        return {tok for tok, fulls in seen.items() if len(fulls) > 1}

    @staticmethod
    def _local_relation_names(text: str) -> set[str]:
        """Lowercased, sigil-stripped names of CTEs, table vars, and TVP params."""
        names: set[str] = set()
        for m in _CTE_RE.finditer(text):
            names.add(m.group(1).lower())
        for m in _TABLE_VAR_RE.finditer(text):
            names.add(m.group(1).lower())
        for m in _TVP_PARAM_RE.finditer(text):
            names.add(m.group(1).lower())
        return names

    @staticmethod
    def _local_aliases(text: str, local_names: set[str]) -> set[str]:
        """Aliases (and bare names) of FROM/JOIN relations that are local/synthetic."""
        aliases: set[str] = set()
        for m in _LOCAL_REF_RE.finditer(text):
            tok, alias = m.group(1), m.group(2)
            is_sigil = tok[:1] in "@#"
            bare = tok.strip('[]"`').lstrip("@#").lower()
            if is_sigil or bare in local_names:
                aliases.add(bare)
                if alias and alias.upper() not in _ALIAS_STOPWORDS:
                    aliases.add(alias.lower())
        return aliases

    def parse_sql(self, raw: RawSource) -> StructuredPayload:
        """Extract JOIN/WHERE/ORDER BY/GROUP BY patterns. No raw SQL in output.

        For `cs_file` sources, the text fed to the JOIN/WHERE/alias logic below is a
        synthetic scan blob assembled from that file's string literals (comments
        stripped, call-site/fallback literals classified independently — see
        `_build_cs_scan_blob`), NOT the raw C# source; match offsets are mapped back
        to `raw.text` via `offset_map` for `line_no`. `stored_proc`/`edmx_file`
        sources are unaffected: they scan `raw.text` directly, exactly as before.
        """
        if raw.source_type == "cs_file":
            text, offset_map = _build_cs_scan_blob(raw.text)
        else:
            text = raw.text
            offset_map = []
        age_years = self._age_years(raw.modified_at)
        obsolete = self.detect_obsolescence(raw)
        has_dynamic_sql = self.detect_dynamic_sql(raw)
        is_top1 = bool(_TOP1_RE.search(text))

        alias_map = self._build_alias_map(text)
        local_names = self._local_relation_names(text)
        local_aliases = self._local_aliases(text, local_names)
        ambiguous_aliases = self._ambiguous_aliases(text)

        def _resolve(token: str) -> str:
            return alias_map.get(token.lower(), token)

        def _kind(alias: str | None, resolved: str) -> str:
            r = resolved.lower()
            if r.startswith(_SYSTEM_SCHEMAS):
                return "system"
            a = (alias or "").lower()
            if (
                a in local_aliases
                or a in local_names
                or r.lstrip("@#") in local_names
                or r.startswith(("@", "#"))
            ):
                return "local"
            return "base_table"

        joins: list[JoinSignal] = []
        seen_joins: set[tuple[str, str, str, str]] = set()
        for m in _JOIN_RE.finditer(text):
            joined_schema = m.group(1)
            joined_table = f"{joined_schema}.{m.group(2)}" if joined_schema else m.group(2)
            joined_alias = (m.group(3) or "").lower()
            left_alias, left_col = m.group(4), m.group(5)
            right_alias, right_col = m.group(6), m.group(7)
            # Resolve both sides of the ON condition to real table names (Story 11.1 —
            # the right alias is resolved through alias_map, not assumed == to_table).
            #
            # Alias-scoping fix: `JOIN <table> AS <alias>` binds <alias> to <table> *in
            # this statement*. In multi-statement / dynamic-SQL procs the same short alias
            # (c, s, p) is reused for different tables, and the proc-global alias_map is
            # last-write-wins — so resolving the ON side through the global map fabricates
            # phantom joins (e.g. Suppliers.DeliveryCityID = Customers.CityID when `c`
            # meant [Application].Cities here but Sales.Customers in a later block). The
            # join's OWN alias must win over the global map; the other side is the
            # pre-existing (FROM / earlier-JOIN) table and uses the global map.
            # `globally_resolved_aliases` = the ON-side aliases NOT bound join-locally; they
            # go through the proc-global map and so are the ones whose ambiguity (if any)
            # makes this join unreliable.
            if joined_alias and right_alias.lower() == joined_alias:
                from_table = _resolve(left_alias)
                to_table = joined_table
                globally_resolved_aliases = (left_alias,)
            elif joined_alias and left_alias.lower() == joined_alias:
                from_table = joined_table
                to_table = _resolve(right_alias)
                globally_resolved_aliases = (right_alias,)
            else:
                from_table = _resolve(left_alias)
                to_table = alias_map.get(right_alias.lower(), joined_table)
                globally_resolved_aliases = (left_alias, right_alias)
            # Drop only degenerate/unresolved noise — same table AND same column carries
            # no information. A genuine self-join (same table, DIFFERENT columns, e.g.
            # Employee.ManagerID = Employee.EmployeeID) is KEPT so join-correctness
            # validation (Epic 11) can inspect it. (Behaviour change from the prior
            # "skip all self-joins" guard, mandated by Story 11.1 AC.)
            if (
                from_table.lower() == to_table.lower()
                and (left_col or "").lower() == (right_col or "").lower()
            ):
                continue
            # Key on the columns too, not just the table pair: a table pair can carry
            # several distinct relationships (e.g. Order.ShipToAddressID and
            # Order.BillToAddressID both → Address). Deduping by table pair alone would
            # collapse them and hide a wrong-column join on all but the first — exactly
            # the failure mode Epic 11 exists to catch. (H1)
            key = (
                from_table.lower(),
                to_table.lower(),
                (left_col or "").lower(),
                (right_col or "").lower(),
            )
            if key not in seen_joins:
                seen_joins.add(key)
                cardinality = "one_to_one" if is_top1 else "one_to_many"
                # "partial" when the ON clause has more than the first equality
                # (additional AND/OR conditions) or a function expression.
                clause = m.group(0)
                tail_stop = _ON_TAIL_STOP_RE.search(text, m.end())
                on_tail = text[m.end(): tail_stop.start() if tail_stop else len(text)]
                is_partial = (
                    bool(_EXTRA_COND_RE.search(on_tail))
                    or bool(_FUNC_CALL_RE.search(clause))
                    # A globally-resolved side bound to an ambiguous alias can't be trusted
                    # — degrade to a warning instead of a confident (phantom) finding.
                    or any(a.lower() in ambiguous_aliases for a in globally_resolved_aliases)
                )
                joins.append(
                    JoinSignal(
                        from_table=from_table,
                        to_table=to_table,
                        on_col=left_col,
                        cardinality_hint=cardinality,
                        right_on_col=right_col,
                        raw_clause=clause,
                        source_object=raw.name,
                        line_no=raw.text.count(
                            "\n", 0, _map_blob_offset_to_original(m.start(), offset_map)
                        ) + 1,
                        partial=is_partial,
                        from_kind=_kind(left_alias, from_table),
                        to_kind=_kind(right_alias, to_table),
                    )
                )

        # Story 15.1: audit trail — non-base-table joins are excluded by the validator,
        # but we count them per source so the exclusion is visible, never silent.
        excluded = sum(
            1 for j in joins if j.from_kind != "base_table" or j.to_kind != "base_table"
        )
        if excluded:
            logger.info(
                "pre_parser: {} excluded {} non-base-table join(s)", raw.name, excluded
            )

        filters: list[FilterSignal] = []
        filter_freq: dict[tuple[str, str, str], int] = {}

        def _bump(table: str, field: str, pattern: str) -> None:
            k = (_resolve(table), field, pattern)
            filter_freq[k] = filter_freq.get(k, 0) + 1

        for m in _WHERE_EXACT_RE.finditer(text):
            _bump(m.group(1), m.group(2), "exact_match")
        for m in _WHERE_IN_RE.finditer(text):
            _bump(m.group(1), m.group(2), "exact_match")
        for m in _WHERE_LIKE_RE.finditer(text):
            _bump(m.group(1), m.group(2), "full_text")
        for m in _WHERE_BETWEEN_RE.finditer(text):
            _bump(m.group(1), m.group(2), "range")

        for (table, field, pattern), freq in filter_freq.items():
            filters.append(FilterSignal(table=table, field=field, pattern=pattern, freq=freq))

        order_by = [
            SortSignal(table=_resolve(m.group(1)), field=m.group(2))
            for m in _ORDER_BY_RE.finditer(text)
        ]
        group_by = [
            SortSignal(table=_resolve(m.group(1)), field=m.group(2))
            for m in _GROUP_BY_RE.finditer(text)
        ]

        return StructuredPayload(
            source_name=raw.name,
            source_type=raw.source_type,
            source_age_years=age_years,
            joins=joins,
            filters=filters,
            order_by=order_by,
            group_by=group_by,
            obsolete=obsolete,
            has_dynamic_sql=has_dynamic_sql,
        )

    # ── Helpers ───────────────────────────────────────────────────────────────

    def detect_obsolescence(self, raw: RawSource) -> bool:
        return any(marker in raw.text for marker in _OBSOLETE_MARKERS)

    def detect_dynamic_sql(self, raw: RawSource) -> bool:
        return bool(_DYNAMIC_SQL_RE.search(raw.text))

    @staticmethod
    def _age_years(modified_at: float) -> float:
        now = time.time()
        if modified_at <= 0:
            return 0.0
        return max(0.0, (now - modified_at) / (365.25 * 24 * 3600))

    @staticmethod
    def _implied_fks_to_payloads(
        implied: list[ImpliedFK], raw: RawSource
    ) -> list[StructuredPayload]:
        age = StructureExtractor._age_years(raw.modified_at)
        payloads = []
        for fk in implied:
            payloads.append(
                StructuredPayload(
                    source_name=raw.name,
                    source_type=raw.source_type,
                    source_age_years=age,
                    joins=[
                        JoinSignal(
                            from_table=fk.from_table,
                            to_table=fk.to_table,
                            on_col=fk.join_col,
                            cardinality_hint=fk.cardinality,
                            right_on_col=fk.join_col,
                        )
                    ],
                )
            )
        return payloads
