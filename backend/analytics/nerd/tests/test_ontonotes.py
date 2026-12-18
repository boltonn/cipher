"""OntoNotes Arabic tokens to plain Arabic words."""

from nerd.data.ontonotev5 import arabic_surface


def test_marks_dropped_and_clitics_glued() -> None:
    words = [
        "وَ-#clitics#w#wa-",
        "-بَغْدادَ#bagodAd#bgdAd#-bagodAd+a",
        "-LRB-#DEFAULT#(#(",
        "لِ-#clitics#l#li-",
        "-العُمّالِ#EAmil#AlEmAl#-Al+Eum~Al+i",
        "إِلَي-#<ilaY#<ly#<ilay-",
        "-َّ#clitics#nullp#-~a",
        "-RRB-#DEFAULT#)#)",
    ]
    tags = ["O", "B-GPE", "O", "O", "O", "O", "O", "O"]
    assert arabic_surface(words, tags) == (["وبغداد", "(", "للعمال", "إلي", ")"], ["B-GPE", "O", "O", "O", "O"])


def test_entity_inside_keeps_inside_tag() -> None:
    words = ["مَدِينَةِ#madiynap#mdynp#madiyn+ap+i", "Vِيينّا#viyn~A#fyynA#Viyin~A"]
    assert arabic_surface(words, ["B-GPE", "I-GPE"]) == (["مدينة", "ڤيينا"], ["B-GPE", "I-GPE"])
