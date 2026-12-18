"""OntoNotes v5 (CoNLL-2012) to NERD Parquet; a modified version of conll2012_ontonotesv5.py.

From:

Formatted Data: https://data.mendeley.com/public-files/datasets/zmycy7t9h9/files/b078e1c4-f7a4-4427-be7f-9389967831ef/file_downloaded
Code: https://huggingface.co/datasets/ontonotes/conll2012_ontonotesv5
Original Data: https://catalog.ldc.upenn.edu/LDC2013T19
Formatting instructions: http://conll.cemantix.org/2012/download/conll-2012-scripts.v3.tar.gz
"""

import re
import subprocess
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

import pandas as pd
import typer
from loguru import logger
from tqdm import tqdm

from nerd.data.utils import get_sentence_hash

DATASET_NAME = "ontonotesv5"
MODE_MAPPING = {
    "train": "train",
    "development": "val",
    "test": "test",
}

LANGUAGE_MAPPING = {"arabic": "ara", "chinese": "zho", "english": "eng"}


app = typer.Typer()


@app.command()
def download():
    """Download the dataset from Mendeley."""
    url = "https://data.mendeley.com/public-files/datasets/zmycy7t9h9/files/b078e1c4-f7a4-4427-be7f-9389967831ef/file_downloaded"
    subprocess.run(["wget", url, "-O", "ontonotes.zip"])
    subprocess.run(["unzip", "ontonotes.zip"])
    subprocess.run(["rm", "ontonotes.zip"])


_ARABIC_MARKS = re.compile("[\u0640\u064b-\u065f\u0670`]")
_BUCKWALTER_LEFTOVERS = str.maketrans({"{": "\u0627", "V": "\u06a4"})
_BRACKETS = {"-LRB-": "(", "-RRB-": ")", "-LCB-": "{", "-RCB-": "}", "-LSB-": "[", "-RSB-": "]"}


def arabic_surface(words: list[str], tags: list[str]) -> tuple[list[str], list[str]]:
    """Plain Arabic words and their tags from OntoNotes Arabic `vocalized#lemma#unvocalized#morphology` tokens.

    Keeps the Arabic-script field, drops vowel marks and tatweel, maps Buckwalter leftovers (`{` alef wasla,
    `` ` `` dagger alef, `V` veh), and glues split clitics back on (`wa-` + `-qAl`; `li-` + `Al-` is written `ll`); a
    glued word takes the entity of its first tagged piece, `B-` if any piece begins it.
    """
    out_words: list[str] = []
    out_tags: list[str] = []
    pieces: list[tuple[str, str]] = []

    def flush() -> None:
        text = "".join(word for word, _ in pieces)
        if len(pieces) > 1:
            text = re.sub("^(\u0648?|\u0641?)\u0644\u0627\u0644", "\\1\u0644\u0644", text)
        entity = next((tag for _, tag in pieces if tag != "O"), "O")
        if entity != "O" and any(tag.startswith("B-") for _, tag in pieces):
            entity = "B-" + entity[2:]
        out_words.append(text)
        out_tags.append(entity)
        pieces.clear()

    joins_next = False
    for raw, tag in zip(words, tags, strict=True):
        surface = raw.split("#", 1)[0]
        clitic = surface not in _BRACKETS and len(surface) > 1
        if pieces and not joins_next and not (clitic and surface.startswith("-")):
            flush()
        joins_next = clitic and surface.endswith("-")
        word = _BRACKETS.get(surface) or _ARABIC_MARKS.sub("", surface).translate(_BUCKWALTER_LEFTOVERS) or surface
        pieces.append((word.strip("-") if clitic else word, tag))
    if pieces:
        flush()
    return out_words, out_tags


@app.command()
def format(
    in_dir: Annotated[
        Path,
        typer.Argument(
            help="Path to the input directory containing a directories train, val and test each with the jsonl files"
        ),
    ],
    out_dir: Annotated[
        Path, typer.Argument(help="Path to the output directory to create a dataset broken down by language")
    ],
):
    """Format a file into a Parquet file NERD dataset."""
    # make sure all modes exist
    for mode in MODE_MAPPING:
        assert (in_dir / mode).exists(), (
            f"{mode} does not exist in {in_dir}. Example input: $HOME/data/ner/raw/conll-2012/v4/data"
        )

    for lang_dir, lang in LANGUAGE_MAPPING.items():
        for mode_dir, mode in MODE_MAPPING.items():
            logger.info(f"Formatting {lang} {mode}")
            conll_dir = in_dir / mode_dir / "data" / lang_dir / "annotations"
            conll_files = sorted(conll_dir.glob("**/*gold_conll"))
            data = []
            for conll_file in tqdm(conll_files):
                for sent in Ontonotes().sentence_iterator(conll_file):
                    sent: OntonotesSentence = sent
                    words, tags = (
                        arabic_surface(sent.words, sent.named_entities)
                        if lang == "ara"
                        else (sent.words, sent.named_entities)
                    )
                    md5 = get_sentence_hash(words)
                    data.append(
                        {
                            "dataset": DATASET_NAME,
                            "doc_id": sent.document_id,
                            "md5": md5,
                            "tokens": words,
                            "tags": tags,
                            "language": lang,
                        }
                    )
            df = pd.DataFrame(data)
            sub_out_dir = out_dir / f"{DATASET_NAME}-{lang}"
            sub_out_dir.mkdir(parents=True, exist_ok=True)
            df.to_parquet(sub_out_dir / f"{mode}.parquet", index=False)


_NAMED_ENTITY_TAGS = [
    "O",  # out of named entity
    "B-PERSON",
    "I-PERSON",
    "B-NORP",
    "I-NORP",
    "B-FAC",  # FACILITY
    "I-FAC",
    "B-ORG",  # ORGANIZATION
    "I-ORG",
    "B-GPE",
    "I-GPE",
    "B-LOC",
    "I-LOC",
    "B-PRODUCT",
    "I-PRODUCT",
    "B-DATE",
    "I-DATE",
    "B-TIME",
    "I-TIME",
    "B-PERCENT",
    "I-PERCENT",
    "B-MONEY",
    "I-MONEY",
    "B-QUANTITY",
    "I-QUANTITY",
    "B-ORDINAL",
    "I-ORDINAL",
    "B-CARDINAL",
    "I-CARDINAL",
    "B-EVENT",
    "I-EVENT",
    "B-WORK_OF_ART",
    "I-WORK_OF_ART",
    "B-LAW",
    "I-LAW",
    "B-LANGUAGE",
    "I-LANGUAGE",
]

ENTITY_TAG_LOOKUP = {k: v for k, v in enumerate(_NAMED_ENTITY_TAGS)}

_POS_TAGS = {
    "english_v4": [
        "XX",  # missing
        "``",
        "$",
        "''",
        ",",
        "-LRB-",  # (
        "-RRB-",  # )
        ".",
        ":",
        "ADD",
        "AFX",
        "CC",
        "CD",
        "DT",
        "EX",
        "FW",
        "HYPH",
        "IN",
        "JJ",
        "JJR",
        "JJS",
        "LS",
        "MD",
        "NFP",
        "NN",
        "NNP",
        "NNPS",
        "NNS",
        "PDT",
        "POS",
        "PRP",
        "PRP$",
        "RB",
        "RBR",
        "RBS",
        "RP",
        "SYM",
        "TO",
        "UH",
        "VB",
        "VBD",
        "VBG",
        "VBN",
        "VBP",
        "VBZ",
        "WDT",
        "WP",
        "WP$",
        "WRB",
    ],  # 49
    "english_v12": [
        "XX",  # misssing
        "``",
        "$",
        "''",
        "*",
        ",",
        "-LRB-",  # (
        "-RRB-",  # )
        ".",
        ":",
        "ADD",
        "AFX",
        "CC",
        "CD",
        "DT",
        "EX",
        "FW",
        "HYPH",
        "IN",
        "JJ",
        "JJR",
        "JJS",
        "LS",
        "MD",
        "NFP",
        "NN",
        "NNP",
        "NNPS",
        "NNS",
        "PDT",
        "POS",
        "PRP",
        "PRP$",
        "RB",
        "RBR",
        "RBS",
        "RP",
        "SYM",
        "TO",
        "UH",
        "VB",
        "VBD",
        "VBG",
        "VBN",
        "VBP",
        "VBZ",
        "VERB",
        "WDT",
        "WP",
        "WP$",
        "WRB",
    ],  # 51
    "chinese_v4": [
        "X",  # missing
        "AD",
        "AS",
        "BA",
        "CC",
        "CD",
        "CS",
        "DEC",
        "DEG",
        "DER",
        "DEV",
        "DT",
        "ETC",
        "FW",
        "IJ",
        "INF",
        "JJ",
        "LB",
        "LC",
        "M",
        "MSP",
        "NN",
        "NR",
        "NT",
        "OD",
        "ON",
        "P",
        "PN",
        "PU",
        "SB",
        "SP",
        "URL",
        "VA",
        "VC",
        "VE",
        "VV",
    ],  # 36
}

# --------------------------------------------------------------------------------------------------------
# The CoNLL(2012) file reader
# Modified the original code to get rid of extra package dependency.
# Original code: https://github.com/allenai/allennlp-models/blob/main/allennlp_models/common/ontonotes.py


class OntonotesSentence:
    """A class representing the annotations available for a single CONLL formatted sentence.

    # Parameters
    document_id : `str`
        This is a variation on the document filename
    sentence_id : `int`
        The integer ID of the sentence within a document.
    words : `list[str]`
        This is the tokens as segmented/tokenized in the bank.
    pos_tags : `list[str]`
        This is the Penn-Treebank-style part of speech. When parse information is missing,
        all parts of speech except the one for which there is some sense or proposition
        annotation are marked with a XX tag. The verb is marked with just a VERB tag.
    parse_tree : `nltk.Tree`
        An nltk Tree representing the parse. It includes POS tags as pre-terminal nodes.
        When the parse information is missing, the parse will be `None`.
    predicate_lemmas : `list[Optional[str]]`
        The predicate lemma of the words for which we have semantic role
        information or word sense information. All other indices are `None`.
    predicate_framenet_ids : `list[Optional[int]]`
        The PropBank frameset ID of the lemmas in `predicate_lemmas`, or `None`.
    word_senses : `list[Optional[float]]`
        The word senses for the words in the sentence, or `None`. These are floats
        because the word sense can have values after the decimal, like `1.1`.
    speakers : `list[Optional[str]]`
        The speaker information for the words in the sentence, if present, or `None`
        This is the speaker or author name where available. Mostly in Broadcast Conversation
        and Web Log data. When not available the rows are marked with an "-".
    named_entities : `list[str]`
        The BIO tags for named entities in the sentence.
    srl_frames : `list[tuple[str, list[str]]]`
        A dictionary keyed by the verb in the sentence for the given
        Propbank frame labels, in a BIO format.
    coref_spans : `Set[TypedSpan]`
        The spans for entity mentions involved in coreference resolution within the sentence.
        Each element is a tuple composed of (cluster_id, (start_index, end_index)). Indices
        are `inclusive`.
    """

    def __init__(
        self,
        document_id: str,
        sentence_id: int,
        words: list[str],
        pos_tags: list[str],
        parse_tree: str | None,
        predicate_lemmas: list[str | None],
        predicate_framenet_ids: list[str | None],
        word_senses: list[float | None],
        speakers: list[str | None],
        named_entities: list[str],
        srl_frames: list[tuple[str, list[str]]],
        coref_spans,
    ) -> None:

        self.document_id = document_id
        self.sentence_id = sentence_id
        self.words = words
        self.pos_tags = pos_tags
        self.parse_tree = parse_tree
        self.predicate_lemmas = predicate_lemmas
        self.predicate_framenet_ids = predicate_framenet_ids
        self.word_senses = word_senses
        self.speakers = speakers
        self.named_entities = named_entities
        self.srl_frames = srl_frames
        self.coref_spans = coref_spans


class Ontonotes:
    """Reads OntoNotes v5.0 data in the CoNLL 2011/2012 shared-task format.

    This `DatasetReader` is designed to read in the English OntoNotes v5.0 data
    in the format used by the CoNLL 2011/2012 shared tasks. In order to use this
    Reader, you must follow the instructions provided [here (v12 release):]
    (https://cemantix.org/data/ontonotes.html), which will allow you to download
    the CoNLL style annotations for the  OntoNotes v5.0 release -- LDC2013T19.tgz
    obtained from LDC.
    Once you have run the scripts on the extracted data, you will have a folder
    structured as follows:
    ```
    conll-formatted-ontonotes-5.0/
     ── data
       ├── development
           └── data
               └── english
                   └── annotations
                       ├── bc
                       ├── bn
                       ├── mz
                       ├── nw
                       ├── pt
                       ├── tc
                       └── wb
       ├── test
           └── data
               └── english
                   └── annotations
                       ├── bc
                       ├── bn
                       ├── mz
                       ├── nw
                       ├── pt
                       ├── tc
                       └── wb
       └── train
           └── data
               └── english
                   └── annotations
                       ├── bc
                       ├── bn
                       ├── mz
                       ├── nw
                       ├── pt
                       ├── tc
                       └── wb
    ```
    The file path provided to this class can then be any of the train, test or development
    directories(or the top level data directory, if you are not utilizing the splits).
    The data has the following format, ordered by column.
    1.  Document ID : `str`
        This is a variation on the document filename
    2.  Part number : `int`
        Some files are divided into multiple parts numbered as 000, 001, 002, ... etc.
    3.  Word number : `int`
        This is the word index of the word in that sentence.
    4.  Word : `str`
        This is the token as segmented/tokenized in the Treebank. Initially the `*_skel` file
        contain the placeholder [WORD] which gets replaced by the actual token from the
        Treebank which is part of the OntoNotes release.
    5.  POS Tag : `str`
        This is the Penn Treebank style part of speech. When parse information is missing,
        all part of speeches except the one for which there is some sense or proposition
        annotation are marked with a XX tag. The verb is marked with just a VERB tag.
    6.  Parse bit : `str`
        This is the bracketed structure broken before the first open parenthesis in the parse,
        and the word/part-of-speech leaf replaced with a `*`. When the parse information is
        missing, the first word of a sentence is tagged as `(TOP*` and the last word is tagged
        as `*)` and all intermediate words are tagged with a `*`.
    7.  Predicate lemma : `str`
        The predicate lemma is mentioned for the rows for which we have semantic role
        information or word sense information. All other rows are marked with a "-".
    8.  Predicate Frameset ID : `int`
        The PropBank frameset ID of the predicate in Column 7.
    9.  Word sense : `float`
        This is the word sense of the word in Column 3.
    10. Speaker/Author : `str`
        This is the speaker or author name where available. Mostly in Broadcast Conversation
        and Web Log data. When not available the rows are marked with an "-".
    11. Named Entities : `str`
        These columns identifies the spans representing various named entities. For documents
        which do not have named entity annotation, each line is represented with an `*`.
    12. Predicate Arguments : `str`
        There is one column each of predicate argument structure information for the predicate
        mentioned in Column 7. If there are no predicates tagged in a sentence this is a
        single column with all rows marked with an `*`.
    -1. Co-reference : `str`
        Co-reference chain information encoded in a parenthesis structure. For documents that do
         not have co-reference annotations, each line is represented with a "-".
    """

    def dataset_document_iterator(self, file_path: str) -> Iterator[list[OntonotesSentence]]:
        """An iterator over CONLL formatted files which yields documents.

        Regardless of the number of document annotations in a particular file. This is useful
        for conll data which has been preprocessed, such as the preprocessing which
        takes place for the 2012 CONLL Coreference Resolution task.
        """
        with open(file_path, encoding="utf8") as open_file:
            conll_rows = []
            document: list[OntonotesSentence] = []
            for line in open_file:
                line = line.strip()
                if line != "" and not line.startswith("#"):
                    # Non-empty line. Collect the annotation.
                    conll_rows.append(line)
                else:
                    if conll_rows:
                        document.append(self._conll_rows_to_sentence(conll_rows))
                        conll_rows = []
                if line.startswith("#end document"):
                    yield document
                    document = []
            if document:
                # Collect any stragglers or files which might not
                # have the '#end document' format for the end of the file.
                yield document

    def sentence_iterator(self, file_path: str) -> Iterator[OntonotesSentence]:
        """An iterator over the sentences in an individual CONLL formatted file."""
        for document in self.dataset_document_iterator(file_path):
            yield from document

    def _conll_rows_to_sentence(self, conll_rows: list[str]) -> OntonotesSentence:
        document_id: str | None = None
        sentence_id: int | None = None
        # The words in the sentence.
        sentence: list[str] = []
        # The pos tags of the words in the sentence.
        pos_tags: list[str] = []
        # the pieces of the parse tree.
        parse_pieces: list[str | None] = []
        # The lemmatised form of the words in the sentence which
        # have SRL or word sense information.
        predicate_lemmas: list[str | None] = []
        # The FrameNet ID of the predicate.
        predicate_framenet_ids: list[str | None] = []
        # The sense of the word, if available.
        word_senses: list[float | None] = []
        # The current speaker, if available.
        speakers: list[str | None] = []

        verbal_predicates: list[str] = []
        span_labels: list[list[str]] = []
        current_span_labels: list[str | None] = []

        # Cluster id -> list of (start_index, end_index) spans.
        clusters: defaultdict[int, list[tuple[int, int]]] = defaultdict(list)
        # Cluster id -> list of start_indices which are open for this id.
        coref_stacks: defaultdict[int, list[int]] = defaultdict(list)

        for index, row in enumerate(conll_rows):
            conll_components = row.split()

            document_id = conll_components[0]
            sentence_id = int(conll_components[1])
            word = conll_components[3]
            pos_tag = conll_components[4]
            parse_piece = conll_components[5]

            # Replace brackets in text and pos tags
            # with a different token for parse trees.
            if pos_tag != "XX" and word != "XX":
                if word == "(":
                    parse_word = "-LRB-"
                elif word == ")":
                    parse_word = "-RRB-"
                else:
                    parse_word = word
                if pos_tag == "(":
                    pos_tag = "-LRB-"
                if pos_tag == ")":
                    pos_tag = "-RRB-"
                (left_brackets, right_hand_side) = parse_piece.split("*")
                # only keep ')' if there are nested brackets with nothing in them.
                right_brackets = right_hand_side.count(")") * ")"
                parse_piece = f"{left_brackets} ({pos_tag} {parse_word}) {right_brackets}"
            else:
                # There are some bad annotations in the CONLL data.
                # They contain no information, so to make this explicit,
                # we just set the parse piece to be None which will result
                # in the overall parse tree being None.
                parse_piece = None

            lemmatised_word = conll_components[6]
            framenet_id = conll_components[7]
            word_sense = conll_components[8]
            speaker = conll_components[9]

            if not span_labels:
                # If this is the first word in the sentence, create
                # empty lists to collect the NER and SRL BIO labels.
                # We can't do this upfront, because we don't know how many
                # components we are collecting, as a sentence can have
                # variable numbers of SRL frames.
                span_labels = [[] for _ in conll_components[10:-1]]
                # Create variables representing the current label for each label
                # sequence we are collecting.
                current_span_labels = [None for _ in conll_components[10:-1]]

            self._process_span_annotations_for_word(conll_components[10:-1], span_labels, current_span_labels)

            # If any annotation marks this word as a verb predicate,
            # we need to record its index. This also has the side effect
            # of ordering the verbal predicates by their location in the
            # sentence, automatically aligning them with the annotations.
            word_is_verbal_predicate = any("(V" in x for x in conll_components[11:-1])
            if word_is_verbal_predicate:
                verbal_predicates.append(word)

            self._process_coref_span_annotations_for_word(conll_components[-1], index, clusters, coref_stacks)

            sentence.append(word)
            pos_tags.append(pos_tag)
            parse_pieces.append(parse_piece)
            predicate_lemmas.append(lemmatised_word if lemmatised_word != "-" else None)
            predicate_framenet_ids.append(framenet_id if framenet_id != "-" else None)
            word_senses.append(float(word_sense) if word_sense != "-" else None)
            speakers.append(speaker if speaker != "-" else None)

        named_entities = span_labels[0]
        srl_frames = [
            (predicate, labels) for predicate, labels in zip(verbal_predicates, span_labels[1:], strict=False)
        ]

        complete_pieces = [piece for piece in parse_pieces if piece is not None]
        parse_tree = "".join(complete_pieces) if len(complete_pieces) == len(parse_pieces) else None
        if document_id is None or sentence_id is None:
            raise ValueError("A CONLL sentence needs at least one row")
        coref_span_tuples = {(cluster_id, span) for cluster_id, span_list in clusters.items() for span in span_list}
        return OntonotesSentence(
            document_id,
            sentence_id,
            sentence,
            pos_tags,
            parse_tree,
            predicate_lemmas,
            predicate_framenet_ids,
            word_senses,
            speakers,
            named_entities,
            srl_frames,
            coref_span_tuples,
        )

    @staticmethod
    def _process_coref_span_annotations_for_word(
        label: str,
        word_index: int,
        clusters: defaultdict[int, list[tuple[int, int]]],
        coref_stacks: defaultdict[int, list[int]],
    ) -> None:
        """Add a coref label to the open span(s), complete span(s), or ignore it.

        For a given coref label, add it to a currently open span(s), complete a span(s) or
        ignore it, if it is outside of all spans. This method mutates the clusters and coref_stacks
        dictionaries.
        # Parameters
        label : `str`
            The coref label for this word.
        word_index : `int`
            The word index into the sentence.
        clusters : `DefaultDict[int, list[tuple[int, int]]]`
            A dictionary mapping cluster ids to lists of inclusive spans into the
            sentence.
        coref_stacks : `DefaultDict[int, list[int]]`
            Stacks for each cluster id to hold the start indices of active spans (spans
            which we are inside of when processing a given word). Spans with the same id
            can be nested, which is why we collect these opening spans on a stack, e.g:
            [Greg, the baker who referred to [himself]_ID1 as 'the bread man']_ID1
        """
        if label != "-":
            for segment in label.split("|"):
                # The conll representation of coref spans allows spans to
                # overlap. If spans end or begin at the same word, they are
                # separated by a "|".
                if segment[0] == "(":
                    # The span begins at this word.
                    if segment[-1] == ")":
                        # The span begins and ends at this word (single word span).
                        cluster_id = int(segment[1:-1])
                        clusters[cluster_id].append((word_index, word_index))
                    else:
                        # The span is starting, so we record the index of the word.
                        cluster_id = int(segment[1:])
                        coref_stacks[cluster_id].append(word_index)
                else:
                    # The span for this id is ending, but didn't start at this word.
                    # Retrieve the start index from the document state and
                    # add the span to the clusters for this id.
                    cluster_id = int(segment[:-1])
                    start = coref_stacks[cluster_id].pop()
                    clusters[cluster_id].append((start, word_index))

    @staticmethod
    def _process_span_annotations_for_word(
        annotations: list[str],
        span_labels: list[list[str]],
        current_span_labels: list[str | None],
    ) -> None:
        """Compute and append the BIO tag for each label type of a single word.

        Given a sequence of different label types for a single word and the current
        span label we are inside, compute the BIO tag for each label and append to a list.

        # Parameters
        annotations : `list[str]`
            A list of labels to compute BIO tags for.
        span_labels : `list[list[str]]`
            A list of lists, one for each annotation, to incrementally collect
            the BIO tags for a sequence.
        current_span_labels : `list[Optional[str]]`
            The currently open span per annotation type, or `None` if there is no open span.
        """
        for annotation_index, annotation in enumerate(annotations):
            # strip all bracketing information to
            # get the actual propbank label.
            label = annotation.strip("()*")

            current = current_span_labels[annotation_index]
            if "(" in annotation:
                # Entering into a span for a particular semantic role label.
                # We append the label and set the current span for this annotation.
                bio_label = "B-" + label
                span_labels[annotation_index].append(bio_label)
                current_span_labels[annotation_index] = label
            elif current is not None:
                # If there's no '(' token, but the current_span_label is not None,
                # then we are inside a span.
                bio_label = "I-" + current
                span_labels[annotation_index].append(bio_label)
            else:
                # We're outside a span.
                span_labels[annotation_index].append("O")
            # Exiting a span, so we reset the current span label for this annotation.
            if ")" in annotation:
                current_span_labels[annotation_index] = None


if __name__ == "__main__":
    app()
