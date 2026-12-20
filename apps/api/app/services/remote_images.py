"""Fetch user-saved images with SSRF, MIME, and size guards."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

from app.services.document_extraction import ExtractionError
from app.services.upload_formats import MAX_UPLOAD_BYTES, detect_upload_format

MIME_EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}


def validate_public_image_url(url: str) -> list[str]:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ExtractionError("Image URL must be a public HTTP(S) URL.")
    if parsed.port not in (None, 80, 443):
        raise ExtractionError("Image URL uses an unsupported port.")
    try:
        addresses = {ipaddress.ip_address(result[4][0]) for result in socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)}
    except (OSError, ValueError) as exc:
        raise ExtractionError("Image host could not be resolved.") from exc
    if not addresses or any(not address.is_global for address in addresses):
        raise ExtractionError("Image URL must resolve to a public address.")
    return [str(address) for address in sorted(addresses, key=lambda address: (address.version, int(address)))]


def fetch_remote_image(url: str) -> tuple[bytes, str, str]:
    addresses = validate_public_image_url(url)
    original = httpx.URL(url)
    # Connect directly to the validated address while retaining the original
    # HTTP host and TLS certificate identity. Do not resolve the host twice.
    target = original.copy_with(host=addresses[0])
    try:
        with httpx.Client(timeout=httpx.Timeout(20, connect=5), follow_redirects=False, trust_env=False) as client:
            with client.stream("GET", target, headers={"Host": original.netloc.decode("ascii"), "Accept": "image/jpeg,image/png,image/webp,image/gif"},
                               extensions={"sni_hostname": original.raw_host.decode("ascii")}) as response:
                if response.is_redirect:
                    raise ExtractionError("Redirected image URLs are not accepted; save the final image URL.")
                response.raise_for_status()
                mime = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                ext = MIME_EXT.get(mime)
                if not ext:
                    raise ExtractionError("The saved URL did not return a supported image.")
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_UPLOAD_BYTES:
                        raise ExtractionError("Images must be 25 MB or smaller.")
    except ExtractionError:
        raise
    except httpx.HTTPError as exc:
        raise OSError("Could not download the saved image.") from exc
    filename = "saved-image" + ext
    detect_upload_format(filename, bytes(data))
    return bytes(data), mime, filename
