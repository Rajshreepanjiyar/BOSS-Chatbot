"""
supabase_client.py
------------------
Single responsibility: initialize and expose the Supabase client.
Uses SUPABASE_URL and SUPABASE_KEY from .env (anon/publishable key).
"""

import os
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

_client: Client | None = None


def get_supabase() -> Client:
    """Return a lazily-initialized Supabase client (singleton)."""
    global _client
    if _client is None:
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_KEY")
        if not url or not key:
            raise RuntimeError(
                "SUPABASE_URL and SUPABASE_KEY must be set in .env"
            )
        _client = create_client(url, key)
    return _client
