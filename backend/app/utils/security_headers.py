"""The browser-side security headers sent with every answer.

Content-Security-Policy is sent with pages (HTML). It lets the browser run only the app's own scripts
(no inline scripts, no other sites' scripts, no plug-ins), keeps other sites from framing the app or
changing where its forms post, and limits where the page may send data. Styles may be inline (the web
app sets some on elements); images may come from any https site (map tiles, signed file addresses) and
from data: and blob: (signatures, photo previews). When files live in a bucket (STORAGE_BACKEND=s3), the
phone uploads straight to it with a signed address, so the bucket's address is allowed for connections.
So is OpenFreeMap's, where the maps come from.

Permissions-Policy turns off the phone features the app never uses, and keeps the ones it does (location
for clock-in, camera for photos) to the app's own pages.
"""
from urllib.parse import urlsplit

PERMISSIONS_POLICY = ", ".join(
    [
        "geolocation=(self)",
        "camera=(self)",
        "microphone=()",
        "payment=()",
        "usb=()",
        "serial=()",
        "bluetooth=()",
        "accelerometer=()",
        "gyroscope=()",
        "magnetometer=()",
    ]
)


def storage_origins(config):
    """Where the browser sends files when they live in a bucket (none when they're kept on the server's disk)."""
    if config.get("STORAGE_BACKEND") != "s3":
        return []
    endpoint = (config.get("S3_ENDPOINT_URL") or "").strip()
    if not endpoint:
        # Amazon S3: the signed address is <bucket>.s3.<region>.amazonaws.com or s3.<region>.amazonaws.com/<bucket>.
        return ["https://*.amazonaws.com"]
    host = urlsplit(endpoint).hostname
    # A bucket's own address is either the endpoint's or <bucket>.<endpoint>.
    return [f"https://{host}", f"https://*.{host}"] if host else []


def content_security_policy(config):
    directives = {
        "default-src": "'self'",
        "script-src": "'self'",
        "style-src": "'self' 'unsafe-inline'",
        "img-src": "'self' data: blob: https:",
        "media-src": "'self' blob: https:",
        "font-src": "'self' data:",
        "connect-src": " ".join(["'self'", "https://tiles.openfreemap.org", *storage_origins(config)]),
        "worker-src": "'self'",
        "manifest-src": "'self'",
        "object-src": "'none'",
        "base-uri": "'self'",
        "form-action": "'self'",
        "frame-ancestors": "'none'",
    }
    return "; ".join(f"{name} {value}" for name, value in directives.items())
