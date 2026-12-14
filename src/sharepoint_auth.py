"""Explicit SharePoint credential modes. Certificate material never appears in errors.

No files, credentials, token requests or configuration discovery happen on import.
"""
import base64
import hashlib
import os
import re
import time
import uuid
from datetime import datetime, timezone

import jwt
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


class SharePointAuthenticationError(ValueError):
    pass


CONFIG_ERROR = 'SharePoint authentication configuration is invalid'
TOKEN_ERROR = 'SharePoint certificate authentication failed'
_PEM = re.compile(r'-----BEGIN (PRIVATE KEY|CERTIFICATE)-----\r?\n[A-Za-z0-9+/=\r\n]+-----END \1-----')


def authentication_mode(environment=None):
    environment = os.environ if environment is None else environment
    try:
        mode = environment.get('SHAREPOINT_AUTH_MODE', 'client_secret').strip().lower()
        if mode not in {'client_secret', 'certificate'}:
            raise ValueError()
        secret = environment.get('SHAREPOINT_CLIENT_SECRET', '')
        pem = environment.get('SHAREPOINT_CLIENT_CERTIFICATE_PEM', '')
        if not isinstance(secret, str) or not isinstance(pem, str):
            raise ValueError()
        if (mode == 'client_secret' and pem.strip()) or (mode == 'certificate' and secret):
            raise ValueError()
        if secret.strip().lower().startswith('@microsoft.keyvault('):
            raise ValueError()
        return mode
    except Exception:
        raise SharePointAuthenticationError(CONFIG_ERROR) from None


class CertificateAssertion:
    """Validated, inline, unencrypted PKCS#8 RSA key and matching leaf certificate."""

    def __init__(self, tenant_id, client_id, pem, *, clock=time.time):
        try:
            for value in (tenant_id, client_id):
                if not isinstance(value, str) or str(uuid.UUID(value)) != value.lower() or not uuid.UUID(value).int:
                    raise ValueError()
            raw = pem.encode('ascii')
            if not 0 < len(raw) <= 16384:
                raise ValueError()
            matches = list(_PEM.finditer(pem))
            if (len(matches) != 2 or {m.group(1) for m in matches} != {'PRIVATE KEY', 'CERTIFICATE'}
                    or _PEM.sub('', pem).strip()):
                raise ValueError()
            blocks = {}
            for match in matches:
                label = match.group(1)
                payload = match.group(0).split('-----')[2]
                compact = payload.replace('\r', '').replace('\n', '')
                der = base64.b64decode(compact, validate=True)
                if base64.b64encode(der).decode('ascii') != compact:
                    raise ValueError()
                blocks[label] = der
            key = serialization.load_der_private_key(blocks['PRIVATE KEY'], password=None)
            certificate = x509.load_der_x509_certificate(blocks['CERTIFICATE'])
            if (key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()) != blocks['PRIVATE KEY']
                    or certificate.public_bytes(serialization.Encoding.DER) != blocks['CERTIFICATE']):
                raise ValueError()
            public = certificate.public_key()
            if (not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048
                    or not isinstance(public, rsa.RSAPublicKey) or public.public_numbers() != key.public_key().public_numbers()):
                raise ValueError()
            try:
                if certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
                    raise ValueError()
            except x509.ExtensionNotFound:
                pass
            try:
                usage = certificate.extensions.get_extension_for_class(x509.KeyUsage).value
                if not usage.digital_signature or usage.key_cert_sign or usage.crl_sign:
                    raise ValueError()
            except x509.ExtensionNotFound:
                pass
            now = datetime.fromtimestamp(clock(), timezone.utc)
            if not certificate.not_valid_before_utc <= now < certificate.not_valid_after_utc:
                raise ValueError()
            self.tenant_id, self.client_id = tenant_id.lower(), client_id.lower()
            self.token_url = f'https://login.microsoftonline.com/{self.tenant_id}/oauth2/v2.0/token'
            self._key, self._certificate, self._clock = key, certificate, clock
            self._thumbprint = base64.urlsafe_b64encode(hashlib.sha256(certificate.public_bytes(serialization.Encoding.DER)).digest()).rstrip(b'=').decode('ascii')
        except Exception:
            raise SharePointAuthenticationError(CONFIG_ERROR) from None

    def __repr__(self):
        return '<SharePointCertificateAssertion>'

    def validate_current(self):
        try:
            timestamp = self._clock()
            current = datetime.fromtimestamp(timestamp, timezone.utc)
            if not self._certificate.not_valid_before_utc <= current < self._certificate.not_valid_after_utc:
                raise ValueError()
            return timestamp
        except Exception:
            raise SharePointAuthenticationError(TOKEN_ERROR) from None

    def uses_same_key(self, other):
        return self._key.public_key().public_numbers() == other._key.public_key().public_numbers()

    def client_assertion(self):
        """MSAL calls this for each exchange. Never cache a signed assertion."""
        try:
            timestamp = self.validate_current()
            now = int(timestamp)
            expires = min(now + 300, int(self._certificate.not_valid_after_utc.timestamp()))
            if expires <= now:
                raise ValueError()
            claims = dict(aud=self.token_url, iss=self.client_id, sub=self.client_id,
                          iat=now, nbf=now, exp=expires, jti=str(uuid.uuid4()))
            return jwt.encode(claims, self._key, algorithm='PS256',
                              headers={'typ': 'JWT', 'x5t#S256': self._thumbprint})
        except Exception:
            raise SharePointAuthenticationError(TOKEN_ERROR) from None

    def token_data(self):
        return dict(client_id=self.client_id, grant_type='client_credentials',
                    scope='https://graph.microsoft.com/.default',
                    client_assertion_type='urn:ietf:params:oauth:client-assertion-type:jwt-bearer',
                    client_assertion=self.client_assertion())


def certificate_credential(environment=None):
    environment = os.environ if environment is None else environment
    if authentication_mode(environment) == 'client_secret':
        return None
    return CertificateAssertion(environment.get('SHAREPOINT_TENANT_ID', ''), environment.get('SHAREPOINT_CLIENT_ID', ''),
                                environment.get('SHAREPOINT_CLIENT_CERTIFICATE_PEM', ''))
