"""
supabase_pdf_metadata.py
------------------------
All ``pdf_documents`` PostgreSQL table operations.

Table schema (must already exist in Supabase):

    CREATE TABLE public.pdf_documents (
        id           UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
        thread_id    TEXT        NOT NULL,
        user_id      UUID        NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
        file_name    TEXT        NOT NULL,
        storage_path TEXT        NOT NULL,
        created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );

Design notes:
  - All writes use the service-role client (RLS bypassed server-side).
  - user_id MUST come from the verified JWT — never from the request body.
  - Multiple rows per thread are supported (one per uploaded PDF).
"""

from __future__ import annotations
from typing import Optional

from .supabase_client import get_supabase_service


# ---------------------------------------------------------------------------
# Insert a new PDF metadata row
# ---------------------------------------------------------------------------

def save_pdf_metadata(
    thread_id: str,
    user_id: str,
    file_name: str,
    storage_path: str,
) -> dict:
    """Insert a new row into ``pdf_documents`` and return the created row.

    The *user_id* MUST be extracted from a verified Supabase JWT before
    calling this — never pass a value supplied by the client.
    """
    sb = get_supabase_service()
    resp = (
        sb.table("pdf_documents")
        .insert(
            {
                "thread_id": thread_id,
                "user_id": user_id,
                "file_name": file_name,
                "storage_path": storage_path,
            }
        )
        .execute()
    )
    return (resp.data or [{}])[0]


# ---------------------------------------------------------------------------
# List all PDFs for a thread
# ---------------------------------------------------------------------------

def get_thread_pdfs(thread_id: str) -> list[dict]:
    """Return all PDF metadata rows for *thread_id*, oldest first.

    Each dict has: id, thread_id, user_id, file_name, storage_path, created_at.
    Returns an empty list if no PDFs are found.
    """
    sb = get_supabase_service()
    resp = (
        sb.table("pdf_documents")
        .select("id, thread_id, user_id, file_name, storage_path, created_at")
        .eq("thread_id", thread_id)
        .order("created_at", desc=False)
        .execute()
    )
    return resp.data or []


# ---------------------------------------------------------------------------
# Delete all PDF metadata rows for a thread
# ---------------------------------------------------------------------------

def delete_thread_pdf_metadata(thread_id: str) -> None:
    """Remove all ``pdf_documents`` rows for *thread_id*.

    Call this AFTER the associated Storage files have been deleted so that
    the metadata and files stay in sync.
    """
    sb = get_supabase_service()
    sb.table("pdf_documents").delete().eq("thread_id", thread_id).execute()
