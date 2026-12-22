import pytest
from app.repositories.join_validations import JoinValidationsRepository
from app.services.code_insight.models import JoinMismatch, MismatchCategory

@pytest.mark.asyncio
async def test_join_validations_repository(db_session):
    repo = JoinValidationsRepository(db_session)
    session_id = "test-session"
    
    mismatch = JoinMismatch(
        finding_id="hash1",
        source_object="usp_Test",
        line_no=12,
        raw_clause="A = B",
        from_table="A",
        left_column="C",
        to_table="B",
        right_column="D",
        category=MismatchCategory.WRONG_FK_TARGET,
        severity="critical",
        detail="A detail"
    )
    
    # create_bulk
    await repo.create_bulk(session_id, [mismatch])
    
    # count_unresolved_critical
    count = await repo.count_unresolved_critical(session_id)
    assert count == 1
    
    # get_all
    all_findings = await repo.get_all(session_id)
    assert len(all_findings) == 1
    # ids are session-scoped hashes of finding_id (see _scoped_id), not the bare finding_id
    fid = all_findings[0].id
    assert fid != "hash1"
    
    # get_by_id
    finding = await repo.get_by_id(fid, session_id)
    assert finding is not None
    assert finding.status == "unreviewed"
    
    # update_status
    await repo.update_status(fid, session_id, "accepted_fix")
    count_after = await repo.count_unresolved_critical(session_id)
    assert count_after == 0
    
    finding = await repo.get_by_id(fid, session_id)
    assert finding.status == "accepted_fix"
    
    # delete_for_session
    await repo.delete_for_session(session_id)
    assert await repo.get_all(session_id) == []
