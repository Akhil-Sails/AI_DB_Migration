from app.api.routes import connections, projects
from app.services import project_config


async def test_testing_a_typed_form_does_not_save_it(monkeypatch) -> None:
    seen = {}
    monkeypatch.setattr(connections, "_test_sqlserver", lambda: (seen.update(db=project_config.current()["sqlserver"]["database"]) or True, "ok"))
    saved = []
    monkeypatch.setattr("app.services.connection_config.set_sqlserver", lambda c: saved.append(c), raising=False)

    out = await projects.test_new_connection(projects.ConnectionTest(type="sqlserver", config={"database": "typed_db"}))

    assert out["data"]["success"] and seen["db"] == "typed_db" and not saved
    assert project_config.current()["sqlserver"]["database"] != "typed_db"  # the global default is untouched


def test_a_blank_es_form_keeps_the_stored_credentials() -> None:
    old = {"elasticsearch": {"host": "h", "port": 9200, "index_prefix": "p", "username": "elastic", "password": "pw"}}
    out = projects._merge(old, {"elasticsearch": {"host": "h2", "index_prefix": "x", "username": "", "password": ""}})["elasticsearch"]
    assert (out["username"], out["password"], out["host"]) == ("elastic", "pw", "h2")
