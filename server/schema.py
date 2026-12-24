from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["included", "excluded", "optional", "alternative", "uncertain"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Evidence(Strict):
    id: str = Field(min_length=1, max_length=64)
    source_id: str
    text: str = Field(min_length=1, max_length=2000)


class Ingredient(Strict):
    name: str = Field(min_length=1, max_length=120)
    role: Role
    amount_text: str | None
    evidence_id: str


class Step(Strict):
    text: str = Field(min_length=1)
    evidence_id: str


class ExtractionV1(Strict):
    schema_version: Literal[1]
    kind: Literal["recipe", "note"]
    title: str = Field(min_length=1, max_length=250)
    summary: str | None
    topics: list[str] = Field(max_length=3)
    composition: Literal["complete", "partial", "unknown"]
    ingredients: list[Ingredient]
    steps: list[Step]
    minutes: int | None = Field(ge=0)
    minutes_evidence_id: str | None
    evidence: list[Evidence] = Field(min_length=1)

    def verify(self, sources):
        refs = {e.id: e for e in self.evidence}
        if len(refs) != len(self.evidence):
            raise ValueError("Повтор ID")
        for e in self.evidence:
            if e.source_id not in sources:
                raise ValueError("Неизвестный источник")
            text = sources[e.source_id]
            if text is not None and e.text not in text:
                raise ValueError("Цитата отсутствует")
        if self.kind == "note" and (
            self.ingredients
            or self.steps
            or self.composition != "unknown"
            or self.minutes is not None
        ):
            raise ValueError("Неверная заметка")
        if (self.minutes is None) != (self.minutes_evidence_id is None):
            raise ValueError("Проверьте время")
        ids = [f.evidence_id for f in self.ingredients + self.steps]
        if self.minutes is not None:
            ids.append(self.minutes_evidence_id)
        if any(ref not in refs for ref in ids):
            raise ValueError("Нет подтверждения")
        return self


class Organization(Strict):
    primary_group_id: str | None
    related_group_ids: list[str]
    proposal_title: str | None
