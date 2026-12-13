import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field

DB_PATH = Path(os.getenv("HOLLY_DB_PATH", "/tmp/holly.db"))
AgentStatus = Literal["unknown", "healthy", "degraded", "offline"]


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def init_db() -> None:
    with connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS agents (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('unknown', 'healthy', 'degraded', 'offline')),
                detail TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )


class AgentInput(BaseModel):
    id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._-]+$")
    name: str = Field(min_length=1, max_length=200)
    status: AgentStatus = "unknown"
    detail: str | None = Field(default=None, max_length=2000)


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    status: AgentStatus | None = None
    detail: str | None = Field(default=None, max_length=2000)


class Agent(BaseModel):
    id: str
    name: str
    status: AgentStatus
    detail: str | None
    created_at: str
    updated_at: str


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Holly Core API", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    try:
        with connect() as connection:
            connection.execute("SELECT 1").fetchone()
        database = "ok"
    except sqlite3.Error:
        database = "error"
    return {"status": "ok" if database == "ok" else "degraded", "database": database}


@app.get("/status")
def status_summary() -> dict:
    with connect() as connection:
        rows = connection.execute("SELECT status, COUNT(*) AS count FROM agents GROUP BY status").fetchall()
    counts = {key: 0 for key in ("unknown", "healthy", "degraded", "offline")}
    counts.update({row["status"]: row["count"] for row in rows})
    return {"total": sum(counts.values()), "counts": counts}


@app.get("/agents", response_model=list[Agent])
def list_agents() -> list[dict]:
    with connect() as connection:
        rows = connection.execute("SELECT * FROM agents ORDER BY name, id").fetchall()
    return [dict(row) for row in rows]


@app.post("/agents", response_model=Agent, status_code=status.HTTP_201_CREATED)
def upsert_agent(payload: AgentInput) -> dict:
    now = utcnow()
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO agents (id, name, status, detail, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                status=excluded.status,
                detail=excluded.detail,
                updated_at=excluded.updated_at
            """,
            (payload.id, payload.name.strip(), payload.status, payload.detail, now, now),
        )
        row = connection.execute("SELECT * FROM agents WHERE id = ?", (payload.id,)).fetchone()
    return dict(row)


@app.patch("/agents/{agent_id}", response_model=Agent)
def update_agent(agent_id: str, payload: AgentUpdate) -> dict:
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=400, detail="No fields provided")

    allowed = {"name", "status", "detail"}
    assignments = ", ".join(f"{key} = ?" for key in values if key in allowed)
    parameters = [values[key].strip() if key == "name" and values[key] else values[key] for key in values if key in allowed]
    parameters.append(utcnow())

    with connect() as connection:
        cursor = connection.execute(
            f"UPDATE agents SET {assignments}, updated_at = ? WHERE id = ?",
            (*parameters, agent_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Agent not found")
        row = connection.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
    return dict(row)


@app.delete("/agents/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_agent(agent_id: str) -> None:
    with connect() as connection:
        cursor = connection.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Agent not found")


def main() -> None:
    import uvicorn

    uvicorn.run("holly_api.main:app", host="0.0.0.0", port=8080)
