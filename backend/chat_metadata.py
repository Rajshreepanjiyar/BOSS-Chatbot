"""
Chat Metadata — Title Generation
---------------------------------
This module contains ONLY the Groq-based chat title generator.

All thread metadata (title, pdf_name, created_at, user_id) is stored in
Supabase PostgreSQL via ``supabase_threads.py``.

SQLite has been completely removed from this project. There is no local
``chatbot.db`` and no ``chat_metadata`` SQLite table.
"""

from langchain_groq import ChatGroq


# ---------------------------------------------------------------------------
# Title generation (Groq LLM) — lazy-loaded singleton
# ---------------------------------------------------------------------------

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
