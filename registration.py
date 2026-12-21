"""Shared signup validation and non-enumerating provider feedback."""
import re

CONFIRMATION_NOTICE = (
    'If this email is eligible for registration, check your inbox for the confirmation link. '
    'If you already have an account, sign in.'
)


def valid_signup_email(email):
    return re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email) is not None


def signup_auth_feedback(error):
    if error.code in {'email_exists', 'user_already_exists'}:
        return CONFIRMATION_NOTICE, 200
    if error.status == 429 or error.code in {'over_email_send_rate_limit', 'over_request_rate_limit'}:
        return 'Too many registration attempts. Wait a little before trying again.', 429
    if error.code == 'weak_password':
        return 'Choose a stronger password and try again.', 400
    if error.code in {'email_address_invalid', 'validation_failed'}:
        return 'Check your email address and registration details.', 400
    return 'Registration is temporarily unavailable. Please try again.', 503
