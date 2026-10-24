"""Transport policy tests without modifying OS trust stores or opening external sockets."""
import ssl

import pytest
import requests

from pilot30.discovery_http import DiscoveryClient
from pilot30.http_transport import VerifiedTLSAdapter, certificate_context, configure_session
from pilot30.report_collector import Collector
from pilot30.common import load_config
from pathlib import Path


def config(**kwargs):
    return dict(user_agent="SyntheticTLS-Test", retries=0, backoff_seconds=0, min_interval_seconds=0,
                timeout_seconds=2, **kwargs)


@pytest.mark.parametrize("backend", ["system", "certifi"])
def test_verified_context_survives_requests_pool_selection(backend):
    adapter=VerifiedTLSAdapter(backend=backend)
    request=requests.Request("GET","https://issuer.invalid/report").prepare()
    _,pool=adapter.build_connection_pool_key_attributes(request,True,None)
    assert pool["ssl_context"] is adapter.ssl_context
    assert pool["ssl_context"].verify_mode==ssl.CERT_REQUIRED
    assert pool["ssl_context"].check_hostname is True


@pytest.mark.parametrize("verify", [False, None, 0, ""])
def test_verification_cannot_be_disabled(verify):
    adapter=VerifiedTLSAdapter(backend="system")
    request=requests.Request("GET","https://issuer.invalid/report").prepare()
    with pytest.raises(ValueError):
        adapter.build_connection_pool_key_attributes(request,verify,None)


def test_explicit_ca_bundle_does_not_inherit_native_context(tmp_path):
    import certifi
    adapter=VerifiedTLSAdapter(backend="system")
    request=requests.Request("GET","https://issuer.invalid/report").prepare()
    _,pool=adapter.build_connection_pool_key_attributes(request,certifi.where(),None)
    assert pool["ssl_context"] is None
    assert pool["ca_certs"]==certifi.where()
    assert pool["cert_reqs"]=="CERT_REQUIRED"
    with pytest.raises(ValueError,match="CA bundle not found"):
        configure_session(config(ca_bundle="missing.pem"),root=tmp_path)


def test_project_relative_bundle_and_environment_override(tmp_path,monkeypatch):
    import certifi
    bundle=tmp_path/"test.pem"
    bundle.write_bytes(Path(certifi.where()).read_bytes())
    session=configure_session(config(ca_bundle="test.pem"),root=tmp_path)
    assert session.verify==str(bundle.resolve())
    monkeypatch.setenv("REQUESTS_CA_BUNDLE",str(bundle))
    settings=session.merge_environment_settings("https://issuer.invalid/",{},False,None,None)
    assert settings["verify"]==str(bundle)


@pytest.mark.parametrize("backend", [False, "insecure", "unknown"])
def test_invalid_backend_rejected(backend):
    with pytest.raises(ValueError,match="tls_backend"):
        configure_session(config(tls_backend=backend))


def test_no_global_ssl_monkey_patch_and_both_clients_share_fix(tmp_path):
    original=ssl.SSLContext
    sources=config(tls_backend="system",respect_robots=True,max_file_bytes=100000)
    collector=Collector(tmp_path,sources)
    discovery=DiscoveryClient(tmp_path,sources,load_config(Path(__file__).parents[1],"discovery"))
    assert ssl.SSLContext is original
    assert collector.session.verify is discovery.session.verify is True
    assert collector.session.get_adapter("https://issuer.invalid").tls_backend=="system"
    assert discovery.session.get_adapter("https://issuer.invalid").tls_backend=="system"
