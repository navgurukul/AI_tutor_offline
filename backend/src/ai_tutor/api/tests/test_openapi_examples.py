"""Swagger UI makes up a random string for a patterned field with no example."""

from typing import Any

from fastapi.testclient import TestClient


def _unexampled(name: str, schema: dict[str, Any], has_example: bool = False) -> list[str]:
    has_example = has_example or "examples" in schema or "example" in schema
    found = [name] if "pattern" in schema and not has_example else []
    for branch in schema.get("anyOf", []):
        found += _unexampled(name, branch, has_example)
    for prop, sub in schema.get("properties", {}).items():
        found += _unexampled(f"{name}.{prop}", sub)
    return found


def test_every_patterned_body_field_has_an_example(client: TestClient) -> None:
    openapi = client.app.openapi()  # type: ignore[attr-defined]
    missing = [
        field
        for name, schema in openapi["components"]["schemas"].items()
        for field in _unexampled(name, schema)
    ]

    assert missing == []


def test_the_subject_example_is_a_real_subject(client: TestClient) -> None:
    schemas = client.app.openapi()["components"]["schemas"]  # type: ignore[attr-defined]

    for model in ("TurnCreate", "SessionCreate", "SessionUpdate", "RetrieveRequest"):
        assert schemas[model]["properties"]["subject"]["examples"] == ["science"]
    # The first sample leaves the subject out: any subject.
    assert "subject" not in schemas["TurnCreate"]["examples"][0]
