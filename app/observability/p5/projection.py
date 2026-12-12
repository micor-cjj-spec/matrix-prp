"""Offline safe operational event projection. No general log reader or runtime installer."""
import json

MAX_LINE = 4096
EVENTS = {
    "backend": {"startup", "ready", "dependency_unavailable"},
    "gateway": {"ready", "upstream_unavailable"},
    "monitor": {"scrape_failed", "scrape_recovered"},
}
LEVELS = {"INFO", "WARN", "ERROR"}

def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate")
        result[key] = value
    return result

def project(raw):
    """Reject unknown fields/values; emit only fixed operational enums, never raw text."""
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_LINE:
        return None
    try:
        item = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        if type(item) is not dict or set(item) != {"service", "level", "event"}:
            return None
        service, level, event = (item[k] for k in ("service", "level", "event"))
        if any(type(x) is not str for x in (service, level, event)):
            return None
        if service not in EVENTS or level not in LEVELS or event not in EVENTS[service]:
            return None
        return json.dumps({"service": service, "level": level, "event": event},
                          sort_keys=True, separators=(",", ":"))
    except (UnicodeError, ValueError, RecursionError):
        return None
