import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEAVY = {"torch", "sentence-transformers", "chromadb", "llama-index-embeddings-huggingface",
         "llama-index-vector-stores-chroma", "transformers"}


def names(path):
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            out.add(re.split(r"[<>=!~\[ ]", line, maxsplit=1)[0].lower().replace("_", "-"))
    return out


def test_ci_requirements_stay_light():
    assert not names(ROOT / "requirements-test.txt") & HEAVY


def test_ci_requirements_are_pinned():
    for line in (ROOT / "requirements-test.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            assert "==" in line, line
