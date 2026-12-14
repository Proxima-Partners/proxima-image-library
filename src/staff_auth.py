"""Single-user pilot sign-in. MSAL owns the authorization code and ID token checks."""
from dataclasses import dataclass
import os
import time
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from src.sharepoint_auth import CertificateAssertion


@dataclass(frozen=True, repr=False)
class PilotSignIn:
    signer: CertificateAssertion
    object_id: str

    @staticmethod
    def accepts_flow(flow):
        """Both the redirect and the code exchange must request identity only."""
        if not isinstance(flow, dict):
            return False
        scopes = flow.get("scope")
        uri = flow.get("auth_uri")
        if not isinstance(scopes, list) or not isinstance(uri, str):
            return False
        try:
            query = parse_qs(urlsplit(uri).query, keep_blank_values=True)
        except ValueError:
            return False
        requested = query.get("scope", [])
        return (len(requested) == 1 and sorted(requested[0].split()) == ["openid", "profile"]
                and len(scopes) == 2 and "openid" in scopes and "profile" in scopes)

    def accepts(self, claims):
        # Apply the same policy to signed cookies issued before a configuration change.
        return (isinstance(claims, dict)
                and claims.get("tid") == self.signer.tenant_id
                and claims.get("oid") == self.object_id
                and claims.get("aud") == self.signer.client_id
                and type(claims.get("exp")) is int and claims["exp"] > time.time()
                and claims.get("auth") != "bypass")


def staff_sign_in(config, reader):
    mode = os.getenv("MSAL_AUTH_MODE", "client_secret").strip().lower()
    pem = os.getenv("MSAL_CLIENT_CERTIFICATE_PEM", "")
    oid = os.getenv("MSAL_ALLOWED_OBJECT_ID", "")
    if mode == "client_secret" and not pem and not oid:
        return None

    try:
        base = urlsplit(config.APP_BASE_URL)
        if (mode != "certificate" or config.MSAL_CLIENT_SECRET or reader is None
                or config.STORAGE_MODE != "sharepoint" or config.ALLOW_LEGACY_UNVERIFIED_DELIVERY
                or os.getenv("APP_READ_ONLY") != "true" or os.getenv("INGEST_POLLER_ENABLED") != "false"
                or not config.SHAREPOINT_DRIVE_ID or not config.SHAREPOINT_SITE_ID
                or not UUID(config.SHAREPOINT_LIST_NAME).int
                or str(UUID(config.SHAREPOINT_LIST_NAME)) != config.SHAREPOINT_LIST_NAME
                or config.TEST_MODE or config.DEV_AUTH_BYPASS or not config.SESSION_COOKIE_SECURE
                or config.SESSION_COOKIE_SAMESITE != "Lax"
                or not base.hostname or config.APP_BASE_URL != f"https://{base.hostname}"
                or config.MSAL_REDIRECT_URI != config.APP_BASE_URL + "/auth/callback"
                or not UUID(oid).int or str(UUID(oid)) != oid
                or os.getenv("MSAL_TENANT_ID") != reader.tenant_id
                or config.MSAL_TENANT_ID != reader.tenant_id
                or config.MSAL_AUTHORITY != f"https://login.microsoftonline.com/{reader.tenant_id}"):
            raise ValueError()
        signer = CertificateAssertion(config.MSAL_TENANT_ID, config.MSAL_CLIENT_ID, pem)
        if (signer.client_id == reader.client_id or signer.uses_same_key(reader)
                or config.FLASK_SECRET_KEY in {pem, os.getenv("SHAREPOINT_CLIENT_CERTIFICATE_PEM")}):
            raise ValueError()
        return PilotSignIn(signer, oid)
    except ValueError:
        raise ValueError("Invalid pilot sign-in configuration") from None
