"""Text messages (SMS) to a phone number.

    SMS_PROVIDER     off (default) | semaphore | log
    SEMAPHORE_API_KEY, SMS_SENDER_NAME (optional, a registered sender name)

off        nothing is sent; send() returns "Skipped" (the caller keeps the
           message as Skipped, so turning SMS on later is a setting only)
semaphore  Semaphore (semaphore.co), the usual PH gateway: POST
           https://api.semaphore.co/api/v4/messages
log        development: logs that a message would go out (never the number
           or the text, RA 10173)

Never raises: returns ("Sent" | "Failed" | "Skipped", short error or None).
"""
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional, Tuple

log = logging.getLogger(__name__)
SEMAPHORE_URL = "https://api.semaphore.co/api/v4/messages"
TIMEOUT_SECONDS = 10


def provider() -> str:
    return (os.getenv("SMS_PROVIDER") or "off").strip().lower()


def enabled() -> bool:
    return provider() in ("semaphore", "log")


def send(phone: Optional[str], text: str) -> Tuple[str, Optional[str]]:
    if not phone:
        return "Skipped", "No phone number"
    name = provider()
    if name == "log":
        log.info("SMS (log provider): one message of %d characters", len(text))
        return "Sent", None
    if name != "semaphore":
        return "Skipped", "SMS is not set up"
    key = os.getenv("SEMAPHORE_API_KEY")
    if not key:
        return "Skipped", "SEMAPHORE_API_KEY is not set"
    fields = {"apikey": key, "number": phone, "message": text}
    sender = os.getenv("SMS_SENDER_NAME")
    if sender:
        fields["sendername"] = sender
    data = urllib.parse.urlencode(fields).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(SEMAPHORE_URL, data=data),
                                    timeout=TIMEOUT_SECONDS) as r:
            body = r.read().decode(errors="replace")
        answer = json.loads(body) if body.strip().startswith(("[", "{")) else None
        if isinstance(answer, list) and answer and isinstance(answer[0], dict) and answer[0].get("message_id"):
            return "Sent", None
        return "Failed", "Unexpected answer from the SMS gateway"
    except urllib.error.HTTPError as e:
        return "Failed", f"SMS gateway answered {e.code}"
    except Exception as e:                                      # network, timeout, JSON
        return "Failed", type(e).__name__[:100]
