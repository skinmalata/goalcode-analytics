from __future__ import annotations

import logging
import re

import structlog

SECRET_PATTERNS = re.compile(
    r"(?i)(api[_-]?key|token|secret|password|authorization|service[_-]?role)['\"]?\s*[:=]\s*['\"]?[^\s,'\"}]+"
)


def redact_secrets(message: str) -> str:
    return SECRET_PATTERNS.sub(lambda m: m.group(0).split(":", 1)[0].split("=", 1)[0] + "=[REDACTED]", message)


class SecretRedactingProcessor:
    def __call__(self, logger, method_name, event_dict):
        if isinstance(event_dict.get("event"), str):
            event_dict["event"] = redact_secrets(event_dict["event"])
        for key, value in list(event_dict.items()):
            if key.lower() in {"api_key", "token", "secret", "password", "authorization", "service_role_key"}:
                event_dict[key] = "[REDACTED]"
            elif isinstance(value, str) and ("key" in key.lower() or "token" in key.lower()):
                event_dict[key] = "[REDACTED]"
        return event_dict


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO))
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            SecretRedactingProcessor(),
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, level.upper(), logging.INFO)),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str):
    return structlog.get_logger(name)
