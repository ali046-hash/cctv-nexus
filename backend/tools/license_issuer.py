"""Issues CCTV Nexus licenses. Runs on the vendor's machine only.

    python tools/license_issuer.py keygen --out keys/
    python tools/license_issuer.py issue --key keys/license_private.pem --customer "Casino A" \
        --days 365 --max-users 25 --features "*"

keygen writes license_private.pem (keep it secret, never commit or ship it) and
license_public.pem (configure it on servers via LICENSE_PUBLIC_KEY).
"""
import argparse
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

PRODUCT = "cctv-nexus"


def keygen(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    priv_path, pub_path = out / "license_private.pem", out / "license_public.pem"
    if priv_path.exists():
        sys.exit(f"{priv_path} already exists; refusing to overwrite a signing key")
    key = Ed25519PrivateKey.generate()
    priv_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    pub_path.write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    print(f"private key: {priv_path}\npublic key:  {pub_path}")


def issue(key_path: Path, customer: str, days: int, features: str, max_users: int) -> str:
    key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    now = datetime.now(timezone.utc)
    claims = {
        "iss": PRODUCT, "sub": customer, "lid": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "features": [f.strip() for f in features.split(",") if f.strip()] or ["*"],
    }
    if days > 0:
        claims["exp"] = int((now + timedelta(days=days)).timestamp())
    if max_users > 0:
        claims["max_users"] = max_users
    return jwt.encode(claims, key, algorithm="EdDSA")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--out", type=Path, default=Path("keys"))
    i = sub.add_parser("issue")
    i.add_argument("--key", type=Path, required=True)
    i.add_argument("--customer", required=True)
    i.add_argument("--days", type=int, default=365, help="0 = no expiry")
    i.add_argument("--features", default="*", help='comma separated modules or "*"')
    i.add_argument("--max-users", type=int, default=0, help="0 = unlimited")
    a = ap.parse_args()
    if a.cmd == "keygen":
        keygen(a.out)
    else:
        print(issue(a.key, a.customer, a.days, a.features, a.max_users))


if __name__ == "__main__":
    main()
