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
- `GET /documents`
- `POST /ingest` with `{"url":"https://.../manual.pdf"}`
- `POST /chat` with `{"message":"How do I reset this appliance?"}`

Set Bedrock's account/project data-retention mode to `none` in the configured region before production use. The service does not log prompts or document text.
