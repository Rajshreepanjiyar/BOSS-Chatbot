"""
supabase_client.py
------------------
Single responsibility: initialize and expose Supabase clients.

Two clients are provided:
  - get_supabase()         → anon/publishable key  (used for Auth operations)
  - get_supabase_service() → service-role key       (used for trusted server-side
                             DB writes; bypasses RLS so user_id is ALWAYS set
                             from the verified JWT, never from the request body)
"""

import os
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

# ---------------------------------------------------------------------------
# Anon client (Auth operations)
# ---------------------------------------------------------------------------
_client: Client | None = None


def get_supabase() -> Client:
    """Return a lazily-initialized anon Supabase client (singleton)."""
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


# ---------------------------------------------------------------------------
# Service-role client (trusted server-side DB writes — bypasses RLS)
# ---------------------------------------------------------------------------
_service_client: Client | None = None


def get_supabase_service() -> Client:
    """Return a lazily-initialized service-role Supabase client (singleton).

    Use this ONLY in backend code that has already verified the caller's
    identity via JWT.  Never expose this client or its key to the frontend.
    """
    global _service_client
    if _service_client is None:
        url = os.getenv("SUPABASE_URL")
        service_key = os.getenv("SUPABASE_SERVICE_KEY")
        if not url or not service_key:
            raise RuntimeError(
                "SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in .env"
            )
        _service_client = create_client(url, service_key)
    return _service_client

