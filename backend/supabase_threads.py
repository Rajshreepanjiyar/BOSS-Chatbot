"""
supabase_threads.py
-------------------
All Supabase `threads` table operations for the ownership/metadata layer.

Design notes:
  - All writes use the service-role client so RLS is bypassed server-side,
    but user_id is ALWAYS set from a pre-verified JWT — never from the request.
  - All reads use the service-role client too (faster, no JWT round-trip for
    server-side ownership checks).
  - The anon client is left exclusively for Auth (signup/login/logout).
"""

from __future__ import annotations
from typing import Optional
from .supabase_client import get_supabase_service


# ---------------------------------------------------------------------------
# Upsert a thread row (insert or update title/pdf_name)
# ---------------------------------------------------------------------------

def upsert_thread(
    thread_id: str,
    user_id: str,
    title: Optional[str] = None,
    pdf_name: Optional[str] = None,
) -> None:
    """Insert a thread row, or update title/pdf_name if it already exists.

    The *user_id* must have been extracted from a verified Supabase JWT
    before calling this function — never pass a value supplied by the client.
    """
    sb = get_supabase_service()
    row: dict = {
        "id": thread_id,
        "user_id": user_id,
    }
    if title is not None:
        row["title"] = title
    if pdf_name is not None:
        row["pdf_name"] = pdf_name

    # on_conflict: if the row already exists, update title/pdf_name only.
    # user_id is NOT updated to prevent ownership hijacking.
    sb.table("threads").upsert(
        row,
        on_conflict="id",
        ignore_duplicates=False,
    ).execute()


# ---------------------------------------------------------------------------
# Update only the title (e.g., after LLM title generation)
# ---------------------------------------------------------------------------

def update_thread_title(thread_id: str, user_id: str, title: str) -> None:
    """Set the title for a thread.  Scoped to the owning user as a safety net."""
    sb = get_supabase_service()
    sb.table("threads").update({"title": title}).eq("id", thread_id).eq(
        "user_id", user_id
    ).execute()


# ---------------------------------------------------------------------------
# Update only the pdf_name
# ---------------------------------------------------------------------------

def update_thread_pdf(thread_id: str, user_id: str, pdf_name: str) -> None:
    """Record the PDF filename for a thread."""
    sb = get_supabase_service()
    sb.table("threads").update({"pdf_name": pdf_name}).eq("id", thread_id).eq(
        "user_id", user_id
    ).execute()


# ---------------------------------------------------------------------------
# List all threads for a user (sidebar)
# ---------------------------------------------------------------------------

def get_user_threads(user_id: str) -> list[dict]:
    """Return all thread metadata rows for *user_id*, newest first.

    Returns a list of dicts with keys: id, title, pdf_name, created_at.
    """
    sb = get_supabase_service()
    resp = (
        sb.table("threads")
        .select("id, title, pdf_name, created_at")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .execute()
    )
    # Rename `id` → `thread_id` so the frontend API contract is unchanged.
    rows = []
    for row in (resp.data or []):
        rows.append({
            "thread_id": row["id"],
            "title": row.get("title"),
            "pdf_name": row.get("pdf_name"),
            "created_at": row.get("created_at"),
        })
    return rows


# ---------------------------------------------------------------------------
# Ownership check — used before returning messages or deleting
# ---------------------------------------------------------------------------

def get_thread_owner(thread_id: str) -> Optional[str]:
    """Return the user_id that owns *thread_id*, or None if not found."""
    sb = get_supabase_service()
    resp = (
        sb.table("threads")
        .select("user_id")
        .eq("id", thread_id)
        .single()
        .execute()
    )
    if resp.data:
        return resp.data.get("user_id")
    return None


def verify_thread_ownership(thread_id: str, user_id: str) -> bool:
    """Return True if *user_id* owns *thread_id*, False otherwise."""
    owner = get_thread_owner(thread_id)
    return owner == user_id


# ---------------------------------------------------------------------------
# Delete a thread from Supabase (SQLite deletion is handled separately)
# ---------------------------------------------------------------------------

def delete_thread_supabase(thread_id: str, user_id: str) -> None:
    """Delete the thread row from Supabase, scoped to the owning user."""
    sb = get_supabase_service()
    sb.table("threads").delete().eq("id", thread_id).eq(
        "user_id", user_id
    ).execute()
