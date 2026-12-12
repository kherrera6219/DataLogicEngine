"""KA input-validation failures keep their E400 error entry."""

from typing import Any, Dict

from pydantic import BaseModel

from core.knowledge_algorithm.ka_base import KnowledgeAlgorithm


class _StrictInput(BaseModel):
    count: int


class _OtherModel(BaseModel):
    count: int


class _CountingKA(KnowledgeAlgorithm[_StrictInput]):
    input_schema = _StrictInput

    def _run_logic(self, input_data: _StrictInput) -> Dict[str, Any]:
        return {"output": {"doubled": input_data.count * 2}, "confidence": 1.0}


def test_validation_failure_reports_e400_with_field_errors():
    result = _CountingKA(config={}).run({"count": "not-a-number"})

    assert result["success"] is False
    assert [error["code"] for error in result["errors"]] == ["E400"]
    field_errors = result["errors"][0]["details"]["errors"]
    assert field_errors[0]["loc"] == ("count",)


def test_other_pydantic_models_are_validated_by_their_fields():
    result = _CountingKA(config={}).run(_OtherModel(count=4))

    assert result["errors"] == []
    assert result["output"] == {"doubled": 8}
