"""Validation shared by the cloud and identity transports."""

from urllib.parse import urlsplit


def https_origin(url: str) -> tuple[str, str, int]:
    """Return a normalized HTTPS origin, rejecting credentials and bad ports."""
    try:
        parsed = urlsplit(url)
        port = parsed.port
        if (
            parsed.scheme.lower() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or port == 0
            or any(char in url for char in "\r\n\t\\")
        ):
            raise ValueError
        return ("https", parsed.hostname.lower(), port if port is not None else 443)
    except ValueError:
        raise ValueError("expected a valid HTTPS URL without embedded credentials") from None
