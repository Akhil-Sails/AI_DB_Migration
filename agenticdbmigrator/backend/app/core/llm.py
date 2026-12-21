"""LLM instantiation and prompt construction — the only file allowed to touch LLM clients.

Per architecture.md: every LLM call must go through `get_llm()`, and prompts sent to
the LLM must be built from `PipelineMetadata` only — never raw row data, column
defaults, or credentials.

Supported providers (configurable via Settings → LLM Configuration):
  - groq      → ChatGroq    (default model: llama-3.1-8b-instant)
  - openai    → ChatOpenAI  (default model: gpt-4o-mini)
  - anthropic → ChatAnthropic (default model: claude-haiku-4-5-20251001)
  - llama_cpp → local llama-server, OpenAI-compatible (default model: qwen3-4b)
  - vertex_ai → ChatVertexAI, GCP (default model: gemini-2.0-flash-001)
"""

import json
from pathlib import Path
from typing import Any

from app.services import connection_config


def _append_no_think(prompt_input: Any) -> Any:
    """Append Qwen3's `/no_think` chat-template directive.

    Local reasoning-tuned models (Qwen3 in particular) default to emitting a
    hidden <think>...</think> block before the answer. Verified against this
    project's actual AGGREGATE_DISCOVERY/CODE_INSIGHT prompts against
    Qwen3-4B: without it, responses take ~5x longer and can come back empty
    (the model exhausts its token budget mid-reasoning); with it, every trial
    returned parseable JSON at normal latency. Only relevant to the
    "llama_cpp" provider — cloud providers never see this.
    """
    if isinstance(prompt_input, str):
        return f"{prompt_input}\n/no_think"
    if isinstance(prompt_input, list) and prompt_input:
        messages = list(prompt_input)
        last = messages[-1]
        messages[-1] = last.model_copy(update={"content": f"{last.content}\n/no_think"})
        return messages
    return prompt_input


class _LocalChatModel:
    """Delegates to ChatOpenAI for a local llama.cpp server (OpenAI-compatible API).

    Only implements `ainvoke`/`astream` — the only two methods any caller in this
    codebase invokes on an LLM client (see app/services/*_pipeline.py and
    app/api/routes/copilot.py). Every call is routed through `_append_no_think`.
    """

    def __init__(self, **kwargs: Any) -> None:
        from langchain_openai import ChatOpenAI
        self._inner = ChatOpenAI(**kwargs)

    async def ainvoke(self, input: Any, *args: Any, **kwargs: Any) -> Any:
        return await self._inner.ainvoke(_append_no_think(input), *args, **kwargs)

    async def astream(self, input: Any, *args: Any, **kwargs: Any):
        async for chunk in self._inner.astream(_append_no_think(input), *args, **kwargs):
            yield chunk


def get_llm() -> Any:
    """Return the configured LLM client.

    Provider is selected via the Settings page (stored in runtime_config.json).
    Raises ValueError with an actionable message if the provider or API key is invalid.
    """
    config = connection_config.get_llm_config()

    if config.provider == "llama_cpp":
        if not config.base_url:
            raise ValueError(
                "No base URL configured for the local llama.cpp provider. "
                "Go to Settings → LLM Configuration and enter your llama-server "
                "URL (e.g. http://host.docker.internal:8080/v1)."
            )
        return _LocalChatModel(
            api_key=config.api_key or "not-needed",
            base_url=config.base_url,
            model=config.model or "qwen3-4b",
        )

    if config.provider == "vertex_ai":
        if not config.credentials_path:
            raise ValueError(
                "No credentials file configured for Vertex AI. "
                "Go to Settings → LLM Configuration and enter the path to your "
                "GCP service account JSON key (drop the file into the "
                ".agenticdbmigrator directory, which is already mounted into "
                "the backend container)."
            )
        creds_file = Path(config.credentials_path)
        if not creds_file.is_file():
            raise ValueError(
                f"Vertex AI credentials file not found: '{config.credentials_path}'. "
                "Make sure the file exists inside the backend container."
            )
        if not config.gcp_project:
            raise ValueError(
                "No GCP project configured for Vertex AI. "
                "Go to Settings → LLM Configuration and enter your GCP project ID."
            )
        from google.oauth2 import service_account
        from langchain_google_vertexai import ChatVertexAI

        credentials = service_account.Credentials.from_service_account_file(str(creds_file))
        return ChatVertexAI(
            model=config.model or "gemini-2.0-flash-001",
            project=config.gcp_project,
            location=config.gcp_location or "us-central1",
            credentials=credentials,
        )

    if not config.api_key:
        raise ValueError(
            f"No API key configured for LLM provider '{config.provider}'. "
            "Go to Settings → LLM Configuration and enter your API key."
        )

    if config.provider == "groq":
        from langchain_groq import ChatGroq
        return ChatGroq(
            api_key=config.api_key,
            model=config.model or "llama-3.1-8b-instant",
        )

    if config.provider == "openai":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            api_key=config.api_key,
            model=config.model or "gpt-4o-mini",
            # Any OpenAI-compatible endpoint (e.g. Gemini's) works when a base URL is set.
            base_url=config.base_url or None,
        )

    if config.provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(
            api_key=config.api_key,
            model=config.model or "claude-haiku-4-5-20251001",
        )

    raise ValueError(
        f"Unknown LLM provider '{config.provider}'. "
        "Go to Settings → LLM Configuration and select Groq, OpenAI, Anthropic, "
        "a local llama.cpp server, or Vertex AI."
    )


def build_aggregate_discovery_prompt(
    aggregate_candidates: list[dict],
    tech_lead_notes: list[dict],
    schema_metadata: dict | None = None,
    ownership_hints: list | None = None,
) -> str:
    """Build the AGGREGATE_DISCOVERY prompt — intentionally small (~2-3 KB).

    Sends table names + FK edge direction per cluster so the LLM can determine
    which table is the true aggregate root (referenced by others) vs. owned child
    (holds the FK). No column types, nullable flags, or raw row data.

    `aggregate_candidates` comes from AggregateTopologyService.compute_aggregate_candidates().
    `schema_metadata` is used to extract FK edges between candidate tables.
    """
    notes_section = (
        "\n".join(f"- {n}" for n in tech_lead_notes) if tech_lead_notes else "(none)"
    )

    slim_candidates = [
        {
            "proposed_aggregate_root": c["aggregate_root"],
            "owned_tables": c["owned_tables"],
            "cluster_id": c["cluster_id"],
            # Tables in owned_tables that are reference/lookup data (not true owned children)
            # are flagged so the LLM knows they're embedded by convention, not by PK ownership.
            "reference_tables": c.get("reference_tables", []),
            # Self-referential FK columns (Fix D) — scalar reference ids, keep as-is.
            "self_referential_fks": [
                f["column"] for f in c.get("self_referential_fks", [])
            ],
        }
        for c in aggregate_candidates
        if not c.get("skip") and not c.get("shared_reference")
    ]

    # Shared reference tables (Fix C) — referenced by multiple roots, embedded by value
    # into each. They are NOT independent aggregates and must NOT be made roots.
    shared_section = ""
    shared = [c for c in aggregate_candidates if c.get("shared_reference")]
    if shared:
        shared_lines = [
            f"  {c['aggregate_root']} → embedded into: {', '.join(c.get('referenced_by', []))}"
            for c in sorted(shared, key=lambda x: x["aggregate_root"])
        ]
        shared_section = (
            "## Shared Reference Tables (do NOT make these roots)\n"
            + "\n".join(shared_lines)
            + "\n\nThese lookup tables are referenced by several aggregates. They are "
            "denormalised by value into every referencing entity, not owned by any one "
            "of them. Do not return them as aggregate roots and do not list them in any "
            "owned_tables.\n\n"
        )

    # Self-referential FK columns across the candidates (Fix D).
    self_ref_pairs = [
        (c["aggregate_root"], f["column"])
        for c in aggregate_candidates
        for f in c.get("self_referential_fks", [])
    ]
    self_ref_section = ""
    if self_ref_pairs:
        self_ref_section = (
            "## Self-Referential FK Columns (keep as scalar ids)\n"
            + "\n".join(f"  {tbl}.{col} → {tbl}" for tbl, col in sorted(self_ref_pairs))
            + "\n\nThese columns reference their own table (a hierarchy or cross-row link). "
            "Keep them as scalar id fields — never treat them as ownership or nest the "
            "table inside itself.\n\n"
        )

    # Collect all table names across all candidates
    all_tables: set[str] = set()
    for c in aggregate_candidates:
        all_tables.add(c["aggregate_root"])
        all_tables.update(c.get("owned_tables", []))

    # Extract FK edges between candidate tables to give the LLM direction information
    fk_edges: list[dict] = []
    if schema_metadata:
        tables_by_name = {t["name"]: t for t in schema_metadata.get("tables", [])}
        for tbl_name in sorted(all_tables):
            tbl = tables_by_name.get(tbl_name)
            if not tbl:
                continue
            for col in tbl.get("columns", []):
                ref = col.get("references_table")
                if col.get("is_foreign_key") and ref and ref in all_tables:
                    fk_edges.append({
                        "from_table": tbl_name,
                        "fk_column": col["name"],
                        "to_table": ref,
                    })

    fk_section = ""
    if fk_edges:
        fk_section = (
            "## FK Relationships Between These Tables\n"
            f"{json.dumps(fk_edges, indent=2)}\n\n"
            "**Direction rule**: `from_table.fk_column → to_table` means `from_table` DEPENDS ON "
            "`to_table`. Therefore `to_table` is the aggregate ROOT (it can exist independently "
            "and others reference it), while `from_table` is the OWNED/CHILD table (it holds the "
            "reference and cannot meaningfully exist without the root).\n"
            "Example: DrugInventory.DrugID → Drugs means Drugs is the root; DrugInventory should "
            "be in Drugs' owned_tables — NOT returned as its own separate aggregate.\n\n"
        )

    hints_section = ""
    if ownership_hints:
        lines = [
            f"  {h['parent_table']} → {h['child_table']} "
            f"({h['cardinality']}, depth={h['depth']})  [{h['source']}]"
            for h in ownership_hints
        ]
        hints_section = (
            "## Application Code Ownership Evidence (from LINQ .Include() chains)\n"
            + "\n".join(lines)
            + "\n\nThese hints indicate how the application code nests these entities. "
            "Use them as corroborating evidence when assigning owned_tables.\n\n"
        )

    return (
        "You are a database migration assistant. Validate and name Elasticsearch aggregates.\n\n"
        "The system analyzed FK/PK ownership patterns and proposes these aggregate groupings:\n\n"
        f"{json.dumps(slim_candidates, indent=2)}\n\n"
        f"{fk_section}"
        f"{shared_section}"
        f"{self_ref_section}"
        f"{hints_section}"
        "## Tech Lead Notes\n"
        f"{notes_section}\n\n"
        "## Instructions\n"
        "For each proposed aggregate:\n"
        "1. Confirm the aggregate root is the correct owning entity — the table that CAN EXIST "
        "INDEPENDENTLY and that OTHERS REFERENCE via FK. Use the FK relationships above: if "
        "`from_table → to_table`, then `to_table` is the root and `from_table` is an owned "
        "child. NEVER make the FK-holding table the root if the referenced table is in the same "
        "cluster — that inverts the ownership.\n"
        "   `reference_tables` lists tables embedded in `owned_tables` by naming/row-count "
        "convention (e.g. Address, ProductCategory, ProductModel) — they are descriptive data "
        "nested under the root, not independent aggregates. Accept the grouping as-is unless you "
        "have a clear domain reason to override it.\n"
        "2. If candidates in the same cluster_id should be ONE aggregate (because one references "
        "the other via FK), consolidate: keep only the referenced table as root and list the "
        "referencing table in its owned_tables. Do NOT return both as separate roots.\n"
        "3. Provide a short snake_case `index_name` (no schema prefix, no 'migration_' prefix). "
        "Examples: 'patient', 'drugs', 'sales_order'.\n"
        "4. If a proposed grouping looks wrong (e.g., two truly independent entities with no FK "
        "between them were grouped), return them as separate objects.\n"
        "5. Set `skip: true` for pure lookup/reference tables that should not become their own "
        "index (e.g., a table with <50 rows named ProductType or AddressType).\n\n"
        "Respond with a JSON array — one object per aggregate root:\n"
        '[{"aggregate_root": "<exact table name>", "owned_tables": ["<table>", ...], '
        '"index_name": "<snake_case>", "reasoning": "<one sentence>", "skip": false}]'
    )


def parse_aggregate_discovery_response(content: Any) -> list[dict]:
    """Parse the LLM's aggregate discovery JSON response.

    Tolerates markdown code fences and single-object responses.
    Raises ValueError on unrecoverable parse failure.
    """
    if isinstance(content, list):
        # Extract text from LangChain message blocks (e.g. Vertex AI list format)
        parts = []
        for part in content:
            if isinstance(part, dict) and 'text' in part:
                parts.append(part['text'])
            elif isinstance(part, str):
                parts.append(part)
        text = "".join(parts).strip()
    else:
        text = (content or "").strip()

    if not text:
        raise ValueError(
            "LLM returned an empty response for aggregate discovery. "
            "Try again or switch to a different model in Settings → LLM Configuration."
        )

    if text.startswith("```"):
        lines = text.splitlines()
        inner = []
        skip_first = True
        for line in lines:
            if skip_first:
                skip_first = False
                continue
            if line.strip() == "```":
                break
            inner.append(line)
        text = "\n".join(inner).strip()

    _decoder = json.JSONDecoder()

    # First try parsing the whole text (handles clean JSON responses)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            parsed = [parsed]
        return parsed
    except json.JSONDecodeError:
        pass

    # Use raw_decode to find the first well-formed JSON value starting from the
    # first '[' or '{'. This correctly handles prose before/after the JSON block
    # (greedy regex fails when the LLM appends explanation after the closing ']').
    for start_char in ("[", "{"):
        pos = text.find(start_char)
        if pos == -1:
            continue
        try:
            parsed, _ = _decoder.raw_decode(text, pos)
            if isinstance(parsed, dict):
                parsed = [parsed]
            return parsed
        except json.JSONDecodeError:
            continue

    raise ValueError(
        f"Aggregate discovery: LLM response could not be parsed as JSON. "
        f"Preview: {text[:300]!r}. "
        "Try switching to a different model in Settings → LLM Configuration."
    )


# ── CODE_INSIGHT batching constant ─────────────────────────────────────────
# We process stored procedures and functions in batches to avoid LLM context limits.
# (Configurable via ENV or defaults here)
_CODE_INSIGHT_BATCH_SIZE = 5


def _batch_payloads(payloads: list, batch_size: int = _CODE_INSIGHT_BATCH_SIZE) -> list[list]:
    """Index-based batching — no cluster awareness needed for CODE_INSIGHT."""
    return [payloads[i:i + batch_size] for i in range(0, len(payloads), batch_size)]


def build_code_insight_prompt(payloads: list) -> str:
    """Build the CODE_INSIGHT LLM prompt from pre-parsed StructuredPayload objects.

    Input: list of StructuredPayload — table names, join columns, filter patterns, age.
    NO raw SQL text. NO credentials. NO business logic. NO source code.
    """
    import dataclasses

    slim = []
    for p in payloads:
        d = dataclasses.asdict(p)
        # Remove source_name to avoid leaking file paths to LLM
        d.pop("source_name", None)
        # Story 11.1: JoinSignal carries display-only fields for the Tech Lead UI
        # (raw SQL ON-clause text, source object name, line number). These must NEVER
        # reach the LLM — strip them to preserve the CODE_INSIGHT privacy contract
        # (no raw SQL, no source paths). Structural fields (tables, columns) are kept.
        for j in d.get("joins", []):
            j.pop("raw_clause", None)
            j.pop("source_object", None)
            j.pop("line_no", None)
        slim.append(d)

    return (
        "You are a database migration assistant analysing structural patterns from "
        "application source code.\n\n"
        "The following pre-parsed payloads describe JOIN patterns, filter patterns, "
        "and access frequency extracted from stored procedures and application code. "
        "NO raw source text is included.\n\n"
        "## Structured Payloads\n"
        f"{json.dumps(slim, indent=2)}\n\n"
        "## Instructions\n"
        "1. Identify implied FK relationships from the join signals. For each unique "
        "(from_table, to_table) pair seen across payloads:\n"
        "   - Validate the cardinality hint (TOP 1 hint → one_to_one; no limit → one_to_many)\n"
        "   - Note any conflict where the same edge appears with different cardinality\n"
        "   - Omit pairs that are obviously aliases of the same table\n"
        "2. Flag any structurally inconsistent patterns\n"
        "3. Return ONLY table names and column names from the input — do not invent names\n\n"
        "Respond with a JSON array — one object per unique implied FK pair:\n"
        '[{"from_table": "<table>", "to_table": "<table>", "join_col": "<col or null>", '
        '"cardinality": "one_to_one|one_to_many", '
        '"confidence_note": "<short string>", "conflict": false}]'
    )


def parse_code_insight_response(content: Any) -> list[dict]:
    """Parse the LLM's CODE_INSIGHT JSON response into list[ImpliedFKResult].

    Tolerates markdown fences and single-object responses.
    Returns empty list on unrecoverable failure (non-fatal — scoring engine
    will produce zero results for this batch).
    """
    if isinstance(content, list):
        # Extract text from LangChain message blocks
        parts = []
        for part in content:
            if isinstance(part, dict) and 'text' in part:
                parts.append(part['text'])
            elif isinstance(part, str):
                parts.append(part)
        text = "".join(parts).strip()
    else:
        text = (content or "").strip()

    if not text:
        return []

    if text.startswith("```"):
        lines = text.splitlines()
        inner = []
        skip_first = True
        for line in lines:
            if skip_first:
                skip_first = False
                continue
            if line.strip() == "```":
                break
            inner.append(line)
        text = "\n".join(inner).strip()

    _decoder = json.JSONDecoder()

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            parsed = [parsed]
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        pass

    for start_char in ("[", "{"):
        pos = text.find(start_char)
        if pos == -1:
            continue
        try:
            parsed, _ = _decoder.raw_decode(text, pos)
            if isinstance(parsed, dict):
                parsed = [parsed]
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            continue

    return []


def build_cluster_prompt(cluster_metadata: dict, tech_lead_notes: list[dict]) -> str:
    """Build the PROPOSE prompt for a single FK-connected table cluster.

    `cluster_metadata` is a `{"tables": [TableMetadata.model_dump(), ...]}`-shaped
    dict for one cluster only — never the full schema. Only schema-shape fields
    (table/column names, types, nullable, PK/FK flags, row counts) are included;
    column default values, raw row data, and credentials must never appear here.
    """
    notes_section = (
        "\n".join(f"- {note}" for note in tech_lead_notes) if tech_lead_notes else "(none)"
    )

    return (
        "You are a database migration assistant. Propose Elasticsearch index mappings "
        "for the following cluster of related SQL Server tables.\n\n"
        "## Tables\n"
        f"{json.dumps(cluster_metadata, indent=2, default=str)}\n\n"
        "## Tech Lead Notes (from CLARIFY stage)\n"
        f"{notes_section}\n\n"
        "## Instructions\n"
        "### Step 1 — Identify logical entities\n"
        "Group these tables into LOGICAL ENTITIES. A logical entity is a table that has its own "
        "business identity and becomes ONE Elasticsearch index. Return one JSON object per "
        "logical entity — NOT one object per table.\n\n"
        "### Step 2 — Distinguish ownership FKs from cross-entity reference FKs\n"
        "Determine which FK relationships are OWNERSHIP vs CROSS-ENTITY REFERENCE:\n"
        "- OWNERSHIP → embed the child as a nested property inside the parent mapping.\n"
        "  Signals: child's PK includes the parent FK column (composite PK), or the child has no "
        "meaning without its parent (e.g., OrderDetail belongs to OrderHeader).\n"
        "- CROSS-ENTITY REFERENCE → the child is its OWN logical entity; do NOT embed it.\n"
        "  Signals: child has its own auto-increment PK and its own lifecycle independent of the "
        "referenced table (e.g., SalesOrderHeader.CustomerID references Customer, but SalesOrderHeader "
        "is NOT part of Customer — it is a separate entity with its own Elasticsearch index).\n\n"
        "### Step 3 — Build the mapping for each logical entity\n"
        "- Root table columns → top-level `properties`.\n"
        "- OWNED child tables → embed using these heuristics:\n"
        "  - Pure join / one-to-one: embed as flat sub-object (\"type\": \"object\")\n"
        "  - One-to-few (avg row_count <= 10 per parent): \"type\": \"nested\"\n"
        "  - One-to-many (avg row_count > 10 per parent): \"type\": \"nested\", note cardinality\n"
        "  - Many-to-many bridge table: embed bridge columns as nested array, explain strategy\n"
        "- Tables that only REFERENCE this entity (cross-entity) are separate logical entities "
        "and get their own object in the response array.\n\n"
        "### Output rules\n"
        "- `source_table`: exact table name from ## Tables (e.g. \"SalesLT.Customer\").\n"
        "- `index_name`: short lowercase snake_case ES index label "
        "(e.g. 'customer', 'product', 'sales_order'). No schema prefix, no 'migration_' prefix.\n"
        "- `mapping`: {\"properties\": {...}} ONLY — no outer \"mappings\" wrapper, no \"settings\".\n"
        "- `reasoning`: explain which tables are embedded vs kept separate and why.\n"
        "- `confidence`: 'high' | 'medium' | 'low'.\n\n"
        "Respond with a JSON array (one object per logical entity, NOT one per table):\n"
        '[{"source_table": "<root table>", "index_name": "<short name>", '
        '"mapping": {"properties": {...}}, "reasoning": "<string>", '
        '"confidence": "<high|medium|low>"}]'
    )
