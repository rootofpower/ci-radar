"""Label corpus logs by hand: read an excerpt, press one key.

You see exactly what the classifier sees, and no rule or suggestion (docs/adr/0004).
Every answer is saved at once, so you can stop and continue at any time.

Usage: uv run scripts/label.py {train,holdout}
"""

import argparse
import random
import shutil
from pathlib import Path

from ci_radar.classify.corpus import UNSURE, Corpus
from ci_radar.classify.engine import Failure
from ci_radar.classify.excerpt import ERROR_MARKER
from ci_radar.classify.rules import FailureClass

LOGS = Path(__file__).parent.parent / "fixtures" / "logs"
KEYS: dict[str, str] = {
    "c": FailureClass.CONFIG,
    "s": FailureClass.SYSTEM,
    "f": FailureClass.FLAKY,
    "r": FailureClass.REGRESSION,
    "x": FailureClass.UNKNOWN,
    "u": UNSURE,
}
LATER = {
    "none": "it was not run again",
    "passed": "it PASSED on the same commit",
    "failed": "it FAILED again on the same commit",
}
HELP = """\
  c config      the pipeline itself is set up wrong: missing secret, bad workflow, permission
  s system      the infrastructure broke: runner, timeout, out of memory or disk, network
  f flaky       a test or the code behaves randomly: it failed, then passed unchanged
  r regression  the change must be fixed: compile error, failing test, linter, formatting
  x unknown     the log really does not show why
  u unsure      you cannot decide; this log is left out of the evaluation

  m more lines   b back to the previous log   q save and quit"""
SCREEN = 30


def show(failure: Failure, lines: int) -> None:
    """Print `lines` lines up to the last error. After it, there is mostly cleanup output."""
    width = max(shutil.get_terminal_size().columns, 40)
    for line in [item for item in failure.excerpt if item.number == 0][:10]:
        print(f"annotation: {line.text}"[:width])
    log = [item for item in failure.excerpt if item.number > 0]
    errors = [index for index, line in enumerate(log) if ERROR_MARKER in line.text]
    end = errors[-1] + 1 if errors else len(log)
    if lines > SCREEN:
        end = min(end + lines - SCREEN, len(log))
    start = max(end - lines, 0)
    previous = log[start].number if log else 0
    for line in log[start:end]:
        if line.number > previous + 1:
            print("   ...")
        print(f"{line.number:>6} {line.text}"[: width * 3])
        previous = line.number
    print(f"\n({start} lines hidden before, {len(log) - end} after; press m for more)")
    print(f"\nFailed step:   {', '.join(failure.failed_steps) or '-'}")
    print(f"Conclusion:    {failure.conclusion}")
    print(f"Later attempt: {LATER[failure.rerun]}")


def ask(failure: Failure) -> str:
    """Return a label, `b` or `q`."""
    lines = SCREEN
    show(failure, lines)
    while True:
        answer = (
            input(
                "\n[c]onfig [s]ystem [f]laky [r]egression [x]unknown [u]nsure"
                " | [m]ore [b]ack [q]uit [h]elp > "
            )
            .strip()
            .lower()
        )
        if answer in KEYS:
            return KEYS[answer]
        if answer in {"b", "q"}:
            return answer
        if answer == "m":
            lines *= 3
            show(failure, lines)
        else:
            print(HELP)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=["train", "holdout"])
    split = parser.parse_args().split
    corpus = Corpus(LOGS / split)
    samples = corpus.samples()
    random.Random(0).shuffle(samples)  # noqa: S311 - mix the repositories
    labels = corpus.labels()
    print(HELP)
    position = next((i for i, s in enumerate(samples) if s.id not in labels), len(samples))
    while position < len(samples):
        sample = samples[position]
        print(f"\n{'=' * 78}\nLog {position + 1} of {len(samples)}\n")
        answer = ask(corpus.load(sample))
        if answer == "q":
            break
        if answer == "b":
            position = max(position - 1, 0)
            continue
        labels[sample.id] = answer
        corpus.save_labels(labels)
        position += 1
    print(f"\n{len(labels)} of {len(samples)} logs labeled, saved in {corpus.directory}")


if __name__ == "__main__":
    main()
