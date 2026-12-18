"""Multilingual personal-name toolkit for CIPHER entity resolution.

Pure-CPU name normalization, transliteration, phonetic keys, culture-aware
parsing, comparison, and blocking-key generation. See
``docs/entity-resolution.md`` §4.
"""

from cipher.names.address import AddressAgreement, address_name_agreement, is_role_address
from cipher.names.compare import Level, NameComparison, compare_names
from cipher.names.culture import Culture, infer_culture
from cipher.names.display import NameKind, pick_display_name, strip_titles
from cipher.names.function_words import FUNCTION_WORDS, is_function_words
from cipher.names.keys import KEY_TYPES, KEYS_VERSION, blocking_keys, entity_keys
from cipher.names.merge import handle_spells, merge_rule, mixes_scripts, same_person, short_name_refers_to
from cipher.names.nicknames import canonical_forms, known_given_names, share_nickname_root
from cipher.names.normalize import fold, is_full_name, strip_copy_marker, tokens
from cipher.names.org import compare_org_names, has_legal_form, org_acronym, org_core, org_distinctive
from cipher.names.parse import GENERATIONAL_SUFFIXES, ParsedName, parse_name
from cipher.names.phonetic import phonetic_key
from cipher.names.script import Script, dominant_script
from cipher.names.translit import to_latin

__all__ = [
    "FUNCTION_WORDS",
    "is_function_words",
    "AddressAgreement",
    "address_name_agreement",
    "is_role_address",
    "GENERATIONAL_SUFFIXES",
    "handle_spells",
    "merge_rule",
    "mixes_scripts",
    "same_person",
    "short_name_refers_to",
    "strip_copy_marker",
    "KEYS_VERSION",
    "KEY_TYPES",
    "Culture",
    "Level",
    "NameComparison",
    "ParsedName",
    "Script",
    "blocking_keys",
    "canonical_forms",
    "known_given_names",
    "compare_names",
    "compare_org_names",
    "org_acronym",
    "org_core",
    "org_distinctive",
    "dominant_script",
    "entity_keys",
    "fold",
    "is_full_name",
    "NameKind",
    "has_legal_form",
    "pick_display_name",
    "strip_titles",
    "infer_culture",
    "parse_name",
    "phonetic_key",
    "share_nickname_root",
    "to_latin",
    "tokens",
]
