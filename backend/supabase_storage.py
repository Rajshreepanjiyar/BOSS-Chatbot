"""
supabase_storage.py
-------------------
All Supabase Storage operations for PDF files.

Bucket:  chat-pdfs  (private)
Path pattern:  {user_id}/{thread_id}/{filename}

All operations use the service-role client so they bypass Storage RLS
server-side.  The user_id MUST come from the verified JWT before any
of these helpers are called — never from the request body.
"""

from __future__ import annotations
import io
from typing import Optional

from .supabase_client import get_supabase_service

BUCKET = "chat-pdfs"


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------

def upload_pdf(user_id: str, thread_id: str, filename: str, file_bytes: bytes) -> str:
    """Upload a PDF to Supabase Storage and return its storage path.

    Storage path format: ``{user_id}/{thread_id}/{filename}``

    The *user_id* MUST be taken from the verified JWT before calling this.
    """
    sb = get_supabase_service()
    storage_path = f"{user_id}/{thread_id}/{filename}"

    sb.storage.from_(BUCKET).upload(
        path=storage_path,
        file=file_bytes,
        file_options={"content-type": "application/pdf", "upsert": "true"},
    )
    return storage_path


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------

def download_pdf(storage_path: str) -> bytes:
    """Download a PDF from Supabase Storage and return raw bytes."""
    sb = get_supabase_service()
    data = sb.storage.from_(BUCKET).download(storage_path)
    return data


# ---------------------------------------------------------------------------
# Delete a single file
# ---------------------------------------------------------------------------

def delete_pdf(storage_path: str) -> None:
    """Delete a single PDF file from Supabase Storage."""
    sb = get_supabase_service()
    sb.storage.from_(BUCKET).remove([storage_path])


# ---------------------------------------------------------------------------
# Delete all PDFs for a thread
# ---------------------------------------------------------------------------

def delete_thread_pdfs(user_id: str, thread_id: str) -> None:
    """Delete every PDF file that belongs to *thread_id* / *user_id*.

    Lists the folder prefix ``{user_id}/{thread_id}/`` and removes each
    object found.  Safe to call even if the folder is empty or missing.
    """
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
        # Non-fatal: storage cleanup failure must not block thread deletion.
        pass
