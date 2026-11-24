"""
supabase_pdf_metadata.py
------------------------
Manages PDF metadata in the Supabase 'pdf_documents' table.
Tracks all documents uploaded per thread and user.
"""

from __future__ import annotations
from typing import Optional

try:
    from .supabase_client import get_supabase_service
except (ImportError, ValueError):
    from supabase_client import get_supabase_service


def save_pdf_metadata(
    thread_id: str,
    user_id: str,
    file_name: str,
    storage_path: str,
) -> dict:
    """Record an uploaded PDF entry in pdf_documents."""
    sb = get_supabase_service()
    resp = (
        sb.table("pdf_documents")
        .insert({
            "thread_id": thread_id,
            "user_id": user_id,
            "file_name": file_name,
            "storage_path": storage_path,
        })
        .execute()
    )
    return (resp.data or [{}])[0]


def get_thread_pdfs(thread_id: str) -> list[dict]:
    """Retrieve all PDF metadata records for a given thread, ordered chronologically."""
    try:
        sb = get_supabase_service()
        resp = (
            sb.table("pdf_documents")
            .select("id, thread_id, user_id, file_name, storage_path, created_at")
            .eq("thread_id", thread_id)
            .order("created_at", desc=False)
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


def get_latest_pdf_name(thread_id: str) -> Optional[str]:
    """Return the filename of the most recently attached PDF for a thread, or None."""
    pdfs = get_thread_pdfs(thread_id)
    return pdfs[-1]["file_name"] if pdfs else None


def delete_thread_pdf_metadata(thread_id: str) -> None:
    """Delete all pdf_documents metadata records for a thread."""
    try:
        sb = get_supabase_service()
        sb.table("pdf_documents").delete().eq("thread_id", thread_id).execute()
    except Exception:
        pass
