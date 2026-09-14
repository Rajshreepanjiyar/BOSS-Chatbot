"""
email_validator.py
------------------
Module to handle ZeroBounce email validation before user signup.
Exposes validate_email_zerobounce(email) which calls the ZeroBounce API.
"""

import os
import requests
from fastapi import HTTPException


def validate_email_zerobounce(email: str) -> None:
    """
    Validates an email address using the ZeroBounce API v2.
    Only allows signups for emails with a status of 'valid'.
    Raises HTTPException if the email is invalid/unusable or if the API fails.
    """
    api_key = os.getenv("ZEROBOUNCE_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="ZeroBounce API key is not configured on the server."
        )

    url = "https://api.zerobounce.net/v2/validate"
    params = {
        "api_key": api_key,
        "email": email,
        "ip_address": ""
    }

    try:
        response = requests.get(url, params=params, timeout=10)
        if response.status_code != 200:
            raise HTTPException(
                status_code=503,
                detail="Unable to validate the email address right now. Please try again later."
            )
        data = response.json()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Unable to validate the email address right now. Please try again later."
        )

    status = str(data.get("status", "")).lower()

    if status == "valid":
        return

    # Reject invalid, spamtrap, abuse, do_not_mail, toxic, catch-all, unknown, etc.
    raise HTTPException(
        status_code=400,
        detail="Please enter a valid email address."
    )
