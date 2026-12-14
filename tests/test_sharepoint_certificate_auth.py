"""Offline certificate assertions and shared file/list client contracts."""
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import traceback
from types import SimpleNamespace

os.environ['PYTHON_DOTENV_DISABLED'] = '1'

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

from src.sharepoint_auth import (CertificateAssertion, SharePointAuthenticationError,
                                 authentication_mode, certificate_credential, CONFIG_ERROR, TOKEN_ERROR)
from src.sharepoint_client import SharePointClient
from src.sharepoint_list_client import SharePointListClient

TENANT = 'a87255bb-ca4b-4ada-9354-5e0579f6e68f'
CLIENT = '2d383586-dfba-4058-81e0-a62ab1b426f8'
CANARY = 'synthetic-response-must-never-appear'


def material(*, bits=2048, ca=False, offset=timedelta(days=-1), duration=timedelta(days=2), other_key=False, basic_constraints=True):
    key = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    public = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key() if other_key else key.public_key()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'offline synthetic test')])
    before = datetime.now(timezone.utc) + offset
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(public)
               .serial_number(x509.random_serial_number()).not_valid_before(before).not_valid_after(before + duration))
    if basic_constraints:
        builder = builder.add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
    cert = builder.sign(key, hashes.SHA256())
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    certificate = cert.public_bytes(serialization.Encoding.PEM).decode()
    return key, cert, private + certificate


@pytest.fixture(scope='module')
def valid():
    return material()


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for field in ('SHAREPOINT_AUTH_MODE', 'SHAREPOINT_CLIENT_SECRET', 'SHAREPOINT_CLIENT_CERTIFICATE_PEM',
                  'SHAREPOINT_TENANT_ID', 'SHAREPOINT_CLIENT_ID'):
        monkeypatch.delenv(field, raising=False)
    def denied(*args, **kwargs):
        pytest.fail('network not intercepted')
    monkeypatch.setattr(socket.socket, 'connect', denied)
    monkeypatch.setattr(socket, 'create_connection', denied)
    monkeypatch.setattr('requests.post', denied)


def configure(monkeypatch, pem):
    monkeypatch.setenv('SHAREPOINT_AUTH_MODE', 'certificate')
    monkeypatch.setenv('SHAREPOINT_TENANT_ID', TENANT)
    monkeypatch.setenv('SHAREPOINT_CLIENT_ID', CLIENT)
    monkeypatch.setenv('SHAREPOINT_CLIENT_CERTIFICATE_PEM', pem)


def decode_part(part):
    return base64.urlsafe_b64decode(part + '=' * (-len(part) % 4))


def test_actual_ps256_signature_and_exact_assertion_contract(valid):
    key, cert, pem = valid
    assertion = CertificateAssertion(TENANT, CLIENT, pem)
    first, second = assertion.token_data(), assertion.token_data()
    assert 'client_secret' not in first and first['scope'] == 'https://graph.microsoft.com/.default'
    assert first['client_assertion_type'] == 'urn:ietf:params:oauth:client-assertion-type:jwt-bearer'
    head, claims, sig = first['client_assertion'].split('.')
    header, body = json.loads(decode_part(head)), json.loads(decode_part(claims))
    cert.public_key().verify(decode_part(sig), (head + '.' + claims).encode(),
                             padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32), hashes.SHA256())
    digest = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).digest()
    assert header == {'alg': 'PS256', 'typ': 'JWT', 'x5t#S256': base64.urlsafe_b64encode(digest).rstrip(b'=').decode()}
    assert body['iss'] == body['sub'] == CLIENT
    assert body['aud'] == 'https://login.microsoftonline.com/' + TENANT + '/oauth2/v2.0/token'
    assert body['iat'] == body['nbf'] and 0 < body['exp'] - body['iat'] <= 300
    assert body['jti'] != json.loads(decode_part(second['client_assertion'].split('.')[1]))['jti']
    assert 'PRIVATE KEY' not in repr(assertion)


@pytest.mark.parametrize('options', [dict(other_key=True), dict(bits=1024), dict(ca=True),
    dict(offset=timedelta(days=1)), dict(offset=timedelta(days=-3), duration=timedelta(days=1))])
def test_reject_mismatch_weak_ca_future_expired(options):
    with pytest.raises(SharePointAuthenticationError, match=CONFIG_ERROR):
        CertificateAssertion(TENANT, CLIENT, material(**options)[2])


def test_leaf_without_basic_constraints_is_accepted():
    assert CertificateAssertion(TENANT, CLIENT, material(basic_constraints=False)[2]).token_data()['client_assertion']


def replace_payload(pem, label, transform):
    start, end = '-----BEGIN ' + label + '-----', '-----END ' + label + '-----'
    prefix, rest = pem.split(start)
    encoded, suffix = rest.split(end)
    compact = encoded.replace('\n', '').replace('\r', '')
    return prefix + start + '\n' + transform(compact) + '\n' + end + suffix


@pytest.mark.parametrize('label', ['PRIVATE KEY', 'CERTIFICATE'])
def test_der_trailing_bytes_are_rejected_without_echoing_material(valid, label):
    malformed = replace_payload(valid[2], label, lambda v: base64.b64encode(base64.b64decode(v) + CANARY.encode()).decode())
    with pytest.raises(SharePointAuthenticationError) as caught:
        CertificateAssertion(TENANT, CLIENT, malformed)
    assert str(caught.value) == CONFIG_ERROR
    formatted = ''.join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert CANARY not in formatted and malformed not in formatted


@pytest.mark.parametrize('label', ['PRIVATE KEY', 'CERTIFICATE'])
def test_noncanonical_base64_is_rejected(valid, label):
    malformed = replace_payload(valid[2], label, lambda v: v + '=')
    with pytest.raises(SharePointAuthenticationError, match=CONFIG_ERROR):
        CertificateAssertion(TENANT, CLIENT, malformed)


@pytest.mark.parametrize('transform', [lambda v: '', lambda v: CANARY,
    lambda v: v + CANARY, lambda v: v + v, lambda v: v.replace('\n', r'\n'),
    lambda v: v.replace('PRIVATE KEY', 'RSA PRIVATE KEY'), lambda v: v + '\N{SNOWMAN}',
    lambda v: v + (' ' * 16384), lambda v: v.split('-----BEGIN CERTIFICATE-----')[0]])
def test_strict_pem_and_safe_configuration_errors(valid, transform):
    with pytest.raises(SharePointAuthenticationError) as caught:
        CertificateAssertion(TENANT, CLIENT, transform(valid[2]))
    assert str(caught.value) == CONFIG_ERROR and caught.value.__cause__ is None
    assert CANARY not in ''.join(traceback.format_exception(caught.type, caught.value, caught.tb))


@pytest.mark.parametrize('tenant,client', [('invalid', CLIENT), (TENANT, 'invalid'), ('0' * 32, CLIENT)])
def test_certificate_ids_must_be_nonzero_canonical_uuids(valid, tenant, client):
    with pytest.raises(SharePointAuthenticationError):
        CertificateAssertion(tenant, client, valid[2])


def test_certificate_validity_is_checked_again_when_signing(valid):
    cert = valid[1]
    assertion = CertificateAssertion(TENANT, CLIENT, valid[2])
    assertion._clock = lambda: cert.not_valid_after_utc.timestamp() + 1
    with pytest.raises(SharePointAuthenticationError, match=TOKEN_ERROR):
        assertion.token_data()


def test_signer_failure_hides_cause_and_material(monkeypatch, valid):
    assertion = CertificateAssertion(TENANT, CLIENT, valid[2])
    def failed(*args, **kwargs):
        raise RuntimeError(CANARY)
    monkeypatch.setattr('src.sharepoint_auth.jwt.encode', failed)
    with pytest.raises(SharePointAuthenticationError) as caught:
        assertion.token_data()
    assert str(caught.value) == TOKEN_ERROR and caught.value.__cause__ is None
    assert CANARY not in ''.join(traceback.format_exception(caught.type, caught.value, caught.tb))


def test_modes_reject_unknown_mixed_and_incomplete_config(monkeypatch, valid):
    assert authentication_mode({}) == 'client_secret'
    for settings in ({'SHAREPOINT_AUTH_MODE': ''}, {'SHAREPOINT_AUTH_MODE': 'auto'},
                     {'SHAREPOINT_CLIENT_CERTIFICATE_PEM': valid[2]},
                     {'SHAREPOINT_CLIENT_SECRET': '@Microsoft.KeyVault(SecretUri=synthetic)'},
                     {'SHAREPOINT_AUTH_MODE': 'certificate', 'SHAREPOINT_CLIENT_SECRET': ' '},
                     {'SHAREPOINT_AUTH_MODE': 'certificate', 'SHAREPOINT_CLIENT_SECRET': CANARY}):
        with pytest.raises(SharePointAuthenticationError):
            authentication_mode(settings)
    assert authentication_mode({'SHAREPOINT_AUTH_MODE': ' Certificate '}) == 'certificate'
    with pytest.raises(SharePointAuthenticationError):
        certificate_credential({'SHAREPOINT_AUTH_MODE': 'certificate'})
    configure(monkeypatch, '@Microsoft.KeyVault(SecretUri=synthetic)')
    with pytest.raises(SharePointAuthenticationError):
        SharePointClient()


@pytest.mark.parametrize('client_type', [SharePointClient, SharePointListClient])
def test_file_list_and_manual_shared_clients_send_assertions_without_redirects(monkeypatch, valid, client_type):
    configure(monkeypatch, valid[2]); calls = []
    def post(url, **kwargs):
        calls.append((url, kwargs))
        return SimpleNamespace(status_code=200, json=lambda: dict(access_token='synthetic-token', expires_in=3600))
    monkeypatch.setattr('requests.post', post)
    client = client_type()
    assert client._headers() == {'Authorization': 'Bearer synthetic-token'}
    url, kwargs = calls[0]
    assert url == 'https://login.microsoftonline.com/' + TENANT + '/oauth2/v2.0/token'
    assert kwargs['allow_redirects'] is False and kwargs['timeout'] == 15
    assert 'client_assertion' in kwargs['data'] and 'client_secret' not in kwargs['data']
    assert client.client_secret == ''


@pytest.mark.parametrize('failure', ['transport', 'redirect', 'denied', 'json', 'malformed'])
def test_token_failures_are_fixed_safe_and_never_fallback(monkeypatch, valid, failure):
    configure(monkeypatch, valid[2]); calls = []
    def post(*args, **kwargs):
        calls.append(kwargs['data'])
        if failure == 'transport':
            raise RuntimeError(CANARY)
        def result():
            if failure == 'json':
                raise ValueError(CANARY)
            return {'error_description': CANARY} if failure == 'malformed' else {}
        return SimpleNamespace(status_code=302 if failure == 'redirect' else 403 if failure == 'denied' else 200, json=result)
    monkeypatch.setattr('requests.post', post)
    client = SharePointClient()
    with pytest.raises(SharePointAuthenticationError) as caught:
        client._get_token()
    assert str(caught.value) == TOKEN_ERROR and caught.value.__cause__ is None
    assert CANARY not in ''.join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert len(calls) == 1 and all('client_secret' not in v for v in calls)
    assert client._token == '' and client._token_expiry == 0


def test_serialized_refresh_cache_and_new_nonce(monkeypatch, valid):
    configure(monkeypatch, valid[2]); calls = []
    def post(*args, **kwargs):
        calls.append(kwargs['data']['client_assertion']); time.sleep(0.01)
        return SimpleNamespace(status_code=200, json=lambda: dict(access_token='synthetic-token', expires_in=3600))
    monkeypatch.setattr('requests.post', post)
    client = SharePointClient()
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert list(pool.map(lambda _: client._get_token(), range(5))) == ['synthetic-token'] * 5
    assert len(calls) == 1
    client._token_expiry = 0
    assert client._get_token() == 'synthetic-token' and len(calls) == 2 and calls[0] != calls[1]


def test_expired_certificate_cannot_return_a_still_cached_token(monkeypatch, valid):
    configure(monkeypatch, valid[2]); calls = []
    def post(*args, **kwargs):
        calls.append(1)
        return SimpleNamespace(status_code=200, json=lambda: dict(access_token='synthetic-token', expires_in=3600))
    monkeypatch.setattr('requests.post', post)
    client = SharePointClient()
    assert client._get_token() == 'synthetic-token'
    client._certificate_credential._clock = lambda: valid[1].not_valid_after_utc.timestamp() + 1
    with pytest.raises(SharePointAuthenticationError, match=TOKEN_ERROR):
        client._get_token()
    assert calls == [1] and client._token == ''


def test_certificate_expiring_during_response_cannot_publish_token(monkeypatch, valid):
    configure(monkeypatch, valid[2]); calls = []
    client = SharePointClient()
    def post(*args, **kwargs):
        calls.append(1)
        def result():
            client._certificate_credential._clock = lambda: valid[1].not_valid_after_utc.timestamp() + 1
            return dict(access_token='synthetic-token', expires_in=3600)
        return SimpleNamespace(status_code=200, json=result)
    monkeypatch.setattr('requests.post', post)
    with pytest.raises(SharePointAuthenticationError, match=TOKEN_ERROR):
        client._get_token()
    assert calls == [1] and client._token == '' and client._token_expiry == 0


def test_legacy_password_request_remains_default(monkeypatch):
    monkeypatch.setenv('SHAREPOINT_CLIENT_SECRET', 'synthetic-password'); calls = []
    def post(*args, **kwargs):
        calls.append(kwargs['data'])
        return SimpleNamespace(raise_for_status=lambda: None,
                               json=lambda: dict(access_token='synthetic-token', expires_in=3600))
    monkeypatch.setattr('requests.post', post)
    assert SharePointClient()._get_token() == 'synthetic-token'
    assert calls[0]['client_secret'] == 'synthetic-password' and 'client_assertion' not in calls[0]


def test_cli_configuration_accepts_certificate_without_password(monkeypatch, valid):
    from src.config import Config
    configure(monkeypatch, valid[2]); monkeypatch.setattr(Config, 'TEST_MODE', False)
    for field in ('ANTHROPIC_API_KEY', 'SHAREPOINT_SITE_ID', 'SHAREPOINT_DRIVE_ID', 'MCP_INTERNAL_SECRET'):
        monkeypatch.setenv(field, 'synthetic')
    Config.validate()
    monkeypatch.setenv('SHAREPOINT_CLIENT_SECRET', CANARY)
    with pytest.raises(SharePointAuthenticationError, match=CONFIG_ERROR):
        Config.validate()


def test_runtime_configuration_validates_without_graph_requests(monkeypatch, valid):
    from src.config import Config
    monkeypatch.setattr(Config, 'TEST_MODE', True)
    Config.validate_runtime()  # Absent legacy credentials remain permitted here.
    configure(monkeypatch, valid[2])
    Config.validate_runtime()
    monkeypatch.setenv('SHAREPOINT_CLIENT_SECRET', CANARY)
    with pytest.raises(SharePointAuthenticationError, match=CONFIG_ERROR):
        Config.validate_runtime()


def test_real_app_import_rejects_invalid_certificate_before_readiness(monkeypatch):
    configure(monkeypatch, CANARY)
    environment = os.environ.copy()
    environment.update(PYTHON_DOTENV_DISABLED='1', PYTHONDONTWRITEBYTECODE='1', TEST_MODE='true')
    result = subprocess.run([sys.executable, '-c', 'import src.app'], capture_output=True, text=True,
                            env=environment, timeout=30)
    assert result.returncode != 0 and CONFIG_ERROR in result.stderr
    assert CANARY not in result.stderr + result.stdout


STAFF = "11111111-2222-4333-8444-555555555555"
TESTER = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
BASE_URL = "https://staff.example.test"


@pytest.fixture(scope="module")
def staff_pair():
    return material()


@pytest.fixture
def pilot(monkeypatch, valid, staff_pair):
    from src.config import Config
    configure(monkeypatch, valid[2])
    for name, value in dict(MSAL_AUTH_MODE="certificate", MSAL_CLIENT_CERTIFICATE_PEM=staff_pair[2],
                            MSAL_ALLOWED_OBJECT_ID=TESTER, MSAL_TENANT_ID=TENANT,
                            APP_READ_ONLY="true", INGEST_POLLER_ENABLED="false").items():
        monkeypatch.setenv(name, value)
    for name, value in dict(MSAL_CLIENT_ID=STAFF, MSAL_TENANT_ID=TENANT, MSAL_CLIENT_SECRET="",
                            MSAL_AUTHORITY=f"https://login.microsoftonline.com/{TENANT}",
                            APP_BASE_URL=BASE_URL, MSAL_REDIRECT_URI=BASE_URL + "/auth/callback",
                            SESSION_COOKIE_SECURE=True, SESSION_COOKIE_SAMESITE="Lax",
                            DEV_AUTH_BYPASS=False, TEST_MODE=False, FLASK_SECRET_KEY="x" * 48,
                            STORAGE_MODE="sharepoint", SHAREPOINT_DRIVE_ID="test-drive",
                            SHAREPOINT_LIST_NAME="99999999-2222-4333-8444-555555555555",
                            SHAREPOINT_SITE_ID="test-site", ALLOW_LEGACY_UNVERIFIED_DELIVERY=False).items():
        monkeypatch.setattr(Config, name, value)
    return Config


@pytest.mark.parametrize("field,value", [
    ("MSAL_CLIENT_ID", CLIENT), ("MSAL_CLIENT_SECRET", CANARY), ("MSAL_AUTH_MODE", "client_secret"),
    ("MSAL_AUTH_MODE", "other"), ("MSAL_CLIENT_CERTIFICATE_PEM", ""), ("MSAL_ALLOWED_OBJECT_ID", ""),
    ("MSAL_TENANT_ID", STAFF), ("SESSION_COOKIE_SECURE", False), ("TEST_MODE", True),
    ("MSAL_REDIRECT_URI", "https://other.example.test/auth/callback"), ("STORAGE_MODE", "local"),
    ("SHAREPOINT_LIST_NAME", "Assets"), ("APP_READ_ONLY", "false"), ("INGEST_POLLER_ENABLED", "true"),
    ("ALLOW_LEGACY_UNVERIFIED_DELIVERY", True),
])
def test_pilot_rejects_unsafe_settings(pilot, monkeypatch, field, value):
    if hasattr(pilot, field):
        monkeypatch.setattr(pilot, field, value)
    else:
        monkeypatch.setenv(field, value)
    with pytest.raises(ValueError) as exc:
        pilot.validate_runtime()
    assert CANARY not in str(exc.value)


def test_pilot_requires_distinct_reader(pilot, monkeypatch, valid):
    monkeypatch.setenv("MSAL_CLIENT_CERTIFICATE_PEM", valid[2])
    with pytest.raises(ValueError, match="Invalid pilot"):
        pilot.validate_runtime()
    monkeypatch.delenv("SHAREPOINT_CLIENT_CERTIFICATE_PEM")
    monkeypatch.delenv("SHAREPOINT_AUTH_MODE")
    with pytest.raises(ValueError, match="Invalid pilot"):
        pilot.validate_runtime()


def test_real_msal_authorization_code_uses_fresh_staff_assertions(pilot, staff_pair, monkeypatch):
    import jwt
    import msal
    from urllib.parse import parse_qs, urlsplit
    from requests import Response
    import src.app as web

    policy = pilot.validate_runtime()
    monkeypatch.setattr(web, "Config", pilot)
    monkeypatch.setattr(web, "_pilot_sign_in", policy)
    monkeypatch.setattr(web, "_msal_app_instance", None)
    calls = []

    def response(status, body):
        r = Response()
        r.status_code = status
        r._content = json.dumps(body).encode()
        return r

    provider_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class OfflineEntra:
        def get(self, url, **kwargs):
            assert url == pilot.MSAL_AUTHORITY + "/v2.0/.well-known/openid-configuration"
            return response(200, dict(issuer=pilot.MSAL_AUTHORITY + "/v2.0",
                                      authorization_endpoint=pilot.MSAL_AUTHORITY + "/oauth2/v2.0/authorize",
                                      token_endpoint=policy.signer.token_url))

        def post(self, url, data, **kwargs):
            assert url == policy.signer.token_url
            assert data["grant_type"] == "authorization_code" and data["client_id"] == STAFF
            assert sorted(data["scope"].split()) == ["openid", "profile"]
            assert "client_secret" not in data and data["client_assertion_type"].endswith(":jwt-bearer")
            claims = jwt.decode(data["client_assertion"], staff_pair[1].public_key(),
                                algorithms=["PS256"], audience=url, issuer=STAFF)
            assert claims["sub"] == STAFF
            calls.append(claims["jti"])
            if len(calls) == 1:
                return response(400, {"error": "invalid_grant"})
            now = int(time.time())
            identity = dict(iss=pilot.MSAL_AUTHORITY + "/v2.0", tid=TENANT, oid=TESTER,
                            aud=STAFF, sub="offline-tester", nonce=query["nonce"][0],
                            iat=now, nbf=now, exp=now + 300)
            return response(200, dict(id_token=jwt.encode(identity, provider_key, algorithm="RS256"),
                                      access_token=CANARY, scope="openid profile",
                                      expires_in=300, token_type="Bearer"))

    constructor = msal.ConfidentialClientApplication
    monkeypatch.setattr(msal, "ConfidentialClientApplication",
                        lambda *a, **kw: constructor(*a, http_client=OfflineEntra(), **kw))
    monkeypatch.setitem(web.app.config, "SECRET_KEY", pilot.FLASK_SECRET_KEY)
    monkeypatch.setitem(web.app.config, "SESSION_COOKIE_SECURE", True)
    client = web.app.test_client()
    for expected in (401, 302):
        start = client.get("/login", base_url=BASE_URL)
        assert start.status_code == 302
        query = parse_qs(urlsplit(start.location).query)
        assert query["client_id"] == [STAFF]
        assert query["redirect_uri"] == [pilot.MSAL_REDIRECT_URI]
        assert sorted(query["scope"][0].split()) == ["openid", "profile"]
        result = client.get("/auth/callback", base_url=BASE_URL,
                            query_string={"code": "synthetic", "state": query["state"][0]})
        assert result.status_code == expected
        with client.session_transaction(base_url=BASE_URL) as session:
            assert "auth_flow" not in session and CANARY not in str(dict(session))
            if expected == 302:
                assert policy.accepts(session["user"])
            else:
                assert "user" not in session
    assert len(set(calls)) == 2


IDENTITY_FLOW = {"state": "test", "scope": ["profile", "openid"],
                 "auth_uri": "https://login.example.test/authorize?scope=openid%20profile"}


@pytest.mark.parametrize("added", ["User.Read", "offline_access", "email", "https://graph.microsoft.com/.default"])
def test_pilot_refuses_broader_redirects_and_stale_flows(pilot, monkeypatch, added):
    import src.app as web
    policy = pilot.validate_runtime()
    monkeypatch.setattr(web, "Config", pilot)
    monkeypatch.setattr(web, "_pilot_sign_in", policy)
    monkeypatch.setitem(web.app.config, "SECRET_KEY", pilot.FLASK_SECRET_KEY)
    client = web.app.test_client()
    flow = dict(IDENTITY_FLOW, auth_uri=IDENTITY_FLOW["auth_uri"] + "+" + added)
    def unexpected_exchange(*args, **kwargs):
        pytest.fail("A stale pilot flow must not reach the token endpoint")
    monkeypatch.setattr(web, "_msal_app", lambda: SimpleNamespace(
        initiate_auth_code_flow=lambda *a, **kw: flow, acquire_token_by_auth_code_flow=unexpected_exchange))
    assert client.get("/login", base_url=BASE_URL).status_code == 503
    with client.session_transaction(base_url=BASE_URL) as session:
        assert "auth_flow" not in session
        session["auth_flow"] = dict(IDENTITY_FLOW, scope=["openid", "profile", added])
    assert client.get("/auth/callback", base_url=BASE_URL).status_code == 401
    with client.session_transaction(base_url=BASE_URL) as session:
        assert "auth_flow" not in session and "user" not in session


def test_nonpilot_sign_in_keeps_configured_scopes(pilot, monkeypatch):
    import src.app as web
    monkeypatch.setattr(web, "Config", pilot)
    monkeypatch.setattr(web, "_pilot_sign_in", None)
    monkeypatch.setitem(web.app.config, "SECRET_KEY", pilot.FLASK_SECRET_KEY)
    seen = []
    def initiate(scopes, **kwargs):
        seen.append(scopes)
        return {"auth_uri": BASE_URL + "/authorize"}
    monkeypatch.setattr(web, "_msal_app", lambda: SimpleNamespace(initiate_auth_code_flow=initiate))
    assert web.app.test_client().get("/login", base_url=BASE_URL).status_code == 302
    assert seen == [["User.Read"]]


def test_pilot_callback_and_cookie_policy(pilot, monkeypatch):
    import src.app as web
    monkeypatch.setattr(web, "Config", pilot)
    monkeypatch.setattr(web, "_pilot_sign_in", pilot.validate_runtime())
    monkeypatch.setitem(web.app.config, "SECRET_KEY", pilot.FLASK_SECRET_KEY)
    monkeypatch.setitem(web.app.config, "SESSION_COOKIE_SECURE", True)
    client = web.app.test_client()
    good = dict(tid=TENANT, oid=TESTER, aud=STAFF, exp=int(time.time()) + 300)
    result = {}
    monkeypatch.setattr(web, "_msal_app", lambda: SimpleNamespace(acquire_token_by_auth_code_flow=lambda *_: result))
    for change in (dict(oid=STAFF), dict(tid=STAFF), dict(aud=CLIENT), dict(exp=0), dict(exp=None),
                   dict(auth="bypass"), dict(oid=None), {}):
        result.clear()
        result.update(id_token_claims={**good, **change, "extra": CANARY}, access_token=CANARY)
        with client.session_transaction(base_url=BASE_URL) as session:
            session["auth_flow"] = dict(IDENTITY_FLOW)
            session["user"] = good
        response = client.get("/auth/callback", base_url=BASE_URL)
        assert response.status_code == (401 if change else 302)
        with client.session_transaction(base_url=BASE_URL) as session:
            assert "auth_flow" not in session and CANARY not in str(dict(session))
            assert session.get("user") == (None if change else good)
    with client.session_transaction(base_url=BASE_URL) as session:
        session["user"] = dict(good, oid=STAFF)
    client.get("/", base_url=BASE_URL)
    with client.session_transaction(base_url=BASE_URL) as session:
        assert "user" not in session

    result.clear()
    result.update(error="invalid_grant", error_description=CANARY)
    with client.session_transaction(base_url=BASE_URL) as session:
        session["auth_flow"] = dict(IDENTITY_FLOW)
    denied = client.get("/auth/callback", base_url=BASE_URL)
    assert denied.status_code == 401 and CANARY.encode() not in denied.data
