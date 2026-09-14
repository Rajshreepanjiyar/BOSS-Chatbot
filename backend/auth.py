"""
auth.py
-------
Authentication logic: signup, login, logout, token verification.
All user credential management is fully delegated to Supabase Auth.
No passwords are stored in our own database.
"""

import re
import secrets
from fastapi import HTTPException

from .supabase_client import get_supabase


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _validate_email(email: str) -> None:
    if not email or email != email.strip() or ' ' in email:
        raise HTTPException(status_code=400, detail="Invalid email format.")
    pattern = r'^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$'
    if not re.match(pattern, email):
        raise HTTPException(status_code=400, detail="Invalid email format.")



def _validate_password(password: str) -> None:
    if not password:
        raise HTTPException(status_code=400, detail="Password is required.")

    if len(password) < 6:
        raise HTTPException(
            status_code=400,
            detail="Password must be at least 6 characters.",
        )

    if not re.match(r"^(?=.*[A-Z])(?=.*[a-z])(?=.*\d)(?=.*[^A-Za-z0-9]).+$", password):
        raise HTTPException(
            status_code=400,
            detail="Password must contain at least one uppercase letter, one lowercase letter, one number, and one special character.",
        )

# ---------------------------------------------------------------------------
# Signup
# ---------------------------------------------------------------------------

def signup(email: str, password: str) -> dict:
    """
    Create a new account via Supabase Auth.
    Returns a status dict; raises HTTPException on validation or Supabase error.
    """
    _validate_email(email)
    _validate_password(password)

    #rom .email_validator import validate_email_zerobounce
    #validate_email_zerobounce(email)

    # creates a clisent is able to ceate,sign up and sign in
    sb = get_supabase()

    try:
        resp = sb.auth.sign_up({"email": email, "password": password})
    except Exception as exc:
        msg = str(exc).lower()
        if any(kw in msg for kw in ["already", "registered", "exists", "taken"]):
            raise HTTPException(
                status_code=400,
                detail="An account with this email already exists. Try logging in.",
            )
        if "rate limit" in msg:
            raise HTTPException(
                status_code=429,
                detail="Email rate limit exceeded by Supabase. Please wait a few minutes before trying again.",
            )
        # Extract meaningful message from exception if available
        err_detail = str(exc).strip()
        if hasattr(exc, "message") and exc.message:
            err_detail = str(exc.message).strip()
        raise HTTPException(
            status_code=400,
            detail=err_detail or "Signup failed. Please try again.",
        )

    if resp.user is None:  #resp.user` means "give me the user info Supabase sent back".
        raise HTTPException(status_code=400, detail="Signup failed. Please try again.(No user info)")

    # If email_confirmed_at is None, Supabase requires email verification.
    if resp.user.email_confirmed_at is None:
        return {
            "status": "confirm_email",
            "message": (
                "Account created! Please check your email and click the "
                "verification link before logging in."
            ),
            "email": email,
        }

    return {
        "status": "success",
        "message": "Account created successfully. You can now log in.",
        "email": email,
    }


# ---------------------------------------------------------------------------
# Email existence probe (used by login to give specific error messages)
# ---------------------------------------------------------------------------

def _email_exists(sb, email: str) -> bool:
    """
    Determine whether an email address is already registered by attempting a
    signup with a random unguessable password.

    - Signup succeeds  → email was NOT registered (returns False)
    - Signup raises 'already registered' error → email IS registered (returns True)

    Ghost accounts created when the email is new are harmless because Supabase
    email confirmation is enabled, so they can never be logged into.
    """
    try:
        sb.auth.sign_up({
            "email": email,
            "password": secrets.token_urlsafe(32),  # random, unguessable
        })
        # Signup succeeded without error → email did not previously exist
        return False
    except Exception as exc:
        msg = str(exc).lower()
        if any(kw in msg for kw in ["already", "registered", "exists", "taken"]):
            return True  # email is registered
        # Unknown Supabase error — treat as "exists" (safe default)
        return True


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

def login(email: str, password: str) -> dict:
    """
    Authenticate with Supabase Auth using email + password.
    Returns access_token, refresh_token and basic user info.
    Gives a specific error if the email is not registered vs wrong password.
    """
    _validate_email(email)
    if not password:
        raise HTTPException(status_code=400, detail="Password is required.")

    email = email.strip()
    sb = get_supabase()

    try:
        resp = sb.auth.sign_in_with_password({"email": email, "password": password})
    except Exception:
        # Login failed — find out WHY so we can give a precise error message.
        if not _email_exists(sb, email):
            raise HTTPException(
                status_code=404,
                detail="No account found with this email address. Please sign up first.",
            )
        raise HTTPException(
            status_code=401,
            detail="Incorrect password. Please try again.",
        )

    if resp.user is None or resp.session is None:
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


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------

def logout() -> dict:
    """
    Best-effort server-side logout.
    With only the anon key we cannot truly invalidate the JWT server-side;
    the real logout effect is achieved by the frontend clearing its session.
    The JWT will expire naturally (Supabase default: 1 hour).
    """
    try:
        get_supabase().auth.sign_out()
    except Exception:
        pass  # Ignore — frontend session is cleared regardless.

    return {"status": "success", "message": "Logged out successfully."}


# ---------------------------------------------------------------------------
# Token verification
# ---------------------------------------------------------------------------

def get_current_user(access_token: str) -> dict:
    """
    Validate a Supabase JWT and return the associated user.
    Raises HTTP 401 if the token is missing, invalid, or expired.
    The backend NEVER trusts a user_id supplied freely in the request body —
    identity is always derived from the verified token.
    """
    if not access_token:
        raise HTTPException(status_code=401, detail="Authentication required.")

    sb = get_supabase()
    try:
        resp = sb.auth.get_user(access_token)
    except Exception:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired session. Please log in again.",
        )

    if resp is None or resp.user is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired session. Please log in again.",
        )

    return {
        "id": resp.user.id,
        "email": resp.user.email,
    }
