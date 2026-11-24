"""
supabase_storage.py
-------------------
Supabase Storage operations for uploaded PDF files.
Files are organized in bucket 'chat-pdfs' using path: {user_id}/{thread_id}/{filename}
"""

from __future__ import annotations
from typing import Optional

try:
    from .supabase_client import get_supabase_service
except (ImportError, ValueError):
    from supabase_client import get_supabase_service

BUCKET = "chat-pdfs"


def upload_pdf(user_id: str, thread_id: str, filename: str, file_bytes: bytes) -> str:
    """Upload PDF bytes to private bucket 'chat-pdfs' and return storage path."""
    sb = get_supabase_service()
    storage_path = f"{user_id}/{thread_id}/{filename}"
    sb.storage.from_(BUCKET).upload(
        path=storage_path,
        file=file_bytes,
        file_options={"content-type": "application/pdf", "upsert": "true"},
    )
    return storage_path


def download_pdf(storage_path: str) -> bytes:
    """Download raw PDF bytes from Supabase Storage."""
    sb = get_supabase_service()
    return sb.storage.from_(BUCKET).download(storage_path)


def delete_pdf(storage_path: str) -> None:
    """Delete a specific PDF file from Supabase Storage."""
    sb = get_supabase_service()
    sb.storage.from_(BUCKET).remove([storage_path])


def delete_thread_pdfs(user_id: str, thread_id: str) -> None:
    """Delete all PDF files stored under {user_id}/{thread_id}/ in Supabase Storage."""
    sb = get_supabase_service()
    prefix = f"{user_id}/{thread_id}"
    try:
        objects = sb.storage.from_(BUCKET).list(prefix)
        if not objects:
            return
        paths = [f"{prefix}/{obj['name']}" for obj in objects if obj.get("name")]
        if paths:
            sb.storage.from_(BUCKET).remove(paths)
    except Exception:
        # Non-critical: failures during file cleanup should not block thread deletion
        pass
