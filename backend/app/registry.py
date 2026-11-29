import hashlib
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict


FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures"


class ChecklistItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    availability_field: str
    source: str


class Source(BaseModel):
    title: str
    url: str
    locator: str
    publication_date: str | None = None
    sha256: str | None = None


class DemoField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["text", "integer"] = "text"
    required: bool = True
    section: str
    target: str
    role: Literal["form", "routing", "supporting", "checklist"]
    source: str
    label: dict[Literal["hi", "en", "ta"], str]
    question: dict[Literal["hi", "en", "ta"], str]
    explanation: dict[Literal["hi", "en", "ta"], str]


class ExampleProfile(BaseModel):
    values: dict[str, str]
    sections: list[str]


class IntakeAliases(BaseModel):
    service: list[str]
    jurisdiction: list[str]


class SectionNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section: str
    label: dict[Literal["hi", "en", "ta"], str]
    source: str


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_id: str
    jurisdiction_id: str
    district: str
    subdivision: str
    version: str
    source_version: str
    synthetic_demo: Literal[True]
    demo_fields: dict[str, DemoField]
    sources: dict[str, Source]
    checklist: list[ChecklistItem]
    official_coverage: list[SectionNote]
    document_guidance: list[SectionNote]
    example_profile: ExampleProfile
    intake_aliases: IntakeAliases

    @property
    def fields(self) -> dict[str, str]:
        return {key: specification.type for key, specification in self.demo_fields.items()}

    @property
    def config_hash(self) -> str:
        content = json.dumps(
            self.model_dump(mode="json"), ensure_ascii=False,
            sort_keys=True, separators=(",", ":"),
        )
        return hashlib.sha256(content.encode("utf-8")).hexdigest()


class Registry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[2]
    workflows: list[Workflow]


def load_workflow(service_id: str | None, jurisdiction_id: str | None) -> Workflow:
    """An incomplete route can consult the sole demo candidate to ask intake questions."""
    with (FIXTURE_DIR / "registry.v2.yaml").open(encoding="utf-8") as stream:
        registry = Registry.model_validate(yaml.safe_load(stream))
    matches = [workflow for workflow in registry.workflows
               if (service_id is None or service_id == workflow.service_id)
               and (jurisdiction_id is None or jurisdiction_id == workflow.jurisdiction_id)]
    if len(matches) == 1:
        return matches[0]
    raise KeyError((service_id, jurisdiction_id))
