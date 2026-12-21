# pyparse

Readers for message and record formats -- email (`.eml`, Outlook `.msg`), calendar (`.ics`),
contacts (`.vcf`), HTML -- into `cipher-schemas` models, and the images embedded in documents. Document
text goes through xberg and archives through pyarchive; pyparse doesn't do either.

## Design

- **Functions, not classes.** Each format exposes `parse_*(source, *, ...)`, plus `iter_*` for
  files holding many records. Nothing is constructed per call; the one costly helper (a
  `FileTyper`, ~30 ms to build) is shared per process (`pyparse.children.shared_file_typer`).
- **Typed, keyword arguments.** Everything after the source is keyword-only; options that
  shape *how* to read travel in one model (`EmailOptions`), separate from the input.
- **Children go to a sink.** Attachments, winmail.dat contents and inline HTML images are
  handed to a `ChildSink` (`(*, data, filename) -> FileBase`); the parser never decides where
  bytes are stored. Default `describe_only` types and hashes them; `DirectorySink` writes them
  to a folder; the cipher email step's sink writes into the output store with `path` =
  `<email path>/<filename>` (where it was found).
- **Dispatch by filetyper name.** `parse_email(source, filetype=...)` picks the reader from
  `READERS` (`SUPPORTED_FILETYPES` derives from it).
- **Logging, not printing.** Skipped parts (no payload, undecodable inline image, unmapped vCard
  field) log via loguru; progress bars belong to the loops that call pyparse (the cipher steps).

| Format | Entry points | Extra |
|---|---|---|
| Email | `parse_email(source, *, filetype, sink, options)`, `parse_eml`, `parse_msg` | `email` |
| Calendar | `parse_events(file, *, encoding)`, `iter_events(stream, *, encoding)` | -- |
| Contacts | `parse_contacts(file, *, encoding)`, `iter_contacts(stream, *, encoding)` | `contacts` |
| HTML | `html_to_text`, `sanitize_html(*, config)`, `extract_links(*, replacement_tag)`, `parse_html(*, method, sink)` | `html` |
| Document images | `iter_embedded_images(data, *, filetype, min_side, max_images, max_page_share)` | `document` |

```python
from pyparse.children import DirectorySink
from pyparse.parsers.email import EmailOptions, parse_email

email = parse_email(raw, filetype="eml", sink=DirectorySink(out_dir=out), options=EmailOptions(sanitize_html=True))
```

Email specifics live beside the reader: S/MIME (`smime.py`), TNEF / winmail.dat (`winmail.py`),
RTF bodies (`rtf.py`), quoted replies (`quotes.py`), subjects (`subjects.py`), the
cross-mailbox message key (`meaningful_hash.py`), embedded Outlook items (`msg_embedded.py`).

## Document images

`pyparse.parsers.document.iter_embedded_images` yields each distinct image in a PDF, OOXML (docx, dotx,
pptx, xlsx, xlsb), OpenDocument (odt, ods, odp) or legacy Office (doc, ppt, xls) file with where it is
used (`location`). kreuzberg returns no images for the legacy formats and no placement for any, hence this
reader:

- **OOXML**: `*/media/*`, located by the part whose `.rels` points at it; a header, footer, slide master
  or layout wins over the body. **OpenDocument**: `Pictures/*` in `styles.xml` (headers, master pages) or
  `content.xml`.
- **PDF** (pypdfium2): image objects by page; JPEG streams as stored, others rendered to PNG. An image
  covering most of its page is the page (a scan) and is left out.
- **doc / ppt / xls** (olefile): Office Art picture records (BLIPs) found by scanning the `Data` /
  `WordDocument`, `Pictures` and workbook drawing-group (BIFF `MSODRAWINGGROUP` + `CONTINUE`) streams;
  metafiles are inflated.
- **EMF / WMF** become PNG: the largest bitmap record inside, else LibreOffice headless (`soffice`) with
  the page trimmed to the drawing. No `soffice` → `MissingToolError` naming the package
  (`libreoffice-draw`; Rocky / RHEL 9 AppStream has it, RHEL 10 drops it).
- Left out: images under `min_side`, one colour, 1-bit, JPEG XR, PICT, SVG; repeats (by bytes) come out once.
