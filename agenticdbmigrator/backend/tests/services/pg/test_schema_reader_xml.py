from sqlalchemy.dialects import postgresql

from app.services.pg import schema_reader


def test_xml_columns_are_described_not_rejected():
    xml = postgresql.base.ischema_names["xml"]
    assert xml is schema_reader._Xml
    assert xml().compile(dialect=postgresql.dialect()) == "xml"
