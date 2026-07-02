"""Process-wide SSL/TLS bootstrap.

MUST be imported before any module that uses TLS (motor/pymongo, slack_sdk,
urllib, aiohttp, boto3, …).

Rationale
---------
On macOS python.org / brew Python installs, `ssl.create_default_context()`
returns a context with an empty CA store unless `Install Certificates.command`
was run. Libraries that ship their own bundle (requests, httpx) are unaffected;
libraries that use the stdlib default (pymongo, slack_sdk's urllib path,
stdlib urllib) fail with CERTIFICATE_VERIFY_FAILED.

OpenSSL reads two environment variables during
`SSL_CTX_set_default_verify_paths()` — which `ssl.create_default_context()`
calls internally when no `cafile=` is passed:

    SSL_CERT_FILE   → path to a concatenated PEM bundle
    SSL_CERT_DIR    → directory of hashed PEM files

Pointing SSL_CERT_FILE at certifi's Mozilla-curated bundle gives every
stdlib-SSL consumer a valid trust store, uniformly, without touching the
system keychain.

Security
--------
This does NOT disable verification anywhere. Every SSL context still
enforces CERT_REQUIRED + hostname checking. We're only telling OpenSSL
WHERE the CA anchors live.
"""
from __future__ import annotations

import os

import certifi


def _ensure_ssl_defaults() -> str:
    """Idempotently point OpenSSL's default verify paths at certifi's bundle.

    Uses `setdefault` so an operator can still override with their own bundle
    (e.g. a corporate MITM CA) by exporting SSL_CERT_FILE before starting the
    process.

    Returns the resolved bundle path (useful for logging).
    """
    bundle = certifi.where()
    os.environ.setdefault("SSL_CERT_FILE", bundle)
    os.environ.setdefault("SSL_CERT_DIR", os.path.dirname(bundle))
    # Some libs (notably requests-based OAuth flows) also read REQUESTS_CA_BUNDLE
    os.environ.setdefault("REQUESTS_CA_BUNDLE", bundle)
    return bundle


CA_BUNDLE_PATH = _ensure_ssl_defaults()
