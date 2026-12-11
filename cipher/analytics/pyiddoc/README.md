# pyiddoc

Identity documents: passports, ID cards, residence permits, visas. The design is in
[docs/proposals/identity-documents.md](../../docs/proposals/identity-documents.md). This package holds
the **machine-readable zone (MRZ)** reader and a caption-based reader for the **printed zone**. It has no
models and no dependencies beyond pydantic.

```python
from pyiddoc import find, parse

result = parse(["P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<", "L898902C36UTO7408122F1204159ZE184226B<<<<<10"])
result.surname, result.given_names, result.date_of_birth.to_date(), result.is_valid
[(c.check, c.digit, c.computed, c.is_valid) for c in result.checks]

for zone in find(ocr_text):  # every MRZ in a page of OCR text
    ...
```

## Layouts

| Format | Lines | Documents | Checks |
|---|---|---|---|
| `td1` | 3 × 30 | ID cards, residence permits | number, birth, expiry, composite |
| `td2` | 2 × 36 | older ID cards, some permits | number, birth, expiry, composite |
| `td3` | 2 × 44 | passports | number, birth, expiry, personal number, composite |
| `mrv_a` / `mrv_b` | 2 × 44 / 2 × 36 | visas | number, birth, expiry (visas have no composite) |
| `fra_id` | 2 × 36 | French national ID card before 2021 (not ICAO) | number, birth, both lines |

The source is ICAO Doc 9303 parts 3–7. Long document numbers in TD1 and TD2 continue in the optional
data and are joined back together.

## Every check is kept

`MrzResult.checks` lists each check with its line, the character range it covers, where the printed
digit sits, the printed digit and the computed one. A reviewer can see that the date of birth (and so
the composite) fails, not only that "the MRZ is invalid". `is_valid` is true only when every check
passes.

## OCR repair

Each change is recorded in `MrzResult.repairs` (line, position, what was read, what it became).
`lines_read` keeps the text as the OCR read it.

1. **Position kinds.** Letters in digit-only positions (dates, check digits) become their look-alike
   digit (O→0, I→1, S→5, B→8 …), and digits in letter-only positions (country codes, sex) the reverse.
2. **Fillers.** A `<` read as K, C or E inside a run of fillers in the name becomes `<` again. Lines
   whose trailing fillers were dropped are padded back to length.
3. **Numbers.** In document numbers and optional data, look-alikes (0/O, 1/I, 2/Z, 5/S, 8/B) are
   swapped only when exactly one smallest change makes every check over the number pass. Otherwise
   the number stays as read, with its failed checks.

## Dates and names

- **Dates** are `PartialDate`. A `<<` for an unknown day or month stays unknown, and `to_date()` is
  None unless the whole date is known.
- **Birth years** later than the current year are read as 19xx. **Expiry years** from 70 on are read
  as 19xx.
- `is_name_truncated` is set when the name fills its whole field, so it may have been cut.

## National rules

These live in `countries.py`, one entry each, with its source. Rules not yet confirmed on a real
document have `is_verified=False`.

| Rule | What it does | Verified |
|---|---|---|
| `D` → `DEU` | Germany's country code | yes (ICAO 9303 part 3) |
| `fra_id` layout | French national ID card before 2021 | the published example passes every check |
| `rus_internal_passport` | `PN` + `RUS`: decodes the one-letter-per-Cyrillic-letter name alphabet; reads the series digit, date of issue and department code from the optional data | **no**, needs a real document |

## Printed fields without a model

`read_printed(lines)` reads the printed zone from OCR lines in reading order. Documents caption every
field, usually in the issuing language and English ("Nom / Surname"), so a caption gives its value:

- **Same line:** the value is the text after the caption, up to the next caption. That way two
  fields can share a line.
- **Next line:** used when the caption's line has no value and the next line holds no caption.
- **Bilingual captions:** captions joined by `/` count as one, and an English one decides the field.
  "Nom" is a surname in French but a given name in Catalan.
- **Garbled captions:** the OCR often garbles the second-language caption, so when a value contains a
  colon, only the text after the colon is kept.
- **Typing:** dates must parse (`parse_date`: `16.05.1960`, `16 MAY/MAI 60`, `12 ДЕК 1984`, ISO),
  sex must be M/F/X, and numbers must contain a digit.

Captions (`CAPTIONS`) are the ones real documents print, in the target languages and the EU's. They are
not tuned to the benchmark set. Fields printed without a caption (or in another column) are not
found; Gemma reads those.
