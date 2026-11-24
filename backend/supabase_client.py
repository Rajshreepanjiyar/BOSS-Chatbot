"""
supabase_client.py
------------------
Manages singleton Supabase clients:
- get_supabase(): Anon client for public auth (signup, login, token verification).
- get_supabase_service(): Service-role client for trusted backend operations (bypasses RLS).
"""

from __future__ import annotations
import os
from typing import Optional
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

_client: Optional[Client] = None
_service_client: Optional[Client] = None


def get_supabase() -> Client:
    """Return anon Supabase client singleton for Auth operations."""
    global _client
    if _client is None:
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_KEY")
        if not url or not key:
            raise RuntimeError("SUPABASE_URL and SUPABASE_KEY must be set in .env")
        _client = create_client(url, key)
    return _client


def get_supabase_service() -> Client:
    """Return service-role Supabase client singleton for trusted backend database & storage access."""
    global _service_client
    if _service_client is None:
        url = os.getenv("SUPABASE_URL")
        service_key = os.getenv("SUPABASE_SERVICE_KEY")
        if not url or not service_key:
            raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in .env")
        _service_client = create_client(url, service_key)
    return _service_client
