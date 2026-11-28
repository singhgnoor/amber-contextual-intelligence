import pytest

from rag_assistant.grounding.heuristics import SemanticSupport, extract_literals, literal_check, literal_in

from fakes import KeywordEmbeddings

CHUNK = ("Foo CLI requires Python 3.11 or newer on Windows.\n"
         "Install it with `pip install foo-cli` from an activated virtual environment.\n"
         "The `--workers` flag sets the number of parallel workers; the default is 4.\n"
         "The config file lives at `~/.config/foo/config.toml`. See https://foo.dev/docs for more.")


def test_extract_literals():
    lits = extract_literals("Run `pip install foo-cli` with --workers 8 on v2.3.1, see ~/.config/foo/config.toml "
                            "and https://foo.dev/docs.")
    assert "pip install foo-cli" in lits
    assert "--workers" in lits
    assert "8" in lits and "v2.3.1" in lits
    assert "~/.config/foo/config.toml" in lits
    assert "https://foo.dev/docs" in lits


@pytest.mark.parametrize("sentence", [
    "Foo CLI requires Python 3.11 or newer on Windows.",
    "Install it with `pip install foo-cli`.",
    "The default for `--workers` is 4.",
    "The config file is ~/.config/foo/config.toml.",
    "More docs are at https://foo.dev/docs.",
])
def test_literal_ok(sentence):
    ok, missing = literal_check(sentence, [CHUNK])
    assert ok, missing


# AC-4.2 (literal part)
@pytest.mark.parametrize("sentence,bad", [
    ("Foo CLI requires Python 3.9 or newer.", "3.9"),
    ("Install it with `pip install foo`.", "pip install foo"),
    ("The default for --threads is 4.", "--threads"),
    ("The default number of workers is 8.", "8"),
    ("The config file is ~/.foo/settings.toml.", "~/.foo/settings.toml"),
    ("Foo CLI requires Python 3.1.", "3.1"),
])
def test_literal_missing(sentence, bad):
    ok, missing = literal_check(sentence, [CHUNK])
    assert not ok and bad in missing


def test_number_boundaries():
    assert not literal_in("4", "AES-256 and 2048-bit")
    assert literal_in("4", "the default is 4.")
    assert not literal_in("3.1", "Python 3.11")
    assert literal_in("2.3.1", "version v2.3.1 fixed")


def test_semantic_support_picks_best_chunk():
    sem = SemanticSupport(KeywordEmbeddings())
    chunks = ["Backups are encrypted with AES-256 in the vault directory.", CHUNK]
    sc = sem.max_similarity("Which Python version does Foo CLI require on Windows?", chunks)
    assert sc.best_index == 1 and sc.best > 0.3
    unrelated = sem.max_similarity("Bananas are yellow fruit grown in the tropics.", chunks)
    assert unrelated.best < 0.2
    assert len(sem.per_chunk("parallel workers default", chunks)) == 2
