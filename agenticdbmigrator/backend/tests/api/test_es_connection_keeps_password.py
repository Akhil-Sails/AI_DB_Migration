import json

from app.api.routes import connections
from app.models.schemas import ElasticsearchConnectionConfig
from app.services import connection_config


async def test_saving_the_es_form_with_a_blank_password_keeps_the_stored_one(monkeypatch) -> None:
    saved = {}
    stored = ElasticsearchConnectionConfig(host="h", username="elastic", password="secret")
    monkeypatch.setattr(connection_config, "get_elasticsearch_config", lambda: stored)
    monkeypatch.setattr(connection_config, "set_elasticsearch", lambda c: saved.update(c=c))

    resp = await connections.configure_elasticsearch(ElasticsearchConnectionConfig(host="h2", index_prefix="x"))

    assert json.loads(resp.body)["data"]["status"] == "saved"
    assert saved["c"].password == "secret" and saved["c"].username == "elastic" and saved["c"].host == "h2"
