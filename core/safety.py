"""Which agent actions always need the user's approval, even with full control on."""
from __future__ import annotations

import re

SENSITIVE: tuple[tuple[str, re.Pattern], ...] = (
    ("a sign-in or password step", re.compile(
        r"\b(?:sign(?:ing)?[\s-]?(?:in|up|out)|log(?:ging)?[\s-]?(?:in|on|out)|login|logon|logout|signin|signup|"
        r"register|create (?:an |a new )?account|password|passcode|passphrase|pin|otp|one[\s-]time code|"
        r"verification code|security code|2fa|two[\s-](?:factor|step)|authenticat\w*|credentials?|username)\b",
        re.IGNORECASE)),
    ("a payment or money step", re.compile(
        r"\b(?:pay|pays|paying|payment|paypal|purchase|buy|buying|checkout|check out|place (?:the |my |an )?order|"
        r"order now|transfer|wire|send money|donate|donation|subscribe|subscription|billing|bank|banking|"
        r"credit card|debit card|card number|cvv|cvc|invoice|refund|withdraw|deposit|wallet|crypto|bitcoin|"
        r"trade|sell|bid|tip)\b", re.IGNORECASE)),
    ("an account or sending step", re.compile(
        r"\b(?:account|send|submit|post|publish|tweet|share|reply|forward|upload|email|e-mail|message|invite|"
        r"accept (?:the )?(?:terms|invite|request)|agree)\b", re.IGNORECASE)),
    ("a delete or install step", re.compile(
        r"\b(?:delete|remove|erase|wipe|uninstall|install|format|empty (?:the )?(?:recycle bin|trash|bin)|"
        r"reset|factory|permanently|discard)\b", re.IGNORECASE)),
)

SECRET_FIELD = re.compile(
    r"\b(?:password|passcode|passphrase|pin|otp|one[\s-]time code|verification code|security code|"
    r"cvv|cvc|card number|2fa)\b", re.IGNORECASE)


def sensitive_reason(*texts: str) -> str:
    """Why these words make an action sensitive ("" if they don't). Checked on the request, the on-screen label,
    the field being typed into and the window title."""
    joined = " ".join(t for t in texts if t)
    for reason, pattern in SENSITIVE:
        if pattern.search(joined):
            return reason
    return ""


def is_secret_field(field: str) -> bool:
    """Text typed here is never shown in the pop-up or written to the logs."""
    return bool(SECRET_FIELD.search(field or ""))
