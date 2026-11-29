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
    example_profile: ExampleProfile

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


def load_workflow(service_id: str, jurisdiction_id: str) -> Workflow:
    with (FIXTURE_DIR / "registry.v2.yaml").open(encoding="utf-8") as stream:
        registry = Registry.model_validate(yaml.safe_load(stream))
    for workflow in registry.workflows:
        if (workflow.service_id, workflow.jurisdiction_id) == (service_id, jurisdiction_id):
            return workflow
    raise KeyError((service_id, jurisdiction_id))
