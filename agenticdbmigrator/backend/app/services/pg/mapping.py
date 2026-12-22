"""Source -> destination table/column mapping proposals.

Order of evidence: exact snake_case name > fuzzy name > LLM suggestion (optional, validated against real
destination names) > unmapped. Pure functions plus an async orchestrator that takes the LLM as injected callables.
"""

import csv
import difflib
import hashlib
import io
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from pydantic import BaseModel

from app.models.schemas import ColumnMetadata, TableMetadata
from app.services.pg.schema_compare import _BACKUP
from app.services.pg.type_map import CONVERTED_PREFIX, compare_types, map_type, match_key, to_name, to_snake

FUZZY_CUTOFF = 0.8


class ColumnMapping(BaseModel):
    source: str
    dest: str | None = None
    confidence: str = "none"  # exact | fuzzy | llm | generated | manual | none
    type_level: str = ""  # exact | compatible | lossy | incompatible
    issues: list[str] = []


class TableMapping(BaseModel):
    source: str
    dest: str | None = None
    confidence: str = "none"
    status: str = "unmapped"  # proposed | approved | excluded | unmapped
    reason: str = ""
    looks_like_backup: bool = False
    source_has_pk: bool = True
    columns: list[ColumnMapping] = []
    dest_required_unmapped: list[str] = []  # NOT NULL destination columns no source column feeds


def _text_cut(c: "ColumnMapping") -> bool:
    return any(i.startswith(("destination length", "source is unbounded text", CONVERTED_PREFIX)) for i in (c.issues or []))


class PgMapping(BaseModel):
    destination_schema_exists: bool
    tables: list[TableMapping]
    source_columns: dict[str, dict[str, dict]]  # table -> col -> {type, nullable}; used to validate edits
    dest_columns: dict[str, dict[str, dict]]
    llm: dict = {"used": False, "skipped_reason": None}
    updated_at: str = ""

    def issues(self) -> dict[str, list[str]]:
        """Reasons each non-excluded table is likely to fail loading, from the mapping alone (no data read).

        Same rule as the warning symbol in the UI (frontend shared/pg-table-issues.ts). Source columns that are
        merely left unmapped are not listed: the copy skips them.
        """
        out: dict[str, list[str]] = {}
        for t in self.tables:
            if t.status == "excluded":
                continue
            why = []
            if t.dest_required_unmapped:
                why.append(f"{len(t.dest_required_unmapped)} required destination column(s) get no value: {', '.join(t.dest_required_unmapped[:4])}")
            if n := sum(1 for c in (t.columns or []) if c.type_level == "incompatible"):
                why.append(f"{n} column(s) have incompatible types")
            # Too-long text is cut, and int/text->bool/date/uuid values are converted, by the copy; both are reported on
            # the Load data tab, so they do not block approval (epic 15, story 15.2).
            if n := sum(1 for c in (t.columns or []) if c.type_level == "lossy" and not _text_cut(c)):
                why.append(f"{n} column(s) may lose data (too small or imprecise)")
            if why:
                out[t.source] = why
        return out

    def fingerprint(self) -> str:
        """Changes whenever a table's destination, decision or column mapping changes, so an approval cannot outlive an edit."""
        rows = [[t.source, t.dest, t.status, [[c.source, c.dest] for c in t.columns]]
                for t in sorted(self.tables, key=lambda x: x.source)]
        return hashlib.sha1(json.dumps(rows).encode()).hexdigest()[:12]

    def summary(self) -> dict:
        t = self.tables
        by = lambda f: sum(1 for x in t if f(x))  # noqa: E731
        return {
            "tables": len(t), "approved": by(lambda x: x.status == "approved"),
            "excluded": by(lambda x: x.status == "excluded"), "proposed": by(lambda x: x.status == "proposed"),
            "unmapped": by(lambda x: x.status == "unmapped"),
            "needs_attention": by(lambda x: x.status != "excluded" and any(c.type_level in ("lossy", "incompatible") or c.dest is None for c in x.columns)),
            "ready": all(x.status in ("approved", "excluded") for x in t) and bool(t),
        }


# ── pure matching ──────────────────────────────────────────────────────────

def _fuzzy(name: str, candidates: list[str]) -> str | None:
    hit = difflib.get_close_matches(name, candidates, n=1, cutoff=FUZZY_CUTOFF)
    return hit[0] if hit else None


def pair_tables(source: list[TableMetadata], dest: list[TableMetadata]) -> dict[str, tuple[str, str]]:
    """source name -> (dest name, confidence) for exact then fuzzy name matches. One dest per source."""
    free = {t.name: t.name for t in dest}
    by_key = {match_key(n): n for n in free}
    pairs: dict[str, tuple[str, str]] = {}
    for s in source:
        d = by_key.get(match_key(s.name))
        if d in free:
            pairs[s.name] = (free.pop(d), "exact")
    for s in source:
        if s.name in pairs:
            continue
        hit = _fuzzy(to_snake(s.name), list(free))
        if hit:
            pairs[s.name] = (free.pop(hit), "fuzzy")
    return pairs


def _col_info(c: ColumnMetadata) -> dict:
    return {"type": c.data_type, "nullable": c.nullable, "has_default": getattr(c, "has_default", False),
            "fk": bool(c.is_foreign_key)}


def type_check(src_type: str, src_nullable: bool, dest: dict) -> tuple[str, list[str]]:
    level, reason = compare_types(src_type, dest["type"])
    issues = [reason] if reason else []
    if src_nullable and not dest["nullable"]:
        issues.append("source allows NULL but destination is NOT NULL")
    return level, issues


def match_columns(src: TableMetadata, dest: TableMetadata) -> list[ColumnMapping]:
    free = {c.name: c for c in dest.columns}
    out: dict[str, ColumnMapping] = {}
    by_key = {match_key(n): n for n in free}
    for sc in src.columns:
        d = by_key.get(match_key(sc.name))
        if d in free:
            out[sc.name] = ColumnMapping(source=sc.name, dest=d, confidence="exact")
            free.pop(d)
    for sc in src.columns:
        if sc.name in out:
            continue
        want = to_snake(sc.name)
        suffixed = [n for n in free if n.endswith("_" + want)]  # CaseID -> iverify_case_id (destination adds a table prefix)
        hit = suffixed[0] if len(suffixed) == 1 else _fuzzy(want, list(free))
        if hit:
            out[sc.name] = ColumnMapping(source=sc.name, dest=hit, confidence="fuzzy")
            free.pop(hit)
    return [out.get(sc.name) or ColumnMapping(source=sc.name) for sc in src.columns]


def finish_columns(cols: list[ColumnMapping], src: TableMetadata, dest: TableMetadata) -> tuple[list[ColumnMapping], list[str]]:
    sby = {c.name: c for c in src.columns}
    dby = {c.name: c for c in dest.columns}
    for m in cols:
        if m.dest and m.dest in dby:
            m.type_level, m.issues = type_check(sby[m.source].data_type, sby[m.source].nullable, _col_info(dby[m.dest]))
        elif not m.dest:
            m.issues = ["no destination column"]
    fed = {m.dest for m in cols if m.dest}
    return cols, _unfillable({c.name: _col_info(c) for c in dest.columns}, fed)


def _unfillable(dest_cols: dict[str, dict], fed: set[str]) -> list[str]:
    """NOT NULL destination columns that nothing feeds and that the copy has no stand-in for.

    The rest (ids, timestamps, flags, text...) are filled by the copy with a stand-in and reported after the run.
    A foreign-key column never gets a stand-in (it would point at no parent row), so it is listed when unfed.
    """
    from app.services.pg.copy_rows import fallback  # imported late: copy_rows imports this module

    return sorted(n for n, i in dest_cols.items()
                  if not i["nullable"] and not i.get("has_default") and n not in fed
                  and (i.get("fk") or not fallback(i["type"])))


def _generated(src: TableMetadata, naming: str = "snake") -> TableMapping:
    """No destination schema: names come from the DDL generator's own rules, types from the type map."""
    return TableMapping(
        source=src.name, dest=to_name(src.name, naming), confidence="generated", status="proposed",
        reason="destination schema will be generated from the source",
        looks_like_backup=bool(_BACKUP.search(src.name)), source_has_pk=any(c.is_primary_key for c in src.columns),
        columns=[ColumnMapping(source=c.name, dest=to_name(c.name, "keep"), confidence="generated", type_level="exact",
                               issues=["lossy mapping: " + map_type(c.data_type).note] if map_type(c.data_type).lossy else [])
                 for c in src.columns],
    )


# ── orchestrator (LLM injected, optional) ──────────────────────────────────

TableSuggest = Callable[[list[TableMetadata], list[TableMetadata]], Awaitable[dict[str, tuple[str, str]]]]
ColumnSuggest = Callable[[dict[str, tuple[TableMetadata, TableMetadata, list[ColumnMapping]]]], Awaitable[dict[str, dict[str, str]]]]


async def propose_mapping(
    source: list[TableMetadata],
    dest: list[TableMetadata],
    previous: PgMapping | None = None,
    suggest_tables: TableSuggest | None = None,
    suggest_columns: ColumnSuggest | None = None,
    naming: str = "snake",
) -> PgMapping:
    src_cols = {t.name: {c.name: _col_info(c) for c in t.columns} for t in source}
    dst_cols = {t.name: {c.name: _col_info(c) for c in t.columns} for t in dest}
    if not dest:
        return _stamp(PgMapping(destination_schema_exists=False, tables=[_generated(s, naming) for s in source],
                                source_columns=src_cols, dest_columns=dst_cols))

    sby, dby = {t.name: t for t in source}, {t.name: t for t in dest}
    pairs = pair_tables(source, dest)
    if suggest_tables:
        unmatched = [s for s in source if s.name not in pairs]
        free = [d for d in dest if d.name not in {p[0] for p in pairs.values()}]
        if unmatched and free:
            valid = {d.name for d in free}
            for sname, (dname, _reason) in (await suggest_tables(unmatched, free)).items():
                if sname in sby and sname not in pairs and dname in valid and dname not in {p[0] for p in pairs.values()}:
                    pairs[sname] = (dname, "llm")

    tables: list[TableMapping] = []
    gaps: dict[str, tuple[TableMetadata, TableMetadata, list[ColumnMapping]]] = {}
    for s in source:
        tm = TableMapping(source=s.name, looks_like_backup=bool(_BACKUP.search(s.name)),
                          source_has_pk=any(c.is_primary_key for c in s.columns))
        if s.name in pairs:
            dname, conf = pairs[s.name]
            tm.dest, tm.confidence, tm.status = dname, conf, "proposed"
            tm.columns = match_columns(s, dby[dname])
            if any(c.dest is None for c in tm.columns):
                gaps[s.name] = (s, dby[dname], tm.columns)
        else:
            tm.reason = "no destination table matched; needs a decision (map, exclude, or new table)"
            tm.columns = [ColumnMapping(source=c.name) for c in s.columns]
        tables.append(tm)

    if suggest_columns and gaps:
        for tname, picks in (await suggest_columns(gaps)).items():
            if tname not in gaps:  # the model named a table we didn't ask about
                continue
            _s, d, cols = gaps[tname]
            free = {c.name for c in d.columns} - {c.dest for c in cols if c.dest}
            for c in cols:
                pick = picks.get(c.source)
                if c.dest is None and pick in free:
                    c.dest, c.confidence = pick, "llm"
                    free.discard(pick)

    for tm in tables:
        if tm.dest:
            tm.columns, tm.dest_required_unmapped = finish_columns(tm.columns, sby[tm.source], dby[tm.dest])

    m = PgMapping(destination_schema_exists=True, tables=tables, source_columns=src_cols, dest_columns=dst_cols,
                  llm={"used": bool(suggest_tables or suggest_columns), "skipped_reason": None})
    return _stamp(_refresh_required(_keep_decisions(m, previous)))


def _refresh_required(m: PgMapping) -> PgMapping:
    """Kept (approved/manual) tables carry the list computed when they were saved; recompute it from the fresh schema."""
    for t in m.tables:
        if t.dest and t.dest in m.dest_columns:
            fed = {c.dest for c in t.columns if c.dest}
            t.dest_required_unmapped = _unfillable(m.dest_columns[t.dest], fed)
            for c in t.columns:  # type rules change between releases: re-judge the kept columns too
                if c.dest in m.dest_columns[t.dest] and c.source in m.source_columns.get(t.source, {}):
                    s = m.source_columns[t.source][c.source]
                    c.type_level, c.issues = type_check(s["type"], s["nullable"], m.dest_columns[t.dest][c.dest])
            if t.status == "approved" and any(c.type_level == "incompatible" for c in t.columns):
                t.status = "proposed"  # the rules changed under an approval: it needs another look
    return m


def _stamp(m: PgMapping) -> PgMapping:
    m.updated_at = datetime.now(UTC).isoformat()
    return m


def _keep_decisions(new: PgMapping, previous: PgMapping | None) -> PgMapping:
    """Re-proposing must never undo a human's approval/exclusion/manual edit."""
    if not previous:
        return new
    old = {t.source: t for t in previous.tables if t.status in ("approved", "excluded") or t.confidence == "manual"}
    new.tables = [old[t.source] if t.source in old and (old[t.source].dest is None or old[t.source].dest in new.dest_columns) else t
                  for t in new.tables]
    return new


# ── human edits ────────────────────────────────────────────────────────────

def apply_edit(m: PgMapping, source: str, dest: str | None = None, status: str | None = None,
               columns: dict[str, str | None] | None = None, clear_dest: bool = False) -> TableMapping:
    t = next((x for x in m.tables if x.source == source), None)
    if t is None:
        raise ValueError(f"unknown source table '{source}'")
    if status and status not in ("proposed", "approved", "excluded"):
        raise ValueError("status must be proposed, approved or excluded")
    if dest is not None and m.destination_schema_exists and dest not in m.dest_columns:
        raise ValueError(f"destination table '{dest}' does not exist")
    if clear_dest:
        t.dest, t.confidence, t.columns = None, "none", [ColumnMapping(source=c) for c in m.source_columns[source]]
    if dest is not None and dest != t.dest:
        t.dest, t.confidence = dest, "manual"
        t.columns = [ColumnMapping(source=c) for c in m.source_columns[source]]
        if m.destination_schema_exists:
            by = {match_key(c): c for c in m.dest_columns[dest]}
            for c in t.columns:
                hit = by.get(match_key(c.source))
                if hit:
                    c.dest, c.confidence = hit, "exact"
    for scol, dcol in (columns or {}).items():
        c = next((x for x in t.columns if x.source == scol), None)
        if c is None:
            raise ValueError(f"unknown source column '{scol}'")
        if dcol is not None and m.destination_schema_exists and dcol not in m.dest_columns.get(t.dest or "", {}):
            raise ValueError(f"destination column '{dcol}' does not exist in '{t.dest}'")
        c.dest, c.confidence = dcol, ("manual" if dcol else "none")
    if t.dest and m.destination_schema_exists:
        for c in t.columns:
            if c.dest:
                c.type_level, c.issues = type_check(m.source_columns[source][c.source]["type"],
                                                    m.source_columns[source][c.source]["nullable"],
                                                    m.dest_columns[t.dest][c.dest])
            else:
                c.type_level, c.issues = "", ["no destination column"]
        fed = {c.dest for c in t.columns if c.dest}
        t.dest_required_unmapped = _unfillable(m.dest_columns[t.dest], fed)
    if status:
        if status == "approved" and not t.dest:
            raise ValueError("cannot approve a table that has no destination")
        t.status = status
    elif t.dest and t.status == "unmapped":
        t.status = "proposed"
    return t


BULK_ACTIONS = ("approve", "exclude", "include")


def apply_bulk(m: PgMapping, sources: list[str], action: str) -> dict:
    """Approve / exclude / include (undo exclude) many tables at once. Unfit rows are skipped with a reason, not failed."""
    if action not in BULK_ACTIONS:
        raise ValueError(f"action must be one of {', '.join(BULK_ACTIONS)}")
    by = {t.source: t for t in m.tables}
    applied, skipped = 0, []
    for s in dict.fromkeys(sources):
        t = by.get(s)
        if t is None:
            skipped.append({"source": s, "reason": "unknown table"})
        elif action == "approve" and not t.dest:
            skipped.append({"source": s, "reason": "no destination"})
        elif action == "approve" and t.status == "excluded":
            skipped.append({"source": s, "reason": "excluded: include it first"})
        elif action == "include" and t.status != "excluded":
            skipped.append({"source": s, "reason": "not excluded"})
        else:
            t.status = {"approve": "approved", "exclude": "excluded"}.get(action) or ("proposed" if t.dest else "unmapped")
            applied += 1
    return {"applied": applied, "skipped": skipped}


def approve_where(m: PgMapping, confidences: set[str]) -> int:
    """Bulk-approve proposed tables with the given confidence and no lossy/incompatible/unmapped columns."""
    n = 0
    for t in m.tables:
        if t.status == "proposed" and t.confidence in confidences and not t.dest_required_unmapped and all(
            c.dest and c.type_level in ("exact", "compatible", "") for c in t.columns
        ):
            t.status, n = "approved", n + 1
    return n


# ── seeding from legacy-key evidence ───────────────────────────────────────
# Each pair: the destination table has a legacy_* column holding the old key, and the source table has that key
# column (source key column -> dest legacy column). Taken from the supplied schemas; checked again at run time.
LEGACY_SEED: list[dict[str, str]] = [
    {"source": "dbo.Company", "dest": "client", "source_key": "UidCompany", "dest_key": "legacy_uid_company"},
    {"source": "dbo.ProfessionalLicenseAgency", "dest": "license_agency", "source_key": "uidProAgency", "dest_key": "legacy_agency_id"},
    {"source": "dbo.NSC_School_TBL", "dest": "nsc_school", "source_key": "uidNSC_School_TBL", "dest_key": "legacy_db_uid"},
    {"source": "dbo.ddLineItem", "dest": "line_item", "source_key": "UidDDLineItem", "dest_key": "legacy_was_uid"},
    {"source": "dbo.CountyInfo", "dest": "us_county_profile", "source_key": "uidCounty", "dest_key": "legacy_uid"},
    {"source": "dbo.CountyWebSiteInfo", "dest": "us_county_website", "source_key": "uidWeb", "dest_key": "legacy_uid"},
    {"source": "dbo.CourtBankruptcy", "dest": "us_court_bankruptcy", "source_key": "uidBankruptcy", "dest_key": "legacy_uid"},
    {"source": "dbo.CourtCivilCriminal", "dest": "us_court_civil_criminal", "source_key": "uidCourtCivCrim", "dest_key": "legacy_uid"},
]


def seed_legacy(m: PgMapping, pairs: list[dict[str, str]] | None = None) -> list[dict]:
    """Propose (never approve) the pairs whose key columns both exist. Human decisions are left alone."""
    out = []
    for p in pairs or LEGACY_SEED:
        src, dst = p["source"], p["dest"]
        t = next((x for x in m.tables if x.source == src), None)
        why = None
        if t is None or dst not in m.dest_columns:
            why = "source or destination table not found"
        elif p["source_key"] not in m.source_columns[src] or p["dest_key"] not in m.dest_columns[dst]:
            why = "key column not found on one side"
        elif t.status in ("approved", "excluded"):
            why = f"already {t.status}"
        elif t.dest == dst and t.confidence in ("exact", "manual", "legacy"):
            why = "already mapped"
        if why:
            out.append({**p, "applied": False, "reason": why})
            continue
        apply_edit(m, src, dest=dst)
        t.confidence = "legacy"
        t.reason = f"matched on legacy key {p['source_key']} -> {p['dest_key']}"
        apply_edit(m, src, columns={p["source_key"]: p["dest_key"]})  # the old key lands in the legacy_* column
        for c in t.columns:
            if c.source == p["source_key"]:
                c.confidence = "legacy"
        out.append({**p, "applied": True, "reason": t.reason})
    return out


# ── crosswalk CSV: export suggestions, import human decisions ──────────────

CROSSWALK_FIELDS = ["source_table", "columns", "has_pk", "backup_like", "current_dest", "match", "status",
                    "suggestions", "dest_table", "decision", "notes"]


def _suggest(m: PgMapping, src: str, limit: int = 3) -> list[str]:
    """Top destination tables by name similarity plus shared column names. A hint for a human, never applied."""
    sk = match_key(src)
    scols = {match_key(c) for c in m.source_columns[src]}
    scored = []
    for d, dcols in m.dest_columns.items():
        name = difflib.SequenceMatcher(None, sk, match_key(d)).ratio()
        shared = len(scols & {match_key(c) for c in dcols}) / max(len(scols), 1)
        scored.append((0.6 * name + 0.4 * shared, d))
    return [f"{d} ({round(sc, 2)})" for sc, d in sorted(scored, reverse=True)[:limit] if sc >= 0.35]


def export_crosswalk(m: PgMapping) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, CROSSWALK_FIELDS)
    w.writeheader()
    for t in m.tables:
        w.writerow({
            "source_table": t.source, "columns": len(t.columns), "has_pk": "yes" if t.source_has_pk else "NO",
            "backup_like": "yes" if t.looks_like_backup else "", "current_dest": t.dest or "", "match": t.confidence,
            "status": t.status, "suggestions": "; ".join(_suggest(m, t.source)) if not t.dest else "",
            "dest_table": "", "decision": "", "notes": "",
        })
    return buf.getvalue()


def import_crosswalk(m: PgMapping, text: str) -> list[dict]:
    """decision = approve (needs dest_table, or an existing proposal) | exclude | include. Blank rows are ignored."""
    out = []
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        src, dest, decision = (row.get("source_table") or "").strip(), (row.get("dest_table") or "").strip(), (row.get("decision") or "").strip().lower()
        if not src or not (dest or decision):
            continue
        try:
            if decision == "exclude":
                apply_edit(m, src, status="excluded")
            elif decision == "include":
                apply_edit(m, src, status="proposed")
            elif decision in ("approve", "") or dest:
                apply_edit(m, src, dest=dest or None, status="approved" if decision == "approve" else None)
            else:
                raise ValueError(f"unknown decision '{decision}' (use approve, exclude or include)")
            out.append({"source": src, "ok": True, "detail": decision or "mapped"})
        except ValueError as exc:
            out.append({"source": src, "ok": False, "detail": str(exc)})
    return out
