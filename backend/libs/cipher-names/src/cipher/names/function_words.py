"""Words that are never a name on their own (`The`, `And`, `For`), which NER sometimes tags as one.

Articles, pronouns, prepositions, conjunctions and auxiliaries in the target languages, compared
after `fold` (and `to_latin`, so Cyrillic is covered by its transliteration). A name made only of
these is rejected; `The Hague` or `Bank of America` keep a real word and pass. Words that are also
given names or surnames (`Will`, `May`, `An`, `So`, `Ko`, `Le`, `Do`) are left out.
"""

from cipher.names.normalize import fold, tokens
from cipher.names.translit import to_latin

__all__ = ["FUNCTION_WORDS", "is_function_words"]

_EN = """a the this that these those it its i me my we our you your he him his she her they them their
and or but nor yet if then than as of in on at to for from by with without about into onto over under
up down out off is are was were be been being am does did have has had would shall should can
could might must not yes all any some each every there here what which who whom whose when where
why how re fw fwd cc bcc dear hi hello thanks regards"""
_FR = "la les un une des du de et ou mais donc pour par avec sans sur sous dans en au aux ce cette ces il elle nous vous ils elles"
_ES = "el la los las un una unos unas y o pero para por con sin sobre en del al este esta estos estas"
_DE = "der die das den dem des ein eine einer und oder aber für mit ohne auf in im am zu von vom zum zur ist sind"
_RU = "i v vo na s k po o ob ot iz za ne a ili chto eto kak tak ya my vy on ona oni"

FUNCTION_WORDS: frozenset[str] = frozenset(fold(w) for w in " ".join([_EN, _FR, _ES, _DE, _RU]).split())


def is_function_words(name: str) -> bool:
    """Is `name` made only of function words (`The`, `of the`)? Empty names count as such."""
    return all(word in FUNCTION_WORDS for word in tokens(to_latin(name)))
