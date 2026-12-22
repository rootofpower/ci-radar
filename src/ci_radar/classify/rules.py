"""Loading and checking `rules/*.yaml`."""

import hashlib
import json
import re
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class FailureClass(StrEnum):
    """In order of precedence for one job (docs/adr/0003)."""

    CONFIG = "config"
    SYSTEM = "system"
    FLAKY = "flaky"
    REGRESSION = "regression"
    UNKNOWN = "unknown"


class _Strict(BaseModel):
    # A typo in a rule file must be an error, not a condition that is silently ignored.
    model_config = ConfigDict(extra="forbid", frozen=True)


class Match(_Strict):
    """All given conditions must hold."""

    log: re.Pattern[str] | None = None  # searched in every excerpt line and annotation
    step: re.Pattern[str] | None = None  # searched in the names of failed steps
    conclusion: str | None = None
    exit_code: int | None = None

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("a rule needs at least one condition")
        return self


class Rule(_Strict):
    id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    failure_class: Literal[
        FailureClass.CONFIG, FailureClass.SYSTEM, FailureClass.FLAKY, FailureClass.REGRESSION
    ] = Field(alias="class")
    # Only decides between rules of the same class; the higher number wins.
    priority: int = Field(default=0, ge=0, le=100)
    component: Literal["agent", "scheduler", "network", "registry"] | None = None
    match: Match
    description: str
    # Log lines the rule must match. Loading fails if it does not.
    examples: list[str] = []

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.failure_class is FailureClass.SYSTEM) != (self.component is not None):
            raise ValueError("system rules, and only they, need a component")
        if self.match.log is not None:
            if not self.examples:
                raise ValueError("a log rule needs at least one example")
            for example in self.examples:
                if not self.match.log.search(example):
                    raise ValueError(f"the rule does not match its own example: {example}")
        return self


class RuleSet(BaseModel):
    version: str
    rules: list[Rule]


def load_rules(directory: Path) -> RuleSet:
    """Load every rule file. The version is a hash of the rules, so it cannot go stale."""
    paths = sorted(directory.glob("*.yaml"))
    if not paths:
        raise FileNotFoundError(f"no rule files in {directory}")
    raw = [rule for path in paths for rule in yaml.safe_load(path.read_text())["rules"]]
    rules = [Rule.model_validate(rule) for rule in raw]
    ids = [rule.id for rule in rules]
    if duplicates := {rule_id for rule_id in ids if ids.count(rule_id) > 1}:
        raise ValueError(f"duplicate rule ids: {', '.join(sorted(duplicates))}")
    # Descriptions and examples do not change results, so they do not change the version.
    relevant = [{k: v for k, v in r.items() if k not in ("description", "examples")} for r in raw]
    relevant.sort(key=lambda rule: rule["id"])
    digest = hashlib.sha256(json.dumps(relevant, sort_keys=True).encode()).hexdigest()
    order = list(FailureClass)
    rules.sort(key=lambda rule: (order.index(rule.failure_class), -rule.priority, rule.id))
    return RuleSet(version=digest[:12], rules=rules)
