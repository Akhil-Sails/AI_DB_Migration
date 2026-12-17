from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import MappingVersionCreate
from app.repositories.mapping_versions import MappingVersionRepository


async def test_create_and_list(db_session: AsyncSession) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(
        MappingVersionCreate(
            mapping_id="map-1",
            version_number=1,
            content={"field": "orders", "type": "keyword"},
        )
    )
    await repo.create(
        MappingVersionCreate(
            mapping_id="map-1",
            version_number=2,
            content={"field": "orders", "type": "text"},
        )
    )

    versions = await repo.list_by_mapping("map-1")
    assert len(versions) == 2
    assert versions[0].version_number == 1
    assert versions[1].version_number == 2


async def test_get_latest(db_session: AsyncSession) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(mapping_id="map-2", version_number=1, content={"a": 1}))
    await repo.create(MappingVersionCreate(mapping_id="map-2", version_number=2, content={"a": 2}))
    await repo.create(MappingVersionCreate(mapping_id="map-2", version_number=3, content={"a": 3}))

    latest = await repo.get_latest("map-2")
    assert latest is not None
    assert latest.version_number == 3


async def test_get_latest_returns_none_for_missing(db_session: AsyncSession) -> None:
    repo = MappingVersionRepository(db_session)
    assert await repo.get_latest("no-such-mapping") is None


async def test_compute_diff_added_removed_changed() -> None:
    old = {"a": 1, "b": 2, "c": 3}
    new = {"a": 1, "b": 99, "d": 4}

    diff = MappingVersionRepository.compute_diff(old, new)

    assert diff["added"] == {"d": 4}
    assert diff["removed"] == {"c": 3}
    assert diff["changed"] == {"b": {"from": 2, "to": 99}}


async def test_compute_diff_no_changes() -> None:
    content = {"x": 1}
    diff = MappingVersionRepository.compute_diff(content, content)
    assert diff == {"added": {}, "removed": {}, "changed": {}}


# ── list_latest_per_mapping / update_status / all_approved ──────────────────

async def test_list_latest_per_mapping_returns_latest_version_per_mapping(
    db_session: AsyncSession,
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1, content={"v": 1}
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=2, content={"v": 2}
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-2", session_id="sess-1", version_number=1, content={"v": 1}
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-3", session_id="sess-other", version_number=1, content={"v": 1}
    ))

    versions = await repo.list_latest_per_mapping("sess-1")

    by_mapping = {v.mapping_id: v for v in versions}
    assert set(by_mapping) == {"map-1", "map-2"}
    assert by_mapping["map-1"].version_number == 2
    assert by_mapping["map-1"].content == {"v": 2}


async def test_update_status_updates_latest_version(db_session: AsyncSession) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1, content={}
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=2, content={}
    ))

    updated = await repo.update_status("map-1", "approved")

    assert updated is not None
    assert updated.version_number == 2
    assert updated.status == "approved"


async def test_update_status_missing_returns_none(db_session: AsyncSession) -> None:
    repo = MappingVersionRepository(db_session)
    assert await repo.update_status("ghost", "approved") is None


async def test_all_approved_true_when_all_latest_versions_approved(
    db_session: AsyncSession,
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1, content={}, status="approved"
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-2", session_id="sess-1", version_number=1, content={}, status="approved"
    ))

    assert await repo.all_approved("sess-1") is True


async def test_all_approved_false_when_any_pending(db_session: AsyncSession) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1, content={}, status="approved"
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-2", session_id="sess-1", version_number=1, content={}, status="pending_review"
    ))

    assert await repo.all_approved("sess-1") is False


async def test_all_approved_false_for_empty_session(db_session: AsyncSession) -> None:
    repo = MappingVersionRepository(db_session)
    assert await repo.all_approved("sess-empty") is False


async def test_all_approved_true_when_mix_of_approved_and_rejected(
    db_session: AsyncSession,
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1, content={}, status="approved"
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-2", session_id="sess-1", version_number=1, content={}, status="rejected"
    ))

    assert await repo.all_approved("sess-1") is True


async def test_all_approved_false_when_pending_remains_despite_rejected(
    db_session: AsyncSession,
) -> None:
    repo = MappingVersionRepository(db_session)
    await repo.create(MappingVersionCreate(
        mapping_id="map-1", session_id="sess-1", version_number=1, content={}, status="rejected"
    ))
    await repo.create(MappingVersionCreate(
        mapping_id="map-2", session_id="sess-1", version_number=1, content={}, status="pending_review"
    ))

    assert await repo.all_approved("sess-1") is False
