"""Helpers shared by the NER dataset processors."""

import hashlib
import unicodedata
from enum import StrEnum

import polars as pl


class Mode(StrEnum):
    """A dataset split, named as the MultiNERD folders are."""

    TRAIN = "train"
    VAL = "val"
    TEST = "test"


def is_punctuation(char: str) -> bool:
    """Whether a single character is Unicode punctuation (any `P*` category)."""
    return unicodedata.category(char).startswith("P")


def get_sentence_hash(tokens: list[str]) -> str:
    """MD5 of the sentence the tokens spell: space-delimited, except single punctuation characters attach."""
    sentence = ""
    for token in tokens:
        if len(token) == 1 and is_punctuation(token):
            sentence += token
        else:
            sentence += " " + token
    return hashlib.md5(sentence.encode()).hexdigest()


def display_dataframe(frame: pl.DataFrame, *, title: str, n_rows: int = 10) -> None:
    """Print a titled preview of the first `n_rows` rows."""
    with pl.Config(tbl_rows=n_rows, fmt_str_lengths=80):
        print(f"{title}\n{frame.head(n_rows)}")
