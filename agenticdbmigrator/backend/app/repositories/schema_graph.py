"""Schema Knowledge Graph repository — the ONLY file that runs Cypher against Neo4j.

Persistent graph shape:

    (:Table {session_id, name, row_count_estimate, community_id, extracted_at})
    (:Column {session_id, table_name, name, data_type, nullable, is_primary_key})
    (:Table)-[:HAS_COLUMN]->(:Column)
    (:Table)-[:REFERENCES {via_column, cardinality, source}]->(:Table)
        # source: "fk_constraint" | "developer_confirmed"
"""
from __future__ import annotations

from datetime import datetime
import logging
from typing import TYPE_CHECKING, Any

from app.models.schemas import ColumnMetadata, PipelineMetadata, TableMetadata

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from neo4j import AsyncDriver


class SchemaGraphRepository:
    def __init__(self, driver: "AsyncDriver") -> None:
        self.driver = driver

    async def setup_constraints(self) -> None:
        """Create uniqueness constraints. Idempotent."""
        await self.driver.execute_query(
            "CREATE CONSTRAINT table_session_name IF NOT EXISTS "
            "FOR (t:Table) REQUIRE (t.session_id, t.name) IS UNIQUE"
        )
        # Without this constraint the MERGE in write_schema_graph does a full Column
        # scan on every row — O(n²) for large schemas (580 tables ≈ 3 min write time).
        await self.driver.execute_query(
            "CREATE CONSTRAINT column_session_table_name IF NOT EXISTS "
            "FOR (c:Column) REQUIRE (c.session_id, c.table_name, c.name) IS UNIQUE"
        )

    async def write_schema_graph(self, metadata: PipelineMetadata) -> None:
        """Replace the session's schema graph with Table/Column/REFERENCES from metadata."""
        await self.delete_session_graph(metadata.session_id)

        extracted_at = metadata.extracted_at.isoformat()
        tables = [
            {"name": t.name, "row_count_estimate": t.estimated_row_count}
            for t in metadata.tables
        ]
        await self.driver.execute_query(
            "UNWIND $tables AS table "
            "MERGE (t:Table {session_id: $session_id, name: table.name}) "
            "SET t.row_count_estimate = table.row_count_estimate, t.extracted_at = $extracted_at",
            tables=tables,
            session_id=metadata.session_id,
            extracted_at=extracted_at,
        )

        columns = [
            {
                "table_name": t.name,
                "name": c.name,
                "data_type": c.data_type,
                "nullable": c.nullable,
                "is_primary_key": c.is_primary_key,
            }
            for t in metadata.tables
            for c in t.columns
        ]
        if columns:
            await self.driver.execute_query(
                "UNWIND $columns AS col "
                "MATCH (t:Table {session_id: $session_id, name: col.table_name}) "
                "MERGE (c:Column {session_id: $session_id, table_name: col.table_name, name: col.name}) "
                "SET c.data_type = col.data_type, c.nullable = col.nullable, "
                "c.is_primary_key = col.is_primary_key "
                "MERGE (t)-[:HAS_COLUMN]->(c)",
                columns=columns,
                session_id=metadata.session_id,
            )

        edges = [
            {
                "from_table": t.name,
                "to_table": c.references_table,
                "via_column": c.name,
                "cardinality": "one_to_many",
            }
            for t in metadata.tables
            for c in t.columns
            if c.is_foreign_key and c.references_table
        ]
        if edges:
            await self.driver.execute_query(
                "UNWIND $edges AS edge "
                "MATCH (a:Table {session_id: $session_id, name: edge.from_table}) "
                "MATCH (b:Table {session_id: $session_id, name: edge.to_table}) "
                "MERGE (a)-[r:REFERENCES {via_column: edge.via_column}]->(b) "
                "SET r.cardinality = edge.cardinality, r.source = 'fk_constraint'",
                edges=edges,
                session_id=metadata.session_id,
            )

    async def add_confirmed_relationship(
        self,
        session_id: str,
        from_table: str,
        to_table: str,
        via_column: str,
        cardinality: str = "one_to_many",
    ) -> None:
        """MERGE a REFERENCES {source: "developer_confirmed"} edge between two tables."""
        await self.driver.execute_query(
            "MATCH (a:Table {session_id: $session_id, name: $from_table}) "
            "MATCH (b:Table {session_id: $session_id, name: $to_table}) "
            "MERGE (a)-[r:REFERENCES {via_column: $via_column}]->(b) "
            "SET r.cardinality = $cardinality, r.source = 'developer_confirmed'",
            session_id=session_id,
            from_table=from_table,
            to_table=to_table,
            via_column=via_column,
            cardinality=cardinality,
        )

    async def get_relationships_for_diagram(self, session_id: str) -> dict[str, Any]:
        """Return tables and REFERENCES edges for the ER diagram."""
        tables_result = await self.driver.execute_query(
            "MATCH (t:Table {session_id: $session_id}) "
            "RETURN t.name AS name, t.row_count_estimate AS row_count_estimate",
            session_id=session_id,
        )
        edges_result = await self.driver.execute_query(
            "MATCH (a:Table {session_id: $session_id})-[r:REFERENCES]->(b:Table {session_id: $session_id}) "
            "RETURN a.name AS source, b.name AS target, r.via_column AS via_column, "
            "r.cardinality AS cardinality, r.source AS relationship_source",
            session_id=session_id,
        )

        return {
            "tables": [record.data() for record in tables_result.records],
            "edges": [record.data() for record in edges_result.records],
        }

    async def get_schema_metadata(self, session_id: str) -> PipelineMetadata | None:
        """Reconstruct PipelineMetadata from the Neo4j schema graph; None if no tables exist."""
        tables_result = await self.driver.execute_query(
            "MATCH (t:Table {session_id: $session_id}) "
            "RETURN t.name AS name, t.row_count_estimate AS row_count_estimate, "
            "t.extracted_at AS extracted_at",
            session_id=session_id,
        )
        table_rows = [record.data() for record in tables_result.records]
        if not table_rows:
            return None

        columns_result = await self.driver.execute_query(
            "MATCH (t:Table {session_id: $session_id})-[:HAS_COLUMN]->(c:Column) "
            "RETURN c.table_name AS table_name, c.name AS name, c.data_type AS data_type, "
            "c.nullable AS nullable, c.is_primary_key AS is_primary_key",
            session_id=session_id,
        )
        column_rows = [record.data() for record in columns_result.records]

        edges_result = await self.driver.execute_query(
            "MATCH (a:Table {session_id: $session_id})-[r:REFERENCES]->(b:Table {session_id: $session_id}) "
            "RETURN a.name AS source, b.name AS target, r.via_column AS via_column, "
            "r.cardinality AS cardinality, r.source AS relationship_source",
            session_id=session_id,
        )
        edge_rows = [record.data() for record in edges_result.records]
        fk_lookup = {
            (e["source"], e["via_column"]): e["target"]
            for e in edge_rows
            if e.get("relationship_source") == "fk_constraint"
        }
        confirmed_relationships = [
            e for e in edge_rows if e.get("relationship_source") == "developer_confirmed"
        ]

        columns_by_table: dict[str, list[ColumnMetadata]] = {}
        for row in column_rows:
            target = fk_lookup.get((row["table_name"], row["name"]))
            columns_by_table.setdefault(row["table_name"], []).append(
                ColumnMetadata(
                    name=row["name"],
                    data_type=row["data_type"],
                    nullable=row["nullable"],
                    is_primary_key=row["is_primary_key"],
                    is_foreign_key=target is not None,
                    references_table=target,
                    references_column="id" if target else None,
                )
            )

        extracted_at_values = [r["extracted_at"] for r in table_rows if r.get("extracted_at")]
        extracted_at = (
            datetime.fromisoformat(extracted_at_values[0])
            if extracted_at_values
            else datetime.now()
        )

        tables = [
            TableMetadata(
                name=row["name"],
                estimated_row_count=row["row_count_estimate"] or 0,
                columns=columns_by_table.get(row["name"], []),
                indexes=[],
            )
            for row in table_rows
        ]

        return PipelineMetadata(
            session_id=session_id,
            tables=tables,
            developer_confirmed_relationships=confirmed_relationships,
            extracted_at=extracted_at,
        )

    async def delete_session_graph(self, session_id: str) -> None:
        """Clear the session's schema graph before rewriting (re-ANALYZE or config change)."""
        # Delete Column nodes first using the indexed label so Neo4j doesn't scan every node.
        await self.driver.execute_query(
            "MATCH (c:Column {session_id: $session_id}) DETACH DELETE c",
            session_id=session_id,
        )
        await self.driver.execute_query(
            "MATCH (t:Table {session_id: $session_id}) DETACH DELETE t",
            session_id=session_id,
        )

    async def get_columns(self, session_id: str, table_name: str) -> list[dict[str, Any]]:
        """Return columns for a single table."""
        result = await self.driver.execute_query(
            "MATCH (c:Column {session_id: $session_id, table_name: $table_name}) "
            "RETURN c.name AS name, c.data_type AS data_type, c.nullable AS nullable, c.is_primary_key AS is_primary_key",
            session_id=session_id,
            table_name=table_name,
        )
        return [record.data() for record in result.records]

    async def get_neighbors(self, session_id: str, table_name: str, depth: int = 1) -> list[dict[str, Any]]:
        """Return connected tables (up to depth hops) and the edges between them."""
        # Using variable length path pattern
        result = await self.driver.execute_query(
            "MATCH p=(start:Table {session_id: $session_id, name: $table_name})-[r:REFERENCES*1.." + str(depth) + "]-(other:Table {session_id: $session_id}) "
            "UNWIND relationships(p) AS rel "
            "WITH startnode(rel) AS a, endnode(rel) AS b, rel "
            "RETURN DISTINCT a.name AS source, b.name AS target, rel.via_column AS via_column, "
            "rel.cardinality AS cardinality, rel.source AS relationship_source",
            session_id=session_id,
            table_name=table_name,
        )
        return [record.data() for record in result.records]
