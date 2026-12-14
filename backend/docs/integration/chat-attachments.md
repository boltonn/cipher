# Chat attachments (scans, long files, upload as a dataset): integration notes

**Built** 2026-12-14. How it works: [chat-agent.md § 4b](../chat-agent.md#4b-attached-files).

## What it adds
Like a normal chat app, attachments live in memory and go into the model's context (no datasets, no embedding),
sized to the model's window, with Claude prompt caching on. Files attached in chat are typed with the app's `filetype` / `filetype_group`, scanned pages are read by OCR
(and shown as pictures to models that see images), tables arrive as markdown, and long files are read in
parts with `read_attachment`. The composer chip says what the model will get before sending, and files that
belong in a dataset can be uploaded as a new one (stored under `UPLOADS_URI`, staging queued).

## Requires in the target
- Chat attachments as history step (`agent/attachments.py`, `ProcessHistory(read_attachments)`), `search_faces` /
  `search_images(attachment=N)`.
- filetyper (`MagicNumberFilterTyper`), pyocr with Indra OCR (`pyocr.indra.IndraOcr`, `pyocr.pages`), pytabular
  (`open_table`), kreuzberg ≥ 4.9 (`PageConfig`, `ImageExtractionConfig`).
- Run plans (`enrichment_run` with `plan_id`, `STAGING_RUN`, `cipher worker`) and `cipher load-files`.
- Frontend: Kokonut `ai-prompt.tsx`, `apiClient` with `suppressErrorToast`, `humanErrorMessage`, `Alert` success variant.

## Data model
None (no migration).

## Files
- **schemas** `cipher/schemas/interaction/chat.py`: `AttachmentReading`. `ingestion/dataset.py`: `DatasetUploadResult`.
- **API**
  - `agent/attachments.py`: rewritten. Copy whole (`typed_attachment`, `attachment_content`, `attachment_reading`,
    `up_front_chars`, `text_from`, `read_attachments`).
  - `agent/provider.py`: `AnthropicModel(..., settings=AnthropicModelSettings(anthropic_cache=True))`.
  - `agent/deps.py`: `Attachment` gains `filetype`, `filetype_group`; `is_image` = `filetype_group == "image"`.
  - `agent/tools.py`: new `read_attachment(number, start_offset)`. `agent/core.py`: registered with
    `_with_attachment` prepare; the INSTRUCTIONS line on attachments says how to read on.
  - `routes/chat.py`: `POST /chat/attachments/preview` (multipart `file`, optional form `model`, 15 MB) + `_context_window`.
  - `routes/datasets.py`: `POST /datasets/uploads` (multipart `files`, form `name`, `description`) + `_store_uploads`.
    `routes/runs.py`: `_plan_steps` renamed `plan_step_rows` (imported by datasets).
  - `settings.py`: `UPLOADS_URI` (default `~/data/cipher/uploads`), `MAX_UPLOAD_GIB` (default 5).
  - `api/pyproject.toml`: `pyocr[indra]` dependency.
- **frontend**
  - new `features/chat/components/attachment-reading.tsx` (`AttachmentIcon`, `AttachmentReadingLine`),
    `features/datasets/components/dataset-upload-dialog.tsx`, `features/files/components/filetype-group-icon.tsx`
    (shared `FiletypeGroupIcon`, now also used by `features/emails/components/email-attachments.tsx`).
  - `features/chat/lib/attachments.ts`: archives in `ATTACHMENT_ACCEPT`, `attachmentKey`, `canAttach`,
    `toFileParts(files, readingOf)` puts `{filetype, filetypeGroup}` under `providerMetadata.cipher`.
  - new `features/chat/hooks/use-attachment-reading.ts` (`useAttachmentReading`, `useChatModel`). `features/chat/types.ts`:
    `AttachmentReading`.
  - new `components/kokonutui/ai-attachment.tsx` (Kokonut registry `ai-attachment`, recoloured to tokens; CIPHER
    edits: `badge`, page grid capped at 24, plurals) and `features/chat/components/attachment-viewer.tsx`.
  - `features/chat/components/cited-answer.tsx`: `[attachment N, page P]` marks → chips opening the viewer;
    `chat-messages.tsx` passes the conversation's file parts and `isReading` to the card.
  - `components/kokonutui/ai-prompt.tsx`: CIPHER props `attachmentIcon`, `attachmentDetail` on the chip.
  - `features/chat/components/chat-input.tsx`: wires both, the upload dialog, and leaves out unreadable files.
  - `features/chat/components/message-attachments.tsx`: documents as the AI Attachment card, pictures as thumbnails.
  - `features/datasets/api.ts`: `useUploadDataset`; `types.ts`: `DatasetUploadSchema`, `DatasetUploadResult`.
  - `features/chat/lib/tool-labels.ts`: `read_attachment` label.
- **docs** `docs/chat-agent.md` § 4b.

## Config, services, dependencies
- `UPLOADS_URI`: a folder or `s3://bucket/prefix` that **workers can read** (staging reads from it).
- Indra OCR weights in the Hugging Face cache or `INDRA_OCR_MODEL_DIR` (`make download-indra` in analytics/pyocr).
- Install `indra-ocr` into the API environment (`uv lock`, then for a mixed CPU/GPU venv
  `uv pip install --offline --no-deps indra-ocr==1.1.2` rather than a plain sync).

## Order
1. Schemas, then `deps.py`, `attachments.py`, tools/core (chat keeps working: no frontend change needed).
2. Preview route; frontend chip (`attachment-reading.tsx`, AIPrompt props, chat-input).
3. Settings + upload route; upload dialog.

## Check it works
- `uv run --no-sync pytest api/tests/test_chat_attachments.py`.
- `curl -F file=@scan.pdf localhost:8000/chat/attachments/preview` → `"scannedPageCount": 1`, `charCount` > 0.
- Attach a scanned PDF, a CSV and a `.zip` in chat: chips read "1 scanned page", "N characters" (table icon), and
  "Archive · Add as dataset"; sending leaves the zip out with a toast.
- Upload as a dataset → files under `UPLOADS_URI/<id>/`, a queued `staging` plan on `/datasets/<id>/processing`.

## Gotchas
- Indra runs in spawned worker processes: any script that calls the reader needs an `if __name__ == "__main__"`
  guard, or each worker re-runs it (and OCR fails).
- `providerMetadata.cipher` is ignored by pydantic-ai's adapter (it reads only `pydantic_ai`); keep it that way.
- Any signed-in user can upload a dataset and queue its staging (as anyone can create a deck); analytics stay admin-queued.
- Axios with the JSON default header turns `FormData` into JSON: multipart calls must set `Content-Type: multipart/form-data`.
