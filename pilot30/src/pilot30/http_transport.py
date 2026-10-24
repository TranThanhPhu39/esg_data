"""HTTPS transport using native certificate-chain validation without global SSL monkey-patches."""
from __future__ import annotations

import logging
import ssl
import sys
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

LOG = logging.getLogger("pilot30")


def certificate_context(backend):
    if backend not in {"system", "certifi"}:
        raise ValueError("TLS context backend must be system or certifi")
    if backend == "system":
        import truststore
        context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    else:
        import certifi
        context = ssl.create_default_context(cafile=certifi.where())
    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = True
    return context


class VerifiedTLSAdapter(HTTPAdapter):
    """Keep the chosen SSLContext through Requests 2.32+'s per-request pool selection."""
    def __init__(self, backend="system", **kwargs):
        self.tls_backend = backend
        self.ssl_context = certificate_context(backend)
        super().__init__(**kwargs)

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
        pool_kwargs["ssl_context"] = self.ssl_context
        return super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        # The destination TLS connection must retain its context when a proxy is configured.
        proxy_kwargs["ssl_context"] = self.ssl_context
        return super().proxy_manager_for(proxy, **proxy_kwargs)

    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        if verify is not True and not isinstance(verify, str):
            raise ValueError("TLS verification cannot be disabled")
        if isinstance(verify, str) and not verify.strip():
            raise ValueError("CA bundle path must not be empty")
        host, pool_kwargs = super().build_connection_pool_key_attributes(request, verify, cert)
        if verify is True:
            # Requests otherwise supplies its own preloaded certifi context, replacing ours.
            pool_kwargs["ssl_context"] = self.ssl_context
        else:
            # Preserve explicit REQUESTS_CA_BUNDLE/session.verify custom CA semantics.
            pool_kwargs["ssl_context"] = None
        return host, pool_kwargs


def configure_session(config, root=None, session=None, minimum_backoff=0):
    requested = config.get("tls_backend", "auto")
    if requested not in {"auto", "system", "certifi"}:
        raise ValueError("tls_backend must be auto, system or certifi")
    backend = "system" if requested == "auto" and sys.platform in {"win32", "darwin"} else (
        "certifi" if requested == "auto" else requested)
    session = session if session is not None else requests.Session()
    session.verify = True
    bundle = config.get("ca_bundle")
    if bundle is not None:
        if not isinstance(bundle, str) or not bundle.strip():
            raise ValueError("ca_bundle must be a nonempty PEM path or null")
        path = Path(bundle)
        path = path if path.is_absolute() else Path(root or ".") / path
        if not path.is_file():
            raise ValueError(f"CA bundle not found: {path}")
        session.verify = str(path.resolve())
    retry = Retry(total=config["retries"], backoff_factor=max(minimum_backoff, config["backoff_seconds"]),
                  status_forcelist=[429, 500, 502, 503, 504], allowed_methods=["GET"], respect_retry_after_header=True)
    adapter = VerifiedTLSAdapter(backend=backend, max_retries=retry)
    session.mount("https://", adapter)
    session.headers["User-Agent"] = config["user_agent"]
    session.pilot30_tls_backend = backend
    LOG.debug("HTTPS certificate verification enabled: backend=%s, custom_ca_bundle=%s", backend, bool(bundle))
    return session
