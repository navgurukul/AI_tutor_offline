"""The seed SQL holds exactly the bundled text, under the sha256 the laptop checks."""

import json
import re

import pytest

from ai_tutor.common.profile import ProfileError
from ai_tutor.tools.prompt_to_sql import _dollar_tag, build_sql, main
from ai_tutor.tutor.prompts import PromptParts


def _quoted(sql: str) -> list[str]:
    return [m.group(2) for m in re.finditer(r"(\$prompt\d*\$)(.*?)\1", sql, re.DOTALL)]


def test_the_sql_holds_the_bundled_text_and_its_sha256() -> None:
    sql = build_sql("deepseek-v2", 1, notes="First version")
    parts = PromptParts.read("deepseek-v2")

    parts_json, context, interactions_json, notes = _quoted(sql)
    stored = PromptParts.from_json({
        "modules": list(parts.modules),
        "parts": json.loads(parts_json),
        "context": context,
        "interactions": json.loads(interactions_json),
    })
    assert stored == parts
    assert f"'{parts.sha256()}'" in sql
    assert notes == "First version"
    assert "on conflict (template_set, version) do nothing" in sql
    assert "tutor_prompt_active" not in sql


def test_activate_points_laptops_at_the_version() -> None:
    sql = build_sql("deepseek-v2", 7, activate=True, channel="prod")
    assert "insert into public.tutor_prompt_active" in sql
    assert "values ('deepseek-v2', 1, 'prod', 7)" in sql
    assert "on conflict (template_set, contract, channel)\n  do update" in sql


def test_a_dev_version_is_stored_and_made_live_for_dev_only() -> None:
    sql = build_sql("deepseek-v2", 8, activate=True)  # dev unless told prod
    assert "values (\n  'deepseek-v2', 8, 1, 'dev'," in sql
    assert "values ('deepseek-v2', 1, 'dev', 8)" in sql
    with pytest.raises(ProfileError, match="dev or prod"):
        build_sql("deepseek-v2", 9, channel="staging")


def test_the_offline_set_is_written_as_its_one_system_part() -> None:
    """poc-v1 has no modules.txt: it is stored as one 'system' part and no interactions, under
    the sha a laptop computes for its bundled copy."""
    sql = build_sql("poc-v1", 1, activate=True, notes="Offline prompt as bundled")
    assert sql.startswith("-- Offline prompt poc-v1 version 1, contract 1, dev.")
    assert "array['system']::text[]" in sql
    assert f"-- sha256 {PromptParts.read('poc-v1').sha256()}" in sql
    assert "values ('poc-v1', 1, 'dev', 1)" in sql


def test_the_dollar_tag_never_appears_in_the_text() -> None:
    assert _dollar_tag("plain") == "$prompt$"
    assert _dollar_tag("has $prompt$ and $prompt1$") == "$prompt2$"


def test_the_command_line(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["deepseek-v2", "--version", "1", "--activate"]) == 0
    assert capsys.readouterr().out.startswith("-- Online prompt deepseek-v2 version 1")
    assert main(["no-such-set", "--version", "1"]) == 1
    assert "Not written" in capsys.readouterr().err
