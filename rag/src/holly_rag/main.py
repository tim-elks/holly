import hashlib
import ipaddress
import json
import os
import socket
import sqlite3
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import boto3
import chromadb
import httpx
from fastapi import FastAPI, HTTPException, BackgroundTasks
from pypdf import PdfReader
from .schemas import ApplianceType, ChatRequest, DocumentUpdate, IngestRequest

DATA_PATH = Path(os.getenv("HOLLY_RAG_DATA", "/data"))
CHROMA_PATH = DATA_PATH / "chroma"
DB_PATH = DATA_PATH / "documents.db"
MAX_PDF_BYTES = int(os.getenv("HOLLY_RAG_MAX_PDF_BYTES", "52428800"))
AWS_REGION = os.getenv("AWS_REGION", "eu-west-2")
EMBED_MODEL = os.getenv("BEDROCK_EMBED_MODEL", "amazon.titan-embed-text-v2:0")
CHAT_MODEL = os.getenv("BEDROCK_CHAT_MODEL", "amazon.nova-lite-v1:0")
CHUNK_SIZE = int(os.getenv("HOLLY_RAG_CHUNK_SIZE", "1200"))
CHUNK_OVERLAP = int(os.getenv("HOLLY_RAG_CHUNK_OVERLAP", "150"))
client: chromadb.ClientAPI | None = None
collection: Any = None
bedrock: Any = None
lock = threading.Lock()


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect_db() -> sqlite3.Connection:
    DATA_PATH.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""CREATE TABLE IF NOT EXISTS documents (
        source_url TEXT PRIMARY KEY, title TEXT, appliance_type TEXT, manufacturer TEXT,
        model TEXT, sha256 TEXT, page_count INTEGER, chunk_count INTEGER,
        status TEXT NOT NULL, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    )""")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(documents)")}
    for name in ("appliance_type", "manufacturer", "model"):
        if name not in columns:
            conn.execute(f"ALTER TABLE documents ADD COLUMN {name} TEXT")
    conn.execute("UPDATE documents SET appliance_type='unknown' WHERE appliance_type IS NULL")
    conn.commit()
    return conn


def init_store() -> None:
    global client, collection, bedrock
    DATA_PATH.mkdir(parents=True, exist_ok=True)
    CHROMA_PATH.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(CHROMA_PATH))
    collection = client.get_or_create_collection(
        "appliance_documents",
        metadata={"hnsw:space": "cosine"},
    )
    bedrock = boto3.client("bedrock-runtime", region_name=AWS_REGION)


def public_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        addresses = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True


def download_pdf(url: str) -> tuple[bytes, str]:
    current = url
    with httpx.Client(follow_redirects=False, timeout=20, limits=httpx.Limits(max_connections=4)) as http:
        for _ in range(5):
            if not public_url(current):
                raise ValueError("URL must be public HTTP(S) and not resolve to a private address")
            response = http.get(current)
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("location")
                if not location:
                    raise ValueError("Redirect had no location")
                current = urljoin(current, location)
                continue
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            data = response.content
            if len(data) > MAX_PDF_BYTES:
                raise ValueError("PDF exceeds configured size limit")
            if not data.startswith(b"%PDF-"):
                raise ValueError("Downloaded file is not a PDF")
            if "pdf" not in content_type and "application/octet-stream" not in content_type:
                raise ValueError("Downloaded response is not declared as PDF")
            return data, response.headers.get("content-disposition", "")
    raise ValueError("Too many redirects")


def chunks(text: str) -> list[str]:
    result: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        piece = text[start:end].strip()
        if piece:
            result.append(piece)
        start = end - CHUNK_OVERLAP
    return result


def embed(texts: list[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for text in texts:
        body = json.dumps({"inputText": text, "dimensions": 1024, "normalize": True})
        response = bedrock.invoke_model(modelId=EMBED_MODEL, body=body, accept="application/json", contentType="application/json")
        payload = json.loads(response["body"].read())
        vectors.append(payload["embedding"])
    return vectors


def normalize_label(value: str) -> str:
    return " ".join(value.strip().split())


def appliance_type_for_query(value: str) -> str | None:
    normalized = normalize_label(value).casefold()
    for appliance_type in ApplianceType:
        canonical_value = appliance_type.value
        display_value = canonical_value.replace("_", " ")
        if canonical_value in normalized or display_value in normalized:
            return canonical_value
    return None


def document_profile(row: sqlite3.Row | dict) -> dict:
    profile = dict(row)
    profile["appliance_type"] = profile.get("appliance_type") or "unknown"
    profile["manufacturer"] = profile.get("manufacturer") or ""
    profile["model"] = profile.get("model") or ""
    return profile


def ingest(url: str, appliance_type: str, manufacturer: str, model: str | None = None, title: str | None = None) -> dict:
    now = utcnow()
    with connect_db() as conn:
        previous = conn.execute("SELECT status FROM documents WHERE source_url=?", (url,)).fetchone()
        previous_status = previous["status"] if previous else None
        conn.execute(
            """INSERT OR IGNORE INTO documents(
                source_url, title, appliance_type, manufacturer, model, status, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, 'pending', ?, ?)""",
            (url, title, appliance_type, manufacturer, model, now, now),
        )
        if previous:
            conn.execute("UPDATE documents SET status='pending',error=NULL,updated_at=? WHERE source_url=?", (now, url))
        conn.commit()
    try:
        pdf, _ = download_pdf(url)
        sha256 = hashlib.sha256(pdf).hexdigest()
        with tempfile.NamedTemporaryFile(suffix=".pdf") as temp:
            temp.write(pdf)
            temp.flush()
            reader = PdfReader(temp.name)
            pages = [(index, page.extract_text() or "") for index, page in enumerate(reader.pages, start=1)]
        page_chunks = [(page, piece) for page, text in pages for piece in chunks(text)]
        if not page_chunks:
            raise ValueError("PDF contained no extractable text")

        ids = [f"{sha256}:{page}:{index}" for index, (page, _) in enumerate(page_chunks)]
        documents = [piece for _, piece in page_chunks]
        metadatas = [{
            "source_url": url,
            "sha256": sha256,
            "page": page,
            "appliance_type": appliance_type,
            "manufacturer": manufacturer,
            **({"model": model} if model else {}),
            **({"title": title} if title else {}),
        } for page, _ in page_chunks]
        vectors = embed(documents)

        with lock:
            existing = collection.get(where={"source_url": url}, include=[])
            stale = [item for item in existing.get("ids", []) if item not in ids]
            if stale:
                collection.delete(ids=stale)
            collection.upsert(ids=ids, embeddings=vectors, documents=documents, metadatas=metadatas)

        result = {
            "source_url": url,
            "title": title,
            "appliance_type": appliance_type,
            "manufacturer": manufacturer,
            "model": model,
            "sha256": sha256,
            "page_count": len(pages),
            "chunk_count": len(page_chunks),
            "status": "indexed",
        }
        with connect_db() as conn:
            conn.execute(
                """UPDATE documents SET title=?,appliance_type=?,manufacturer=?,model=?,sha256=?,
                   page_count=?,chunk_count=?,status='indexed',error=NULL,updated_at=? WHERE source_url=?""",
                (title, appliance_type, manufacturer, model, sha256, len(pages), len(page_chunks), utcnow(), url),
            )
        return result
    except Exception as exc:
        message = str(exc)
        with connect_db() as conn:
            status = previous_status if previous_status in ("indexed", "failed") else "failed"
            conn.execute("UPDATE documents SET status=?,error=?,updated_at=? WHERE source_url=?", (status, message, utcnow(), url))
        raise


app = FastAPI(title="Holly Appliance RAG", version="0.1.0")


def indexed_profiles() -> list[dict]:
    with connect_db() as conn:
        rows = conn.execute(
            """SELECT source_url,title,appliance_type,manufacturer,model
               FROM documents WHERE status='indexed' ORDER BY manufacturer,appliance_type,model"""
        ).fetchall()
    return [document_profile(row) for row in rows]


def profile_label(profile: dict) -> str:
    if profile.get("title"):
        return profile["title"]
    appliance = profile.get("appliance_type", "unknown").replace("_", " ").title()
    parts = [profile.get("manufacturer", ""), appliance]
    if profile.get("model"):
        parts.append(profile["model"])
    return " ".join(part for part in parts if part)


def infer_appliance(message: str, source_url: str | None = None) -> dict:
    if source_url:
        return {"profile": next((profile for profile in indexed_profiles() if profile["source_url"] == source_url), None), "where": {"source_url": source_url}, "choices": []}

    profiles = indexed_profiles()
    known = [profile for profile in profiles if profile["appliance_type"] != "unknown" and profile["manufacturer"]]
    if not known:
        if len(profiles) == 1:
            profile = profiles[0]
            return {"profile": profile, "where": {"source_url": profile["source_url"]}, "choices": []}
        choices = [{"source_url": profile["source_url"], "label": profile_label(profile)} for profile in profiles]
        return {"profile": None, "where": None, "choices": choices}

    query = normalize_label(message).casefold()
    model_matches = [profile for profile in known if profile["model"] and profile["model"] in "".join(character for character in query if character.isalnum())]
    if model_matches:
        candidates = model_matches
    else:
        manufacturers = [profile for profile in known if profile["manufacturer"].casefold() in query]
        appliance_type = appliance_type_for_query(query)
        candidates = manufacturers if manufacturers else known
        if appliance_type:
            candidates = [profile for profile in candidates if profile["appliance_type"] == appliance_type]

    unique_candidates = {}
    for candidate in candidates:
        key = (candidate["appliance_type"], candidate["manufacturer"], candidate["model"])
        unique_candidates.setdefault(key, candidate)
    candidates = list(unique_candidates.values())

    if len(candidates) == 1:
        profile = candidates[0]
        clauses = [
            {"appliance_type": profile["appliance_type"]},
            {"manufacturer": profile["manufacturer"]},
        ]
        if profile["model"]:
            clauses.append({"model": profile["model"]})
        return {"profile": profile, "where": clauses[0] if len(clauses) == 1 else {"$and": clauses}, "choices": []}

    if candidates:
        choices = []
        seen = set()
        for profile in candidates:
            key = (profile["appliance_type"], profile["manufacturer"], profile["model"])
            if key not in seen:
                seen.add(key)
                choices.append({"source_url": profile["source_url"], "label": profile_label(profile)})
        return {"profile": None, "where": None, "choices": choices}

    return {"profile": None, "where": {"source_url": "__no_matching_manual__"}, "choices": []}


def telegram_worker() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    allowed = {item.strip() for item in os.getenv("TELEGRAM_ALLOWED_USER_IDS", "").split(",") if item.strip()}
    if not token:
        return
    offset = 0
    with httpx.Client(timeout=35) as http:
        while True:
            try:
                response = http.get(f"https://api.telegram.org/bot{token}/getUpdates", params={"timeout": 30, "offset": offset})
                response.raise_for_status()
                for update in response.json().get("result", []):
                    offset = max(offset, update["update_id"] + 1)
                    message = update.get("message") or {}
                    sender = message.get("from") or {}
                    if str(sender.get("id")) not in allowed:
                        continue
                    text = (message.get("text") or "").strip()
                    if not text:
                        continue
                    try:
                        reply = chat(ChatRequest(message=text))
                        reply_text = reply["answer"]
                        if reply.get("clarification"):
                            reply_text += "\n\n" + "\n".join(f"- {choice['label']}" for choice in reply["choices"])
                        http.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": message["chat"]["id"], "text": reply_text[:4000]})
                    except Exception:
                        http.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": message["chat"]["id"], "text": "I could not complete that request."})
            except Exception:
                pass


@app.on_event("startup")
def startup() -> None:
    connect_db()
    init_store()
    if os.getenv("TELEGRAM_BOT_TOKEN"):
        thread = threading.Thread(target=telegram_worker, daemon=True, name="telegram-poll")
        thread.start()


@app.get("/health")
def health() -> dict:
    with connect_db() as conn:
        conn.execute("SELECT 1").fetchone()
    try:
        collection.count()
        store = "ok"
    except Exception:
        store = "error"
    return {"status": "ok" if store == "ok" else "degraded", "database": "ok", "vector_store": store}


@app.get("/documents")
def documents() -> list[dict]:
    with connect_db() as conn:
        rows = conn.execute("SELECT * FROM documents ORDER BY updated_at DESC").fetchall()
    result = []
    for row in rows:
        document = document_profile(row)
        document["needs_metadata"] = document["status"] == "indexed" and (
            document["appliance_type"] == "unknown" or not document["manufacturer"]
        )
        result.append(document)
    return result


@app.post("/ingest", status_code=202)
def ingest_url(payload: IngestRequest, background_tasks: BackgroundTasks) -> dict:
    if not public_url(payload.url):
        raise HTTPException(status_code=400, detail="URL must be public HTTP(S)")
    background_tasks.add_task(
        ingest,
        payload.url,
        payload.appliance_type.value,
        payload.manufacturer,
        payload.model,
        payload.title,
    )
    return {
        "source_url": payload.url,
        "appliance_type": payload.appliance_type.value,
        "manufacturer": payload.manufacturer,
        "model": payload.model,
        "title": payload.title,
        "status": "accepted",
    }


@app.patch("/documents", status_code=202)
def update_document(payload: DocumentUpdate, background_tasks: BackgroundTasks) -> dict:
    if not public_url(payload.url):
        raise HTTPException(status_code=400, detail="URL must be public HTTP(S)")
    with connect_db() as conn:
        existing = conn.execute("SELECT 1 FROM documents WHERE source_url=?", (payload.url,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Document not found")
    return ingest_url(payload, background_tasks)


def evidence_appliance(meta: dict) -> str:
    label = f"{meta.get('manufacturer', 'Unknown manufacturer')} {meta.get('appliance_type', 'unknown appliance')}".strip()
    if meta.get("model"):
        label = f"{label} model {meta['model']}"
    return label


@app.post("/chat")
def chat(payload: ChatRequest) -> dict:
    route = infer_appliance(payload.message, payload.source_url)
    if route["choices"]:
        choices = route["choices"]
        return {
            "answer": "Which appliance do you mean? Choose the manual that matches your question.",
            "sources": [],
            "grounded": False,
            "clarification": True,
            "choices": choices,
        }

    query_vector = embed([payload.message])[0]
    results = collection.query(
        query_embeddings=[query_vector],
        n_results=6,
        where=route["where"],
        include=["documents", "metadatas", "distances"],
    )
    documents_found = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]
    evidence = [(doc, meta) for doc, meta, distance in zip(documents_found, metadatas, distances) if distance <= 0.65]

    if not evidence:
        target = profile_label(route["profile"]) if route["profile"] else "the requested appliance"
        return {
            "answer": f"I couldn't find enough reliable evidence for {target}. Try naming its manufacturer and model, or index the relevant manual.",
            "sources": [],
            "grounded": False,
            "clarification": False,
        }

    context = "\n\n".join(
        f"Appliance: {evidence_appliance(meta)}\n"
        f"Source: {meta['source_url']} page {meta['page']}\n{doc}"
        for doc, meta in evidence
    )
    prompt = ("Answer only from the supplied appliance-document evidence. Cite the source URL and page. "
              "Do not borrow instructions from a different appliance. If the evidence is incomplete or contradictory, say so.\n\n"
              f"Evidence:\n{context}\n\nQuestion: {payload.message}")
    response = bedrock.converse(
        modelId=CHAT_MODEL,
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"temperature": 0.1, "maxTokens": 700},
    )
    answer = response["output"]["message"]["content"][0]["text"]
    sources = []
    seen = set()
    for _, meta in evidence:
        key = (meta["source_url"], meta["page"])
        if key not in seen:
            sources.append({
                "url": meta["source_url"],
                "page": meta["page"],
                "appliance_type": meta.get("appliance_type"),
                "manufacturer": meta.get("manufacturer"),
                "model": meta.get("model"),
            })
            seen.add(key)
    return {"answer": answer, "sources": sources, "grounded": True, "clarification": False}


def main() -> None:
    import uvicorn
    uvicorn.run("holly_rag.main:app", host="0.0.0.0", port=8080)
