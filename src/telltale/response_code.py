import re

_EXACT_CODE = re.compile(r"[1-5]\d{2}")
_WILDCARD_CODE = re.compile(r"[1-5]XX", re.IGNORECASE)


def normalize_response_code(code: str) -> str | None:
    """ "404" -> "404" (unchanged); "5xx"/"5XX" -> "5XX"; anything else ("default", "3XX"'s own
    unnormalized casing aside, non-numeric strings) -> None, meaning "not a code this dimension
    tracks." Both OpenAPI's own wildcard convention and the specific-code convention normalize
    into the same space so route documentation and signal evidence can be compared directly."""
    if _EXACT_CODE.fullmatch(code):
        return code
    if _WILDCARD_CODE.fullmatch(code):
        return code.upper()
    return None


def is_error_mode(normalized_code: str) -> bool:
    """DEC-03: the error-mode dimension is 4xx/5xx only — 2xx/3xx success/redirect codes and
    1xx informational codes are real, normalizable codes but not what this dimension tracks."""
    return normalized_code[0] in ("4", "5")
