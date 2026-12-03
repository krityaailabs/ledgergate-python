"""Lab checks. Each test compares your worksheet with a fingerprint of the right answers.

Run one section:  uv run pytest tests/test_labs.py -k s01
"""

import hashlib
import json
from pathlib import Path

import pytest

LABS = Path(__file__).resolve().parent.parent / "labs"


def _fingerprint(value) -> str:
    return hashlib.sha256(str(value).strip().lower().encode()).hexdigest()


def _cases():
    for expected_file in sorted(LABS.glob("s*/expected.sha256.json")):
        section = expected_file.parent.name
        for key in json.loads(expected_file.read_text(encoding="utf-8")):
            yield pytest.param(section, key, id=f"{section}-{key}")


@pytest.mark.parametrize(("section", "key"), list(_cases()))
def test_worksheet_answer(section: str, key: str) -> None:
    expected = json.loads((LABS / section / "expected.sha256.json").read_text(encoding="utf-8"))
    answers = json.loads((LABS / section / "answers.json").read_text(encoding="utf-8"))
    answer = answers.get(key)
    assert answer is not None, f"{section}: '{key}' is still empty in answers.json"
    assert _fingerprint(answer) == expected[key], f"{section}: '{key}' is not what the server returns"
