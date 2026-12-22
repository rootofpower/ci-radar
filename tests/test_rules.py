from pathlib import Path

import pytest
from pydantic import ValidationError

from ci_radar.classify.rules import load_rules

RULE = """
rules:
  - id: out-of-disk
    class: system
    component: agent
    description: Disk full.
    match: {log: "No space left on device"}
    examples: ["write failed: No space left on device"]
"""


def write(directory: Path, text: str, name: str = "a.yaml") -> Path:
    (directory / name).write_text(text)
    return directory


def test_the_version_changes_only_when_results_can_change(tmp_path: Path):
    version = load_rules(write(tmp_path, RULE)).version

    assert load_rules(write(tmp_path, RULE.replace("Disk full.", "Full."))).version == version
    assert load_rules(write(tmp_path, RULE.replace("left on", "left .."))).version != version


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('{log: "No space left on device"}', "{}", "at least one condition"),
        ("{log:", "{logs:", "Extra inputs"),
        ("    component: agent\n", "", "need a component"),
        ("write failed: No space", "write failed: some space", "own example"),
        ('    examples: ["write failed: No space left on device"]\n', "", "at least one example"),
        ("class: system", "class: unknown", "Input should be"),
    ],
)
def test_broken_rules_are_rejected(tmp_path: Path, old: str, new: str, message: str):
    assert old in RULE

    with pytest.raises(ValidationError, match=message):
        load_rules(write(tmp_path, RULE.replace(old, new)))


def test_duplicate_ids_and_empty_directories_are_rejected(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        load_rules(tmp_path)
    write(tmp_path, RULE)
    write(tmp_path, RULE, "b.yaml")
    with pytest.raises(ValueError, match="duplicate rule ids: out-of-disk"):
        load_rules(tmp_path)
