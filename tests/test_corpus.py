from pathlib import Path

import pytest

from ci_radar.classify.corpus import Corpus
from ci_radar.classify.engine import Failure
from ci_radar.classify.excerpt import Line
from tests.conftest import ROOT

FAILURE = Failure(
    conclusion="failure",
    failed_steps=["Run tests"],
    rerun="passed",
    excerpt=[Line(number=0, text="note"), Line(number=7, text="a\tb"), Line(number=9, text="")],
)


def test_a_sample_survives_the_round_trip(tmp_path: Path):
    corpus = Corpus(tmp_path)
    corpus.add(FAILURE, "one", "https://example.com", "MIT")

    assert corpus.load(corpus.samples()[0]) == FAILURE


def test_a_changed_log_is_detected(tmp_path: Path):
    corpus = Corpus(tmp_path)
    corpus.add(FAILURE, "one", "https://example.com", "MIT")
    (tmp_path / "logs/one.txt").write_text("1\tedited\n")

    with pytest.raises(ValueError, match="does not match its hash"):
        corpus.load(corpus.samples()[0])


def test_labels_are_checked(tmp_path: Path):
    corpus = Corpus(tmp_path)
    corpus.save_labels({"one": "flaky", "two": "unsure"})
    assert corpus.labels() == {"one": "flaky", "two": "unsure"}

    corpus.save_labels({"one": "flakey"})
    with pytest.raises(ValueError, match="flakey"):
        corpus.labels()


@pytest.mark.parametrize("split", ["train", "holdout"])
def test_the_committed_corpus_is_intact(split: str):
    corpus = Corpus(ROOT / "fixtures/logs" / split)
    samples = corpus.samples()

    for sample in samples:
        corpus.load(sample)
    assert corpus.labels().keys() <= {sample.id for sample in samples}


def test_no_repository_is_in_both_splits():
    repositories = [
        {
            "/".join(sample.source.split("/")[3:5])
            for sample in Corpus(ROOT / "fixtures/logs" / split).samples()
        }
        for split in ("train", "holdout")
    ]

    assert repositories[0].isdisjoint(repositories[1])
