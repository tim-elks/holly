# Holly Appliance RAG

Private FastAPI service for indexing public appliance PDFs and answering grounded questions using Amazon Bedrock.

## Configuration

- `HOLLY_RAG_DATA`: persistent data directory (default `/data`)
- `AWS_REGION`: Bedrock region (default `eu-west-2`)
- `BEDROCK_EMBED_MODEL`: embedding model ID
- `BEDROCK_CHAT_MODEL`: chat model ID
- `HOLLY_RAG_MAX_PDF_BYTES`: maximum PDF download size

Configure AWS credentials through the host IAM role or a short-lived credential mechanism. Set `TELEGRAM_BOT_TOKEN` and comma-separated `TELEGRAM_ALLOWED_USER_IDS` to enable private Telegram polling. No credentials belong in this repository or image.

## API

- `GET /health`
- `GET /documents` returns indexing status and appliance metadata.
- `POST /ingest` with:

  ```json
  {
    "url": "https://.../manual.pdf",
    "appliance_type": "dishwasher",
    "manufacturer": "Bosch",
    "model": "SMV4ECX28G",
    "title": "Installation and use"
  }
  ```

  `model` and `title` are optional. `appliance_type` and `manufacturer` are required for new manuals so retrieval can isolate evidence from other appliance types.

- `PATCH /documents` accepts the same body to assign metadata and reindex an existing URL.
- `POST /chat` with `{"message":"How do I reset the dishwasher?"}`. Holly infers a unique appliance from the indexed catalogue and asks for clarification when multiple appliance profiles match. An optional `source_url` selects a specific manual explicitly.

Supported appliance types are strictly validated as `dishwasher`, `washer_dryer`, `washing_machine`, `tumble_dryer`, `fridge_freezer`, `oven`, `hob`, `microwave`, `coffee_machine`, and `other`. The dashboard supplies these through a dropdown; aliases and free-form appliance types are not accepted.

After deployment, older manuals appear with `needs_metadata=true`. Reindex them from the dashboard so their existing Chroma chunks receive appliance metadata. Do not delete the persistent RAG volume during this migration.

Set Bedrock's account/project data-retention mode to `none` in the configured region before production use. The service does not log prompts or document text.
