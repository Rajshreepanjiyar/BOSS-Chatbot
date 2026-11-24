"""
supabase_threads.py
-------------------
Manages conversation thread metadata and ownership in Supabase PostgreSQL:
- Thread creation, title generation, and updates
- Thread ownership checks and user-scoped listing
- Safe thread deletion
"""

from __future__ import annotations
from typing import Optional
from fastapi import HTTPException

try:
    from .supabase_client import get_supabase_service
except (ImportError, ValueError):
    from supabase_client import get_supabase_service

_title_llm = None


def _get_title_llm():
    """Lazy initialization of Groq title generation model."""
    global _title_llm
    if _title_llm is None:
        from langchain_groq import ChatGroq
        _title_llm = ChatGroq(model="qwen/qwen3.6-27b", temperature=0.3)
    return _title_llm


def generate_chat_title(first_message: str) -> str:
    """Generate a concise 3-6 word title from the user's first prompt using Groq."""
    if not first_message:
        return "New Chat"
    try:
        llm = _get_title_llm()
        resp = llm.invoke(
            "Generate a short chat title (3-6 words, no quotes, no punctuation at end) "
            f"summarizing this user message:\n\n{first_message[:500]}"
        )
        title = resp.content.strip().strip('"').strip("'")
        if len(title) > 50:
            title = title[:50].rsplit(" ", 1)[0]
        return title or first_message[:30].strip()
    except Exception:
        return first_message[:30].strip()


def upsert_thread(
    thread_id: str,
    user_id: str,
    title: Optional[str] = None,
    pdf_name: Optional[str] = None,
) -> None:
    """Insert or update thread row. User ID must be extracted from a verified JWT."""
    sb = get_supabase_service()
    row: dict = {"id": thread_id, "user_id": user_id}
    if title is not None:
        row["title"] = title
    if pdf_name is not None:
        row["pdf_name"] = pdf_name

    sb.table("threads").upsert(row, on_conflict="id", ignore_duplicates=False).execute()


def update_thread_title(thread_id: str, user_id: str, title: str) -> None:
    """Update title for a thread, scoped to owner user_id."""
    sb = get_supabase_service()
    sb.table("threads").update({"title": title}).eq("id", thread_id).eq("user_id", user_id).execute()


def get_thread_title(thread_id: str) -> Optional[str]:
    """Retrieve existing thread title from Supabase, or None if not found."""
    try:
        sb = get_supabase_service()
        resp = sb.table("threads").select("title").eq("id", thread_id).single().execute()
        return (resp.data or {}).get("title")
    except Exception:
        return None


def get_user_threads(user_id: str) -> list[dict]:
    """Return all conversation threads for the user, ordered by creation date descending."""
    sb = get_supabase_service()
    resp = (
        sb.table("threads")
        .select("id, title, pdf_name, created_at")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .execute()
    )
    return [
        {
            "thread_id": row["id"],
            "title": row.get("title") or "New Chat",
            "pdf_name": row.get("pdf_name"),
            "created_at": row.get("created_at"),
        }
        for row in (resp.data or [])
    ]


def get_thread_owner(thread_id: str) -> Optional[str]:
    """Fetch user_id owning the given thread, or None if thread does not exist."""
    try:
        sb = get_supabase_service()
        resp = sb.table("threads").select("user_id").eq("id", thread_id).single().execute()
        if resp.data:
            return resp.data.get("user_id")
    except Exception:
        pass
    return None


def verify_thread_ownership(thread_id: str, user_id: str) -> bool:
    """Check if thread is owned by the specified user."""
    return get_thread_owner(thread_id) == user_id


def verify_ownership_or_403(thread_id: str, user_id: str) -> None:
    """Verify ownership and raise HTTP 403 if user is not the owner."""
    if not verify_thread_ownership(thread_id, user_id):
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to access this conversation.",
        )


def delete_thread_supabase(thread_id: str, user_id: str) -> None:
    """Delete thread row from Supabase scoped to owner user_id."""
    sb = get_supabase_service()
    sb.table("threads").delete().eq("id", thread_id).eq("user_id", user_id).execute()
