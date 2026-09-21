"""
Chat Metadata Manager
---------------------
SQLite-backed store for chat titles, PDF filenames, and
creation timestamps. Uses a dedicated `chat_metadata` table
inside chatbot.db.

NOTE: LangGraph conversation checkpoints are stored in PostgreSQL
(Supabase) via PostgresSaver, NOT in this SQLite database.
This file only manages lightweight UI metadata (titles, pdf names).
"""

import sqlite3
import os
from datetime import datetime

from dotenv import load_dotenv
from langchain_groq import ChatGroq

load_dotenv()

# Project root is one level above this file (backend/)
DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "chatbot.db"
)

# --------------------------------------------------------
# Database Initialisation
# --------------------------------------------------------

def _get_conn():
    """Return a connection to the metadata database."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_metadata_db():
    """Create the chat_metadata table if it does not exist."""
    conn = _get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS chat_metadata (
            thread_id   TEXT PRIMARY KEY,
            title       TEXT DEFAULT NULL,
            pdf_name    TEXT DEFAULT NULL,
            created_at  TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()


# Run on import so the table is always available.
init_metadata_db()

# --------------------------------------------------------
# CRUD helpers
# --------------------------------------------------------

def ensure_chat_exists(thread_id: str):
    """Insert a row for *thread_id* if one does not already exist."""
    conn = _get_conn()
    conn.execute(
        """
        INSERT OR IGNORE INTO chat_metadata
            (thread_id, created_at)
        VALUES (?, ?)
        """,
        (thread_id, datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


def save_chat_title(thread_id: str, title: str):
    """Upsert the title for a thread."""
    conn = _get_conn()
    conn.execute(
        """
        INSERT INTO chat_metadata (thread_id, title, created_at)
        VALUES (?, ?, ?)
        ON CONFLICT(thread_id)
        DO UPDATE SET title = excluded.title
        """,
        (thread_id, title, datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


def get_chat_title(thread_id: str):
    """Return the title for a thread, or None."""
    conn = _get_conn()
    row = conn.execute(
        "SELECT title FROM chat_metadata WHERE thread_id = ?",
        (thread_id,),
    ).fetchone()
    conn.close()
    return row["title"] if row else None


def save_pdf_name(thread_id: str, filename: str):
    """Record the original PDF filename for a thread."""
    conn = _get_conn()
    conn.execute(
        """
        INSERT INTO chat_metadata (thread_id, pdf_name, created_at)
        VALUES (?, ?, ?)
        ON CONFLICT(thread_id)
        DO UPDATE SET pdf_name = excluded.pdf_name
        """,
        (thread_id, filename, datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


def get_pdf_name(thread_id: str):
    """Return the PDF filename for a thread, or None."""
    conn = _get_conn()
    row = conn.execute(
        "SELECT pdf_name FROM chat_metadata WHERE thread_id = ?",
        (thread_id,),
    ).fetchone()
    conn.close()
    return row["pdf_name"] if row else None


def get_all_chat_metadata() -> list[dict]:
    """
    Return metadata for every tracked chat, ordered newest-first.
    Each dict has: thread_id, title, pdf_name, created_at.
    """
    conn = _get_conn()
    rows = conn.execute(
        """
        SELECT thread_id, title, pdf_name, created_at
        FROM chat_metadata
        ORDER BY created_at DESC
        """
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def delete_chat_metadata(thread_id: str):
    """Remove the metadata row for a thread."""
    conn = _get_conn()
    conn.execute(
        "DELETE FROM chat_metadata WHERE thread_id = ?",
        (thread_id,),
    )
    conn.commit()
    conn.close()


# --------------------------------------------------------
# Title generation (Groq LLM)
# --------------------------------------------------------

_title_llm = None


def _get_title_llm():
    global _title_llm
    if _title_llm is None:
        _title_llm = ChatGroq(
            model="qwen/qwen3.6-27b",
            temperature=0.3,
        )
    return _title_llm


def generate_chat_title(first_message: str) -> str:
    """
    Use Groq to produce a concise 3-6 word chat title from the
    user's first message.  Falls back to a truncated message on
    any error.
    """
    try:
        llm = _get_title_llm()
        response = llm.invoke(
            f"Generate a short chat title (3-6 words, no quotes, "
            f"no punctuation at the end) that summarizes this user "
            f"message. Reply with ONLY the title, nothing else.\n\n"
            f"User message: {first_message[:500]}"
        )
        title = response.content.strip().strip('"').strip("'")
        # Safety: truncate if LLM was chatty
        if len(title) > 50:
            title = title[:50].rsplit(" ", 1)[0]
        return title or first_message[:30]
    except Exception:
        # Fallback: first words of the message
        return first_message[:30].strip()
