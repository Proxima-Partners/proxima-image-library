"""Configuration-only delegated identity boundary for the future live adapter.

Local demonstrations never instantiate this adapter in enabled mode. No token,
credential, browser action or identity request happens at import or construction.
"""
import time
import uuid


class IdentityUnavailable(ValueError):
    pass


class DelegatedIdentity:
    def __init__(self, *, enabled=False, tenant_id='', client_id='', scopes=(),
                 approved_scopes=(), allowed_admin_ids=(), client_factory=None, clock=time.time):
        self.enabled = enabled is True
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.scopes = tuple(scopes)
        self.approved_scopes = frozenset(approved_scopes)
        self.allowed_admin_ids = frozenset(str(v).lower() for v in allowed_admin_ids)
        self.client_factory = client_factory
        self.clock = clock
        self.client = None
        self._result = None
        self._expires_at = 0

    def _configuration(self):
        if not self.enabled:
            raise IdentityUnavailable('Microsoft sign-in is disabled in the local demonstration.')
        try:
            uuid.UUID(self.tenant_id)
            uuid.UUID(self.client_id)
            for identity in self.allowed_admin_ids:
                uuid.UUID(identity)
        except (ValueError, TypeError, AttributeError) as exc:
            raise IdentityUnavailable('Explicit tenant, public client and administrator IDs are required.') from exc
        if not self.allowed_admin_ids:
            raise IdentityUnavailable('An accepted administrator allowlist is required.')
        if not self.scopes or any(not isinstance(s, str) or not s.strip() for s in self.scopes):
            raise IdentityUnavailable('Explicit delegated Graph scopes are required.')
        if not set(self.scopes).issubset(self.approved_scopes):
            raise IdentityUnavailable('The requested Graph scopes have not been accepted for this adapter.')

    def sign_in(self):
        """Explicit future user action. MSAL owns system-browser OAuth and PKCE."""
        self._configuration()
        if self.client is None:
            if self.client_factory:
                self.client = self.client_factory(self.client_id,
                    authority='https://login.microsoftonline.com/' + self.tenant_id)
            else:
                import msal
                self.client = msal.PublicClientApplication(self.client_id,
                    authority='https://login.microsoftonline.com/' + self.tenant_id,
                    token_cache=msal.TokenCache())
        self._result = None
        self._expires_at = 0
        result = self.client.acquire_token_interactive(scopes=list(self.scopes), prompt='select_account')
        if not isinstance(result, dict) or not result.get('access_token'):
            # Never echo provider error descriptions, which may contain request data.
            raise IdentityUnavailable('Microsoft sign-in did not complete. No live access was enabled.')
        claims = result.get('id_token_claims', {})
        if str(claims.get('tid', '')).lower() != self.tenant_id.lower() or str(claims.get('oid', '')).lower() not in self.allowed_admin_ids:
            self.sign_out()
            raise IdentityUnavailable('This account is not an authorized library administrator.')
        try:
            lifetime = int(result.get('expires_in', 0))
        except (ValueError, TypeError):
            lifetime = 0
        if lifetime <= 30:
            raise IdentityUnavailable('The delegated session is expired or invalid. Sign in again.')
        self._result = result
        self._expires_at = self.clock() + lifetime - 30
        return {'administrator_id': claims['oid'], 'tenant_id': claims['tid'],
                'expires_at': self._expires_at, 'scopes': list(self.scopes)}

    def graph_token(self):
        self._configuration()
        if not self._result or self.clock() >= self._expires_at:
            self._result = None
            raise IdentityUnavailable('Sign in before using the live Graph adapter.')
        return self._result['access_token']

    def sign_out(self):
        self._result = None
        self._expires_at = 0
        if self.client is not None:
            for account in self.client.get_accounts():
                self.client.remove_account(account)
        self.client = None
