# -*- coding: utf-8 -*-
"""Private Admin Keypair Generator & ECDSA P-256 License Signer for PrintFlow Pro.

WARNING — OWNER ONLY:
- NEVER distribute this folder (`admin_keygen/`) or `private_key.pem` to customers.
- NEVER commit `admin_keygen/private_key.pem` to GitHub (already excluded in `.gitignore`).

Usage:
    python admin_keygen/generate_keys.py
    python admin_keygen/generate_keys.py --write-public
    python admin_keygen/generate_keys.py --force --write-public

Compatible with Python 3.8.10 on Windows 7 SP1, Windows 10, and Windows 11.
"""
from __future__ import annotations

import argparse
import base64
from datetime import date, datetime, timedelta
import hashlib
import json
import os
import re
import sys
from typing import Tuple

_ADMIN_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.dirname(_ADMIN_DIR)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from core.licensing import (
    LICENSE_SIGN_DOMAIN,
    LICENSE_TOKEN_PREFIX,
    PLAN_12M,
    PLAN_6M,
    PLAN_CUSTOM,
    PLAN_TRIAL,
    is_valid_hwid_format,
    normalize_hwid,
)

try:
    import ecdsa as _ecdsa_lib  # type: ignore
except ImportError:
    _ecdsa_lib = None  # type: ignore

try:
    from cryptography.hazmat.primitives import hashes as _crypto_hashes  # type: ignore
    from cryptography.hazmat.primitives import serialization as _crypto_ser  # type: ignore
    from cryptography.hazmat.primitives.asymmetric import ec as _crypto_ec  # type: ignore
    from cryptography.hazmat.primitives.asymmetric import utils as _crypto_utils  # type: ignore
except ImportError:
    _crypto_hashes = None  # type: ignore
    _crypto_ser = None  # type: ignore
    _crypto_ec = None  # type: ignore
    _crypto_utils = None  # type: ignore


DEFAULT_PRIVATE_KEY_PATH = os.path.join(_ADMIN_DIR, "private_key.pem")
LICENSING_MODULE_PATH = os.path.join(_PROJECT_ROOT, "core", "licensing.py")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_ecdsa_p256_keypair() -> Tuple[str, str]:
    """Generate a new ECDSA NIST P-256 keypair as (private_key_pem, public_key_pem)."""
    if _ecdsa_lib is not None:
        sk = _ecdsa_lib.SigningKey.generate(curve=_ecdsa_lib.NIST256p)
        vk = sk.get_verifying_key()
        priv_pem = sk.to_pem().decode("ascii").strip() + "\n"
        pub_pem = vk.to_pem().decode("ascii").strip() + "\n"
        return priv_pem, pub_pem

    if _crypto_ec is not None and _crypto_ser is not None:
        sk = _crypto_ec.generate_private_key(_crypto_ec.SECP256R1())
        priv_pem = (
            sk.private_bytes(
                encoding=_crypto_ser.Encoding.PEM,
                format=_crypto_ser.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=_crypto_ser.NoEncryption(),
            )
            .decode("ascii")
            .strip()
            + "\n"
        )
        pub_pem = (
            sk.public_key()
            .public_bytes(
                encoding=_crypto_ser.Encoding.PEM,
                format=_crypto_ser.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode("ascii")
            .strip()
            + "\n"
        )
        return priv_pem, pub_pem

    raise RuntimeError(
        "Neither `ecdsa` nor `cryptography` is installed. Run: pip install -r requirements.txt"
    )


def _sign_ecdsa_p256(message: bytes, private_key_pem: str) -> bytes:
    """Sign message with ECDSA NIST P-256 + SHA-256 returning 64-byte IEEE P1363 (r || s)."""
    pem_text = str(private_key_pem or "").strip()
    if not pem_text:
        raise ValueError("Private key PEM is empty.")

    if _ecdsa_lib is not None:
        sk = _ecdsa_lib.SigningKey.from_pem(pem_text)
        sig = sk.sign_deterministic(
            message,
            hashfunc=hashlib.sha256,
            sigencode=_ecdsa_lib.util.sigencode_string,
        )
        if len(sig) != 64:
            raise ValueError("Unexpected ECDSA P-256 signature length: {0}".format(len(sig)))
        return sig

    if _crypto_ser is not None and _crypto_ec is not None and _crypto_utils is not None:
        sk = _crypto_ser.load_pem_private_key(pem_text.encode("ascii"), password=None)
        der_sig = sk.sign(message, _crypto_ec.ECDSA(_crypto_hashes.SHA256()))
        r, s = _crypto_utils.decode_dss_signature(der_sig)
        return r.to_bytes(32, "big") + s.to_bytes(32, "big")

    raise RuntimeError(
        "Neither `ecdsa` nor `cryptography` is installed. Run: pip install -r requirements.txt"
    )


def compute_expiry_for_plan(
    plan: str,
    custom_expiry: str = "",
    from_date: date = None,  # type: ignore[assignment]
) -> str:
    """Calculate YYYY-MM-DD expiry string for a plan ('7d', '6m', '12m', or 'custom')."""
    base = from_date if from_date is not None else date.today()
    if plan == PLAN_TRIAL:
        return (base + timedelta(days=7)).isoformat()
    if plan == PLAN_6M:
        return (base + timedelta(days=180)).isoformat()
    if plan == PLAN_12M:
        return (base + timedelta(days=365)).isoformat()
    if plan == PLAN_CUSTOM:
        cleaned = str(custom_expiry or "").strip()
        datetime.strptime(cleaned, "%Y-%m-%d")
        return cleaned
    raise ValueError("Unsupported plan: {0}".format(plan))


def create_signed_license_key(
    hwid: str,
    expiry_date: str,
    plan: str,
    customer: str,
    private_key_pem: str,
) -> str:
    """Create an offline ECDSA P-256 signed PrintFlow Pro license key (`PFP1-...`)."""
    norm_hwid = normalize_hwid(hwid)
    if not is_valid_hwid_format(norm_hwid):
        raise ValueError(
            "صيغة كود الجهاز غير صحيحة. يجب أن تكون مثل: PF-XXXX-XXXX-XXXX"
        )
    exp_str = str(expiry_date or "").strip()
    datetime.strptime(exp_str, "%Y-%m-%d")

    payload = {
        "customer": str(customer or "").strip(),
        "exp": exp_str,
        "hwid": norm_hwid,
        "plan": str(plan or PLAN_CUSTOM).strip() or PLAN_CUSTOM,
    }
    payload_bytes = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    sig_bytes = _sign_ecdsa_p256(LICENSE_SIGN_DOMAIN + payload_bytes, private_key_pem)
    return "{0}{1}.{2}".format(
        LICENSE_TOKEN_PREFIX,
        _b64url_encode(payload_bytes),
        _b64url_encode(sig_bytes),
    )


def update_embedded_public_key(public_key_pem: str, licensing_file: str = LICENSING_MODULE_PATH) -> None:
    """Replace EMBEDDED_PUBLIC_KEY_PEM inside core/licensing.py with the newly generated public key."""
    with open(licensing_file, "r", encoding="utf-8") as fh:
        content = fh.read()

    pattern = re.compile(
        r'EMBEDDED_PUBLIC_KEY_PEM\s*=\s*"""-----BEGIN PUBLIC KEY-----.*?-----END PUBLIC KEY-----\s*"""',
        re.DOTALL,
    )
    replacement = 'EMBEDDED_PUBLIC_KEY_PEM = """{0}"""'.format(public_key_pem.strip() + "\n")
    new_content, count = pattern.subn(replacement, content, count=1)
    if count != 1:
        raise RuntimeError("Could not locate EMBEDDED_PUBLIC_KEY_PEM block in core/licensing.py")

    with open(licensing_file, "w", encoding="utf-8") as fh:
        fh.write(new_content)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate ECDSA P-256 private/public keypair for PrintFlow Pro licensing."
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_PRIVATE_KEY_PATH,
        help="Output path for private_key.pem (default: admin_keygen/private_key.pem)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing private_key.pem (WARNING: invalidates previously issued keys if public key changes)",
    )
    parser.add_argument(
        "--write-public",
        action="store_true",
        help="Automatically update EMBEDDED_PUBLIC_KEY_PEM inside core/licensing.py",
    )
    args = parser.parse_args()

    out_path = os.path.abspath(args.output)
    if os.path.isfile(out_path) and not args.force:
        print("[ABORT] Private key already exists at: {0}".format(out_path))
        print("        Pass --force ONLY if you intentionally want to rotate keys.")
        return 1

    priv_pem, pub_pem = generate_ecdsa_p256_keypair()

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="ascii") as fh:
        fh.write(priv_pem)
    try:
        os.chmod(out_path, 0o600)
    except OSError:
        pass

    print("=" * 72)
    print("PrintFlow Pro — ECDSA NIST P-256 Keypair Generated Successfully")
    print("=" * 72)
    print("[PRIVATE KEY SAVED]  {0}".format(out_path))
    print("Keep this file STRICTLY PRIVATE and backed up safely (never share or push!).")
    print()
    print("Embed the following PUBLIC KEY constant in core/licensing.py:")
    print()
    print('EMBEDDED_PUBLIC_KEY_PEM = """{0}"""'.format(pub_pem.strip() + "\n"))

    if args.write_public:
        update_embedded_public_key(pub_pem)
        print("[UPDATED] EMBEDDED_PUBLIC_KEY_PEM in {0}".format(LICENSING_MODULE_PATH))

    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
