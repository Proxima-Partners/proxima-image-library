import pytest
from manager.identity import DelegatedIdentity, IdentityUnavailable

TENANT = '11111111-1111-1111-1111-111111111111'
CLIENT = '22222222-2222-2222-2222-222222222222'
ADMIN = '33333333-3333-3333-3333-333333333333'
SCOPE = 'https://graph.microsoft.com/Files.Read'


class FakeMSAL:
    def __init__(self, client_id, authority):
        self.client_id = client_id
        self.authority = authority
        self.calls = []
        self.result = {'access_token': 'synthetic-test-token', 'expires_in': 3600,
                       'id_token_claims': {'tid': TENANT, 'oid': ADMIN}}
        self.removed = []

    def acquire_token_interactive(self, **kwargs):
        self.calls.append(kwargs)
        return self.result

    def get_accounts(self):
        return [{'id': 'synthetic'}]

    def remove_account(self, account):
        self.removed.append(account)


def adapter(**kwargs):
    return DelegatedIdentity(enabled=True, tenant_id=TENANT, client_id=CLIENT, scopes=[SCOPE],
                             approved_scopes=[SCOPE], allowed_admin_ids=[ADMIN], client_factory=FakeMSAL, **kwargs)


def test_demo_disabled_constructs_no_client_and_no_token():
    identity = DelegatedIdentity(client_factory=lambda *a, **k: pytest.fail('No discovery or browser action allowed'))
    assert identity.client is None
    with pytest.raises(IdentityUnavailable, match='disabled'):
        identity.sign_in()
    with pytest.raises(IdentityUnavailable, match='disabled'):
        identity.graph_token()


def test_explicit_configuration_and_accepted_scopes_required():
    identity = DelegatedIdentity(enabled=True, client_factory=lambda *a, **k: pytest.fail('No requests allowed'))
    with pytest.raises(IdentityUnavailable):
        identity.sign_in()
    identity = adapter()
    identity.approved_scopes = frozenset()
    with pytest.raises(IdentityUnavailable, match='not been accepted'):
        identity.sign_in()
    assert identity.client is None


def test_sign_in_uses_standard_msal_interactive_flow_and_keeps_token_out_of_profile():
    identity = adapter()
    assert identity.client is None
    profile = identity.sign_in()
    assert identity.client.authority == 'https://login.microsoftonline.com/' + TENANT
    assert identity.client.calls == [{'scopes': [SCOPE], 'prompt': 'select_account'}]
    assert profile['administrator_id'] == ADMIN
    assert 'synthetic-test-token' not in str(profile)
    assert identity.graph_token() == 'synthetic-test-token'


def test_denied_or_wrong_tenant_clears_access():
    identity = adapter()
    identity.sign_in()
    client = identity.client
    client.result['id_token_claims']['tid'] = CLIENT
    with pytest.raises(IdentityUnavailable, match='not an authorized'):
        identity.sign_in()
    assert identity.client is None
    assert client.removed
    with pytest.raises(IdentityUnavailable, match='Sign in'):
        identity.graph_token()


def test_expired_session_and_cancelled_sign_in():
    now = [100]
    identity = adapter(clock=lambda: now[0])
    identity.sign_in()
    now[0] = 4000
    with pytest.raises(IdentityUnavailable, match='Sign in'):
        identity.graph_token()
    identity.client.result = {'error': 'user_cancelled', 'error_description': 'Must not be reflected'}
    with pytest.raises(IdentityUnavailable, match='did not complete'):
        identity.sign_in()
    assert identity._result is None


def test_sign_out_removes_accounts_and_memory_token():
    identity = adapter()
    identity.sign_in()
    client = identity.client
    identity.sign_out()
    assert client.removed == [{'id': 'synthetic'}]
    assert identity.client is None
    with pytest.raises(IdentityUnavailable):
        identity.graph_token()


def test_package_preserves_virtualenv_interpreter_path(tmp_path, monkeypatch):
    from scripts.package_manager import package
    import plistlib
    import subprocess
    calls = []
    monkeypatch.setattr(subprocess, 'run', lambda command, **kwargs: calls.append(command))
    from pathlib import Path
    original_exists = Path.exists
    monkeypatch.setattr(Path, 'exists', lambda path: True if str(path) == '/usr/bin/swiftc' else original_exists(path))
    python = '/Users/mike-j4c/Projects/proxima-image-library/.venv/bin/python'
    output = package(tmp_path / 'Demo.app', tmp_path / 'state', python)
    with (output / 'Contents/Resources/launch.plist').open('rb') as file:
        config = plistlib.load(file)
    assert config['python'] == python
    assert config['runner'].endswith('/scripts/run_manager.py')
    assert any('ManagerWindow.swift' in arg for arg in calls[0])
    assert '-module-cache-path' in calls[0]
