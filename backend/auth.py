"""
auth.py
-------
Authentication service using Supabase Auth.
Handles user registration, login, logout, and JWT verification.
No passwords or credentials are stored locally.
"""

from __future__ import annotations
import re
from typing import Optional
from fastapi import HTTPException

try:
    from .supabase_client import get_supabase
except (ImportError, ValueError):
    from supabase_client import get_supabase


# ---------------------------------------------------------------------------
# Validation Helpers
# ---------------------------------------------------------------------------

def validate_email(email: str) -> None:
    """Validate email formatting. Disallows whitespace and malformed domains."""
    if not email or email != email.strip() or " " in email:
        raise HTTPException(status_code=400, detail="Invalid email format.")
    pattern = r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
    if not re.match(pattern, email):
        raise HTTPException(status_code=400, detail="Invalid email format.")


def validate_password(password: str) -> None:
    """Ensure password meets complexity: 6+ chars, uppercase, lowercase, number, symbol."""
    if not password:
        raise HTTPException(status_code=400, detail="Password is required.")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")
    pattern = r"^(?=.*[A-Z])(?=.*[a-z])(?=.*\d)(?=.*[^A-Za-z0-9]).+$"
    if not re.match(pattern, password):
        raise HTTPException(
            status_code=400,
            detail="Password must contain at least one uppercase letter, one lowercase letter, one number, and one special character."
        )


# ---------------------------------------------------------------------------
# Auth Operations
# ---------------------------------------------------------------------------

def signup(email: str, password: str) -> dict:
    """Register a new user account with Supabase Auth."""
    validate_email(email)
    validate_password(password)

    sb = get_supabase()
    try:
        resp = sb.auth.sign_up({"email": email, "password": password})
    except Exception as exc:
        msg = str(exc).lower()
        if any(kw in msg for kw in ["already", "registered", "exists", "taken"]):
            raise HTTPException(
                status_code=400,
                detail="An account with this email already exists. Try logging in."
            )
        if "rate limit" in msg:
            raise HTTPException(
                status_code=429,
                detail="Email rate limit exceeded by Supabase. Please wait a few minutes before trying again."
            )
        err_detail = str(getattr(exc, "message", exc)).strip()
        raise HTTPException(status_code=400, detail=err_detail or "Signup failed. Please try again.")

    if not resp.user:
        raise HTTPException(status_code=400, detail="Signup failed. Please try again.")

    if resp.user.email_confirmed_at is None:
        return {
            "status": "confirm_email",
            "message": "Account created! Please check your email and click the verification link before logging in.",
            "email": email,
        }

    return {
        "status": "success",
        "message": "Account created successfully. You can now log in.",
        "email": email,
    }


def login(email: str, password: str) -> dict:
    """Authenticate existing user via Supabase Auth and return session tokens."""
    validate_email(email)
    if not password:
        raise HTTPException(status_code=400, detail="Password is required.")

    sb = get_supabase()
    try:
        resp = sb.auth.sign_in_with_password({"email": email.strip(), "password": password})
    except Exception as exc:
        msg = str(exc).lower()
        if any(kw in msg for kw in ["invalid login", "invalid credentials", "wrong password"]):
            raise HTTPException(status_code=401, detail="Incorrect password. Please try again.")
        if any(kw in msg for kw in ["user not found", "no user", "not registered", "does not exist"]):
            raise HTTPException(status_code=404, detail="No account found with this email address. Please sign up first.")
        if "email not confirmed" in msg:
            raise HTTPException(status_code=403, detail="Please verify your email address before logging in.")
        raise HTTPException(status_code=401, detail="Invalid email or password. Please try again.")

    if not resp.user or not resp.session:
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    return {
        "status": "success",
        "access_token": resp.session.access_token,
        "refresh_token": resp.session.refresh_token,
        "user": {
            "id": resp.user.id,
            "email": resp.user.email,
        },
    }


def logout() -> dict:
    """Best-effort Supabase sign out (client also clears session)."""
    try:
        get_supabase().auth.sign_out()
    except Exception:
        pass
    return {"status": "success", "message": "Logged out successfully."}


def get_current_user(access_token: str) -> dict:
    """
    Validate a Supabase JWT and return {id, email}.
    Raises HTTP 401 if token is invalid or expired.
    """
    if not access_token:
        raise HTTPException(status_code=401, detail="Authentication required.")

    try:
        resp = get_supabase().auth.get_user(access_token)
        if resp and resp.user:
            return {"id": resp.user.id, "email": resp.user.email}
    except Exception:
        pass

    raise HTTPException(status_code=401, detail="Invalid or expired session. Please log in again.")


def get_user_from_token(token: Optional[str]) -> Optional[dict]:
    """Safe helper that returns user dict if token is valid, or None for guest/invalid token."""
    if not token:
        return None
    try:
        return get_current_user(token)
    except HTTPException:
        return None
