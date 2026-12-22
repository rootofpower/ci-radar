"""The labeled log corpus in `fixtures/logs/` (docs/adr/0004, 0012).

Each split has `manifest.json` (the logs and the facts about them), `logs/*.txt` (the
excerpts) and `labels.json` (the human answers). The manifest stores a hash of every log.
"""

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, TypeAdapter

from ci_radar.classify.engine import Failure, Rerun
from ci_radar.classify.excerpt import Line
from ci_radar.classify.rules import FailureClass

UNSURE = "unsure"  # the labeler could not decide; left out of the evaluation


class Sample(BaseModel):
    id: str
    source: str  # link to the job
    license: str
    conclusion: str
    failed_steps: list[str]
    rerun: Rerun
    sha256: str


_MANIFEST = TypeAdapter(list[Sample])


class Corpus:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def samples(self) -> list[Sample]:
        path = self.directory / "manifest.json"
        return _MANIFEST.validate_json(path.read_bytes()) if path.exists() else []

    def labels(self) -> dict[str, str]:
        path = self.directory / "labels.json"
        if not path.exists():
            return {}
        labels = json.loads(path.read_text())
        allowed = {*FailureClass, UNSURE}
        if wrong := {str(label) for label in labels.values()} - allowed:
            raise ValueError(f"unknown labels: {', '.join(sorted(wrong))}")
        return {str(sample_id): str(label) for sample_id, label in labels.items()}

    def save_labels(self, labels: dict[str, str]) -> None:
        path = self.directory / "labels.json"
        temporary = path.with_suffix(".tmp")  # an interrupted write must not lose the labels
        temporary.write_text(json.dumps(labels, indent=2, sort_keys=True) + "\n")
        temporary.replace(path)

    def add(self, failure: Failure, sample_id: str, source: str, license_id: str) -> None:
        # No trailing spaces: editors and git hooks remove them, which would change the hash.
        text = "".join(f"{line.number}\t{line.text}".rstrip() + "\n" for line in failure.excerpt)
        path = self._log_path(sample_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, newline="\n")
        sample = Sample(
            id=sample_id,
            source=source,
            license=license_id,
            conclusion=failure.conclusion,
            failed_steps=failure.failed_steps,
            rerun=failure.rerun,
            sha256=_digest(path),
        )
        samples = sorted([*self.samples(), sample], key=lambda item: item.id)
        manifest = json.dumps([item.model_dump() for item in samples], indent=2)
        (self.directory / "manifest.json").write_text(manifest + "\n")

    def load(self, sample: Sample) -> Failure:
        """Read one sample. A changed log is an error: the holdout set is frozen."""
        path = self._log_path(sample.id)
        if _digest(path) != sample.sha256:
            raise ValueError(f"{path} does not match its hash in the manifest")
        excerpt = []
        for row in path.read_text().split("\n")[:-1]:
            number, _, text = row.partition("\t")
            excerpt.append(Line(number=int(number), text=text))
        return Failure(
            conclusion=sample.conclusion,
            failed_steps=sample.failed_steps,
            rerun=sample.rerun,
            excerpt=excerpt,
        )

    def _log_path(self, sample_id: str) -> Path:
        return self.directory / "logs" / f"{sample_id}.txt"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
