"""Self-signed certificate so messenger traffic is encrypted on the WiFi.

No public authority can vouch for a private address, so browsers show a warning the first time.
Comparing the fingerprint shown on the host with the one in the browser rules out an impostor.
The certificate is kept between runs, so devices that accepted it are not asked again.
"""

from __future__ import annotations

import datetime
import ipaddress
import os
import ssl
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

_VALID_DAYS = 397  # browsers distrust certificates that live longer
_RENEW_DAYS = 14


@dataclass(frozen=True, slots=True)
class Identity:
    context: ssl.SSLContext
    fingerprint: str  # SHA-256, as browsers display it: "AB:CD:..."


def load_identity(directory: Path, ips: list[str]) -> Identity:
    """Load the host's certificate, creating or renewing it when needed. Raises OSError/ValueError."""
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o700)
    path = directory / "host.pem"  # private key and certificate together, so they always match
    certificate = _usable_certificate(path)
    if certificate is None:
        certificate = _create(path, ips)

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(path)
    return Identity(context, certificate.fingerprint(hashes.SHA256()).hex(":").upper())


def _usable_certificate(path: Path) -> x509.Certificate | None:
    try:
        certificate = x509.load_pem_x509_certificate(path.read_bytes())
    except (FileNotFoundError, ValueError):
        return None
    now = datetime.datetime.now(datetime.UTC)
    if certificate.not_valid_after_utc - now < datetime.timedelta(days=_RENEW_DAYS):
        return None
    return certificate


def _create(path: Path, ips: list[str]) -> x509.Certificate:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LAN Share host")])
    now = datetime.datetime.now(datetime.UTC)
    names: list[x509.GeneralName] = [x509.DNSName("localhost")]
    names += [x509.IPAddress(ipaddress.ip_address(ip)) for ip in dict.fromkeys(["127.0.0.1", *ips])]
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))  # tolerate clocks that run behind
        .not_valid_after(now + datetime.timedelta(days=_VALID_DAYS - 1))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ) + certificate.public_bytes(serialization.Encoding.PEM)

    temp = path.with_suffix(".tmp")
    temp.unlink(missing_ok=True)
    # Private from the first byte: whoever has this key can impersonate the host.
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(pem)
    os.replace(temp, path)
    return certificate
