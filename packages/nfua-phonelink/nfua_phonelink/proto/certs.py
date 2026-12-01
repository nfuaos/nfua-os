"""Our own key + self-signed certificate, and what the protocol needs from certificates.

The certificate's common name is the device id (both phone and desktop check it). The other name
parts are ours. EC P-256 key, valid from a year ago (clock skew) for ten years, as the phone app
makes its own.
"""
import datetime
import hashlib

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from .. import DISPLAY_NAME

ORG = "NFUA OS"


def make(device_id, now=None):
    """(cert_pem, key_pem) as bytes."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, device_id),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, ORG),
                      x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, DISPLAY_NAME)])
    now = now or datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=365))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .sign(key, hashes.SHA512()))
    return (cert.public_bytes(serialization.Encoding.PEM),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()))


def load(data):
    """A certificate from PEM or DER bytes."""
    if isinstance(data, str):
        data = data.encode()
    if data.lstrip().startswith(b"-----BEGIN"):
        return x509.load_pem_x509_certificate(data)
    return x509.load_der_x509_certificate(data)


def der(cert):
    return cert.public_bytes(serialization.Encoding.DER)


def pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def fingerprint(cert):
    """SHA-256 of the whole certificate, as hex pairs (what the window shows)."""
    h = hashlib.sha256(der(cert)).hexdigest()
    return ":".join(h[i:i + 2] for i in range(0, len(h), 2))


def common_name(cert):
    try:
        attrs = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    except ValueError:
        return None
    return attrs[0].value if len(attrs) == 1 and isinstance(attrs[0].value, str) else None


def spki(cert):
    """The public key as X.509 SubjectPublicKeyInfo DER (what both phone and desktop hash)."""
    return cert.public_key().public_bytes(serialization.Encoding.DER,
                                          serialization.PublicFormat.SubjectPublicKeyInfo)


def verification_key(mine, theirs, timestamp):
    """The 8-character key both screens show while pairing: SHA-256 of the two public keys (the
    larger first, compared as unsigned bytes) followed by the request's timestamp in decimal."""
    a, b = spki(mine), spki(theirs)
    if a < b:
        a, b = b, a
    return hashlib.sha256(a + b + str(int(timestamp)).encode()).hexdigest()[:8].upper()


def valid_now(cert, now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return cert.not_valid_before_utc <= now <= cert.not_valid_after_utc


def key_matches(cert, key_pem):
    key = serialization.load_pem_private_key(key_pem, None)
    return key.public_key().public_bytes(serialization.Encoding.DER,
                                         serialization.PublicFormat.SubjectPublicKeyInfo) == spki(cert)
