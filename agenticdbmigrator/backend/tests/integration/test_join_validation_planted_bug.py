"""End-to-End Test: The Planted-Bug Gauntlet (Story 11.6).

Verifies the Join Validation pipeline (Story 11.2/11.3) works end-to-end:
1. Mocking SP sources (Planted Bug, Clean, Denormalized).
2. Running CODE_INSIGHT in SP-only mode.
3. Asserting the 3 cases are correctly classified (critical, info, etc).
4. Asserting the gate is blocked.
5. Calling accept_fix and asserting the gate is unblocked.
"""

from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.core.database import get_db
from app.models.schemas import CodeInsightConfig
from app.services import code_insight_pipeline as pipe
from app.services.code_insight.adapters.base import RawSource

_PLANTED_BUG_SP = """
CREATE PROCEDURE usp_get_sales_orders_with_customer_and_products
AS
BEGIN
    SELECT 
        so.SalesOrderID,
        c.FirstName,
        p.Name AS ProductName
    FROM SalesOrderHeader so
    -- PLANTED BUG: Joining CustomerID to AddressID
    INNER JOIN Customer c ON so.CustomerID = c.AddressID
    INNER JOIN SalesOrderDetail sod ON so.SalesOrderID = sod.SalesOrderID
    INNER JOIN Product p ON sod.ProductID = p.ProductID;
END
"""

_CLEAN_JOIN_SP = """
CREATE PROCEDURE usp_clean_join
AS
BEGIN
    SELECT *
    FROM SalesOrderHeader so
    INNER JOIN Customer c ON so.CustomerID = c.CustomerID;
END
"""

_DENORMALIZED_SP = """
CREATE PROCEDURE usp_denormalized_join
AS
BEGIN
    -- Info case: No FK backs this join, but types might match
    SELECT *
    FROM SalesOrderHeader so
    INNER JOIN Address a ON so.ShipToAddressID = a.AddressID;
END
"""

def _mock_collect_sources():
    return [
        RawSource(name="usp_get_sales_orders_with_customer_and_products", source_type="stored_proc", text=_PLANTED_BUG_SP, modified_at=0.0),
        RawSource(name="usp_clean_join", source_type="stored_proc", text=_CLEAN_JOIN_SP, modified_at=0.0),
        RawSource(name="usp_denormalized_join", source_type="stored_proc", text=_DENORMALIZED_SP, modified_at=0.0),
    ]

# MOCK Schema Metadata mimicking AdventureWorksLT
_SCHEMA_METADATA = {
    "tables": [
        {
            "name": "SalesOrderHeader",
            "columns": [
                {"name": "SalesOrderID", "data_type": "int", "is_primary_key": True, "is_foreign_key": False},
                {"name": "CustomerID", "data_type": "int", "is_primary_key": False, "is_foreign_key": True, "references_table": "Customer", "references_column": "CustomerID"},
                {"name": "ShipToAddressID", "data_type": "int", "is_primary_key": False, "is_foreign_key": False},
            ],
        },
        {
            "name": "Customer",
            "columns": [
                {"name": "CustomerID", "data_type": "int", "is_primary_key": True, "is_foreign_key": False},
                {"name": "AddressID", "data_type": "int", "is_primary_key": False, "is_foreign_key": False},
                {"name": "FirstName", "data_type": "varchar", "is_primary_key": False, "is_foreign_key": False},
            ],
        },
        {
            "name": "SalesOrderDetail",
            "columns": [
                {"name": "SalesOrderID", "data_type": "int", "is_primary_key": True, "is_foreign_key": True, "references_table": "SalesOrderHeader", "references_column": "SalesOrderID"},
                {"name": "ProductID", "data_type": "int", "is_primary_key": True, "is_foreign_key": True, "references_table": "Product", "references_column": "ProductID"},
            ],
        },
        {
            "name": "Product",
            "columns": [
                {"name": "ProductID", "data_type": "int", "is_primary_key": True, "is_foreign_key": False},
                {"name": "Name", "data_type": "varchar", "is_primary_key": False, "is_foreign_key": False},
            ],
        },
        {
            "name": "Address",
            "columns": [
                {"name": "AddressID", "data_type": "int", "is_primary_key": True, "is_foreign_key": False},
            ],
        }
    ]
}


class _SessionFactory:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
    def __call__(self) -> "_SessionFactory":
        return self
    async def __aenter__(self) -> AsyncSession:
        return self._session
    async def __aexit__(self, *exc: object) -> bool:
        return False


@pytest.fixture
async def client(db_session: AsyncSession):
    async def _override_get_db():
        yield db_session
    app.dependency_overrides[get_db] = _override_get_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_db, None)


async def test_join_validation_planted_bug_gauntlet(client: AsyncClient, db_session: AsyncSession) -> None:
    session_id = "sess-gauntlet"
    session_factory = _SessionFactory(db_session)

    # 1 & 2. Run CODE_INSIGHT in SP-only mode with mocked sources
    with (
        patch("app.services.code_insight_pipeline.connection_config.get_code_insight_config", lambda: CodeInsightConfig(enabled=True, repo_path="")),
        patch.object(pipe.DotNetAdapter, "collect_sources", side_effect=_mock_collect_sources),
    ):
        result = await pipe.run_code_insight(
            session_id=session_id,
            schema_metadata=_SCHEMA_METADATA,
            sio=AsyncMock(),
            session_factory=session_factory,
            db_engine=object()  # mock engine
        )

    assert not result.skipped

    # Seed an implied relationship for the founding join, storing the WRONG to-side
    # column (AddressID) so we can prove accept_fix rewrites it to the FK-backed target.
    from app.models.db import ImpliedRelationship
    db_session.add(
        ImpliedRelationship(
            session_id=session_id,
            from_table="SalesOrderHeader",
            to_table="Customer",
            join_col="AddressID",
            confidence_tier="HIGH",
            status="accepted",
        )
    )
    await db_session.commit()

    # 3. Verify the 3 target cases were captured and persisted
    resp = await client.get(f"/api/code-insight/{session_id}/join-validations")
    assert resp.status_code == 200
    validations = resp.json()["data"]

    # We expect 2 mismatches: one CRITICAL (planted bug) and one INFO (denormalized_join)
    # The valid joins (clean_join and SalesOrderDetail/Product) do not produce mismatches.
    assert len(validations) == 2

    criticals = [v for v in validations if v["severity"] == "critical"]
    assert len(criticals) == 1
    crit = criticals[0]
    assert crit["source_object"] == "usp_get_sales_orders_with_customer_and_products"
    assert crit["from_table"] == "SalesOrderHeader"
    assert crit["left_column"] == "CustomerID"
    assert crit["to_table"] == "Customer"
    assert crit["right_column"] == "AddressID"
    assert crit["status"] == "unreviewed"
    assert crit["suggestion"] is not None
    assert "CustomerID" in crit["suggestion"]

    infos = [v for v in validations if v["severity"] == "info"]
    assert len(infos) == 1
    info = infos[0]
    assert info["source_object"] == "usp_denormalized_join"
    assert info["from_table"] == "SalesOrderHeader"
    assert info["left_column"] == "ShipToAddressID"
    assert info["to_table"] == "Address"
    assert info["right_column"] == "AddressID"

    # 4. Assert gate blocking (Continue should fail)
    continue_resp = await client.post(f"/api/code-insight/{session_id}/continue")
    assert continue_resp.status_code == 400
    assert "Resolve all critical join mismatches" in continue_resp.json()["detail"]

    # 5. Call accept_fix on the critical mismatch
    decide_resp = await client.post(
        f"/api/code-insight/{session_id}/join-validation/{crit['id']}/decide",
        json={"decision": "accept_fix"}
    )
    assert decide_resp.status_code == 200

    # 5b. accept_fix must rewrite the implied relationship to the FK-backed target column
    # (the suggestion is "Customer.CustomerID" → join_col becomes "CustomerID"). (M1)
    from sqlalchemy import select

    from app.models.db import ImpliedRelationship as _IR
    rel = (
        await db_session.execute(
            select(_IR).where(
                _IR.session_id == session_id,
                _IR.from_table == "SalesOrderHeader",
                _IR.to_table == "Customer",
            )
        )
    ).scalars().first()
    assert rel is not None
    assert rel.join_col == "CustomerID"

    # 6. Verify gate unblocks
    with patch("app.agents.runner.get_pipeline_graph") as mock_get_graph:
        mock_graph = AsyncMock()
        mock_get_graph.return_value = mock_graph
        continue_resp_2 = await client.post(f"/api/code-insight/{session_id}/continue")
        assert continue_resp_2.status_code == 200
        assert continue_resp_2.json()["data"]["status"] == "ok"
