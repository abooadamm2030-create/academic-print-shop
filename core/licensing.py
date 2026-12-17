# -*- coding: utf-8 -*-
"""Offline asymmetric ECDSA P-256 licensing engine for PrintFlow Pro.

Features:
- Public-key-only verification (ECDSA NIST P-256 + SHA-256, 64-byte IEEE P1363 signature).
  Uses pure-Python ``ecdsa`` (zero C/Rust/Win7 DLL dependencies) with wire-compatible
  automatic fallback to ``cryptography`` when present.
- Deterministic Hardware Machine ID (``PF-XXXX-XXXX-XXXX``) derived from Windows
  ``MachineGuid`` (64-bit registry view), ``C:\\`` volume serial, and BIOS/host fallback.
- Compact Base64url signed license keys (``PFP1-<payload>.<signature>``) safe for WhatsApp.
- Tamper-evident ``license.dat`` with HMAC-SHA256 integrity envelope + redundant hidden
  mirror (``%LOCALAPPDATA%\\PrintFlowPro\\.sysstate`` + Windows Registry ``HKCU``).
- Anti-clock-rollback protection (> 24 hours backward triggers ``clock_tampered``).
- One-time 7-day free trial bound to HWID and protected against deletion/reset.

Compatible with Python 3.8.10 on Windows 7 SP1, Windows 10, and Windows 11 (32/64-bit).
"""
from __future__ import annotations

import base64
import ctypes
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import platform
import re
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple
import uuid

from core.config import get_app_dir

try:
    import winreg  # type: ignore
except ImportError:
    winreg = None  # type: ignore

# Optional ECDSA backends (ecdsa is pure-Python & Win7-safe; cryptography is wire-compatible fallback)
try:
    import ecdsa as _ecdsa_lib  # type: ignore
except ImportError:
    _ecdsa_lib = None  # type: ignore

try:
    from cryptography.exceptions import InvalidSignature as _CryptoInvalidSig  # type: ignore
    from cryptography.hazmat.primitives import hashes as _crypto_hashes  # type: ignore
    from cryptography.hazmat.primitives import serialization as _crypto_ser  # type: ignore
    from cryptography.hazmat.primitives.asymmetric import ec as _crypto_ec  # type: ignore
    from cryptography.hazmat.primitives.asymmetric import utils as _crypto_utils  # type: ignore
except ImportError:
    _CryptoInvalidSig = None  # type: ignore
    _crypto_hashes = None  # type: ignore
    _crypto_ser = None  # type: ignore
    _crypto_ec = None  # type: ignore
    _crypto_utils = None  # type: ignore


# ---------------------------------------------------------------------------
# Product Branding & Support Constants
# ---------------------------------------------------------------------------
APP_PRODUCT_NAME = "PrintFlow Pro"
APP_VERSION = "1.0.0"
SUPPORT_WHATSAPP_NUMBER = "01000640799"
SUPPORT_WHATSAPP_BADGE = "للتجديد والدعم الفني (واتساب): 01000640799"

# License status constants
LICENSE_ACTIVE = "active"
LICENSE_TRIAL = "trial"
LICENSE_EXPIRED = "expired"
LICENSE_UNLICENSED = "unlicensed"
LICENSE_INVALID = "invalid"
LICENSE_CLOCK_TAMPERED = "clock_tampered"

LICENSE_STATUS_LABELS: Dict[str, str] = {
    LICENSE_ACTIVE: "مفعّل",
    LICENSE_TRIAL: "تجربة مجانية",
    LICENSE_EXPIRED: "منتهي",
    LICENSE_UNLICENSED: "غير مفعّل",
    LICENSE_INVALID: "غير صالح",
    LICENSE_CLOCK_TAMPERED: "تلاعب في تاريخ الجهاز",
}

PLAN_TRIAL = "7d"
PLAN_6M = "6m"
PLAN_12M = "12m"
PLAN_CUSTOM = "custom"

PLAN_LABELS: Dict[str, str] = {
    PLAN_TRIAL: "تجربة مجانية (7 أيام)",
    PLAN_6M: "اشتراك 6 شهور",
    PLAN_12M: "اشتراك سنوي (12 شهر)",
    PLAN_CUSTOM: "باقة مخصصة",
}

TRIAL_DURATION_DAYS = 7
EXPIRY_WARNING_DAYS = 7
CLOCK_ROLLBACK_TOLERANCE_SECONDS = 24 * 3600  # 24 hours

LICENSE_TOKEN_PREFIX = "PFP1-"
LICENSE_SIGN_DOMAIN = b"PFP1:"
LICENSE_DATA_FILENAME = "license.dat"

# Internal envelope HMAC domain key (binds local state file to HWID)
_STATE_HMAC_SALT = b"PrintFlowPro::OfflineStateEnvelope::v1::01000640799"
_HWID_SALT = "PrintFlowPro-HWID-v1:"
_REG_SUBKEY = r"Software\PrintFlowPro\Runtime"
_REG_VALUE_NAME = "StateBlob"
_CREATE_NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0

# ---------------------------------------------------------------------------
# EMBEDDED PUBLIC KEY ONLY (ECDSA NIST P-256)
# IMPORTANT FOR OWNER:
#   Run `python admin_keygen/generate_keys.py --write-public` ONCE on your
#   private machine before building the commercial release so only YOU hold
#   `admin_keygen/private_key.pem`. NEVER include private_key.pem in client builds.
# ---------------------------------------------------------------------------
EMBEDDED_PUBLIC_KEY_PEM = """-----BEGIN PUBLIC KEY-----
MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEBlrfUsGBTUdncp5TCc8j1KV7lTvW
kgdzi0LnljQPLO1QhXNQsM1IsGKQ8xDLC2QIx+CkaMrRcu9iJKx6ylOkvQ==
-----END PUBLIC KEY-----
"""


@dataclass
class LicensePayload:
    """Decoded payload extracted from a verified signed license key."""

    hwid: str
    exp: str  # YYYY-MM-DD
    plan: str
    customer: str

    @property
    def expiry_date_obj(self) -> date:
        return datetime.strptime(self.exp, "%Y-%m-%d").date()

    @property
    def plan_label_ar(self) -> str:
        return PLAN_LABELS.get(self.plan, self.plan or "مخصصة")


@dataclass
class LicenseStatus:
    """Evaluated license state used by the UI and printing guard."""

    status: str
    is_valid: bool
    can_start_trial: bool
    is_warning: bool
    days_remaining: int
    expiry_date: str
    customer_name: str
    plan: str
    hwid: str
    message: str

    @property
    def status_label_ar(self) -> str:
        return LICENSE_STATUS_LABELS.get(self.status, self.status)

    @property
    def plan_label_ar(self) -> str:
        if self.status == LICENSE_TRIAL:
            return PLAN_LABELS[PLAN_TRIAL]
        return PLAN_LABELS.get(self.plan, self.plan or "-")

    @property
    def header_badge_text(self) -> str:
        if self.status == LICENSE_ACTIVE:
            return "الترخيص ساري — متبقي {0} يوم".format(self.days_remaining)
        if self.status == LICENSE_TRIAL:
            return "تجربة مجانية — متبقي {0} يوم".format(self.days_remaining)
        if self.status == LICENSE_CLOCK_TAMPERED:
            return "خطأ: تلاعب في تاريخ الجهاز"
        if self.status == LICENSE_EXPIRED:
            return "الترخيص منتهي — يرجى التجديد"
        if self.status == LICENSE_INVALID:
            return "ترخيص غير صالح"
        return "البرنامج غير مفعّل"


# ---------------------------------------------------------------------------
# Base64url helpers (Python 3.8 compatible)
# ---------------------------------------------------------------------------
def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    raw = text.strip().encode("ascii")
    padding = b"=" * ((4 - (len(raw) % 4)) % 4)
    return base64.urlsafe_b64decode(raw + padding)


# ---------------------------------------------------------------------------
# Hardware Machine ID (HWID)
# ---------------------------------------------------------------------------
def normalize_hwid(hwid: str) -> str:
    """Normalize a PrintFlow Pro Machine ID (e.g. 'pf-abcd-1234-ef56' -> 'PF-ABCD-1234-EF56')."""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", str(hwid or "").strip().upper())
    if cleaned.startswith("PF"):
        cleaned = cleaned[2:]
    if len(cleaned) == 12:
        return "PF-{0}-{1}-{2}".format(cleaned[0:4], cleaned[4:8], cleaned[8:12])
    return str(hwid or "").strip().upper()


def is_valid_hwid_format(hwid: str) -> bool:
    """Return True if hwid matches ``PF-XXXX-XXXX-XXXX`` (12 hex/alnum chars)."""
    return bool(re.match(r"^PF-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}$", normalize_hwid(hwid)))


def _read_windows_machine_guid() -> str:
    if winreg is None or not sys.platform.startswith("win"):
        return ""
    # Always inspect the 64-bit registry view when available so 32-bit and 64-bit
    # Python builds on 64-bit Windows return the exact same MachineGuid.
    wow64_64 = getattr(winreg, "KEY_WOW64_64KEY", 0)
    for access in (winreg.KEY_READ | wow64_64, winreg.KEY_READ):
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
                0,
                access,
            ) as key:
                val, _rtype = winreg.QueryValueEx(key, "MachineGuid")
                text = str(val or "").strip()
                if text:
                    return text
        except OSError:
            continue
    return ""


def _read_windows_c_volume_serial() -> str:
    if not sys.platform.startswith("win"):
        return ""
    try:
        vol_serial = ctypes.c_uint32(0)
        max_comp = ctypes.c_uint32(0)
        fs_flags = ctypes.c_uint32(0)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(  # type: ignore[attr-defined]
            ctypes.c_wchar_p("C:\\"),
            None,
            0,
            ctypes.byref(vol_serial),
            ctypes.byref(max_comp),
            ctypes.byref(fs_flags),
            None,
            0,
        )
        if ok and vol_serial.value:
            return "{0:08X}".format(int(vol_serial.value))
    except Exception:
        pass
    return ""


def _read_windows_bios_uuid() -> str:
    if not sys.platform.startswith("win"):
        return ""
    try:
        proc = subprocess.run(
            ["wmic", "csproduct", "get", "uuid"],
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=5,
            creationflags=_CREATE_NO_WINDOW,
        )
        if proc.returncode == 0 and proc.stdout:
            lines = [
                ln.strip()
                for ln in proc.stdout.decode("utf-8", errors="replace").splitlines()
                if ln.strip() and ln.strip().upper() != "UUID"
            ]
            if lines:
                candidate = lines[0]
                if candidate and candidate != "FFFFFFFF-FFFF-FFFF-FFFF-FFFFFFFFFFFF":
                    return candidate
    except Exception:
        pass
    return ""


def get_machine_id() -> str:
    """Compute deterministic short Machine ID formatted as ``PF-XXXX-XXXX-XXXX``."""
    parts: List[str] = []

    if sys.platform.startswith("win"):
        mguid = _read_windows_machine_guid()
        if mguid:
            parts.append("MG:" + mguid.upper())
        vol = _read_windows_c_volume_serial()
        if vol:
            parts.append("VOL:" + vol.upper())
        if not parts:
            bios_uuid = _read_windows_bios_uuid()
            if bios_uuid:
                parts.append("BIOS:" + bios_uuid.upper())
    else:
        # Non-Windows deterministic fallback (Linux / macOS / unit tests)
        for mid_path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            if os.path.isfile(mid_path):
                try:
                    with open(mid_path, "r", encoding="utf-8") as fh:
                        content = fh.read().strip()
                    if content:
                        parts.append("MID:" + content.upper())
                        break
                except OSError:
                    pass

    if not parts:
        parts.append("HOST:" + platform.node().strip().upper())
        parts.append("NODE:{0:012X}".format(uuid.getnode()))

    fingerprint = _HWID_SALT + "|".join(parts)
    digest = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest().upper()[:12]
    return "PF-{0}-{1}-{2}".format(digest[0:4], digest[4:8], digest[8:12])


# ---------------------------------------------------------------------------
# ECDSA P-256 Verification (Public Key Only)
# ---------------------------------------------------------------------------
def _verify_ecdsa_p256_signature(
    message: bytes,
    signature_raw_64: bytes,
    public_key_pem: str,
) -> bool:
    """Verify a 64-byte IEEE P1363 (r || s) ECDSA NIST P-256 SHA-256 signature."""
    if not isinstance(signature_raw_64, bytes) or len(signature_raw_64) != 64:
        return False

    pem_text = str(public_key_pem or "").strip()
    if not pem_text:
        return False

    # Backend 1 (primary on Windows 7/10/11): pure-Python `ecdsa`
    if _ecdsa_lib is not None:
        try:
            vk = _ecdsa_lib.VerifyingKey.from_pem(pem_text)
            return bool(
                vk.verify(
                    signature_raw_64,
                    message,
                    hashfunc=hashlib.sha256,
                    sigdecode=_ecdsa_lib.util.sigdecode_string,
                )
            )
        except Exception:
            return False

    # Backend 2 (wire-compatible fallback): `cryptography`
    if _crypto_ser is not None and _crypto_ec is not None and _crypto_utils is not None:
        try:
            pub_key = _crypto_ser.load_pem_public_key(pem_text.encode("ascii"))
            r = int.from_bytes(signature_raw_64[:32], "big")
            s = int.from_bytes(signature_raw_64[32:], "big")
            der_sig = _crypto_utils.encode_dss_signature(r, s)
            pub_key.verify(der_sig, message, _crypto_ec.ECDSA(_crypto_hashes.SHA256()))
            return True
        except Exception:
            return False

    raise RuntimeError(
        "مكتبة التحقق الرقمي (ecdsa) غير مثبتة. يرجى تشغيل: pip install -r requirements.txt"
    )


def verify_license_key(
    license_key: str,
    expected_hwid: str,
    public_key_pem: str = EMBEDDED_PUBLIC_KEY_PEM,
) -> Tuple[bool, Optional[LicensePayload], str]:
    """Parse and cryptographically verify a signed PrintFlow Pro license key.

    Does NOT check calendar expiry here (that is done in ``LicenseManager`` so
    expired keys can be clearly distinguished from invalid/forged keys).

    Returns:
        Tuple of ``(is_authentic_and_matches_hwid, payload_or_none, arabic_error)``.
    """
    cleaned = re.sub(r"\s+", "", str(license_key or ""))
    if not cleaned:
        return False, None, "يرجى إدخال كود التفعيل."

    if not cleaned.startswith(LICENSE_TOKEN_PREFIX):
        return False, None, "صيغة كود التفعيل غير صحيحة (يجب أن يبدأ بـ PFP1-)."

    body = cleaned[len(LICENSE_TOKEN_PREFIX):]
    if "." not in body:
        return False, None, "كود التفعيل ناقص أو تالف."

    parts = body.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return False, None, "صيغة كود التفعيل غير صالحة."

    payload_b64, sig_b64 = parts
    try:
        payload_bytes = _b64url_decode(payload_b64)
        sig_bytes = _b64url_decode(sig_b64)
    except Exception:
        return False, None, "تعذر فك ترميز كود التفعيل. تأكد من نسخه كاملاً بدون تعديل."

    try:
        sig_ok = _verify_ecdsa_p256_signature(
            message=LICENSE_SIGN_DOMAIN + payload_bytes,
            signature_raw_64=sig_bytes,
            public_key_pem=public_key_pem,
        )
    except RuntimeError as exc:
        return False, None, str(exc)

    if not sig_ok:
        return (
            False,
            None,
            "التوقيع الرقمي لكود التفعيل غير صحيح أو تم التلاعب بالكود.",
        )

    try:
        data = json.loads(payload_bytes.decode("utf-8"))
        if not isinstance(data, dict):
            return False, None, "محتوى الترخيص غير صالح."
        key_hwid = normalize_hwid(str(data.get("hwid", "")))
        exp_str = str(data.get("exp", "")).strip()
        plan = str(data.get("plan", PLAN_CUSTOM)).strip() or PLAN_CUSTOM
        customer = str(data.get("customer", "")).strip()
        # Validate YYYY-MM-DD date format
        datetime.strptime(exp_str, "%Y-%m-%d")
    except Exception:
        return False, None, "بيانات الترخيص داخل الكود غير صالحة."

    payload = LicensePayload(
        hwid=key_hwid,
        exp=exp_str,
        plan=plan,
        customer=customer,
    )

    if normalize_hwid(expected_hwid) != key_hwid:
        return (
            False,
            payload,
            "كود التفعيل مخصص لجهاز آخر ({0}) ولا يعمل على هذا الجهاز ({1}).".format(
                key_hwid, normalize_hwid(expected_hwid)
            ),
        )

    return True, payload, ""


# ---------------------------------------------------------------------------
# Authenticated Local State Envelope (license.dat + hidden mirror + Registry)
# ---------------------------------------------------------------------------
def _derive_envelope_key(hwid: str) -> bytes:
    return hashlib.sha256(_STATE_HMAC_SALT + normalize_hwid(hwid).encode("utf-8")).digest()


def _xor_obfuscate(data: bytes, key: bytes) -> bytes:
    """Lightweight deterministic stream obfuscation (integrity enforced by HMAC-SHA256)."""
    out = bytearray(len(data))
    key_len = len(key)
    counter = 0
    pos = 0
    while pos < len(data):
        block = hashlib.sha256(key + counter.to_bytes(4, "big")).digest()
        chunk = min(len(block), len(data) - pos)
        for i in range(chunk):
            out[pos + i] = data[pos + i] ^ block[i]
        pos += chunk
        counter += 1
    return bytes(out)


def _pack_state_blob(state_dict: Dict[str, Any], hwid: str) -> str:
    raw_json = json.dumps(state_dict, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    key = _derive_envelope_key(hwid)
    obf = _xor_obfuscate(raw_json, key)
    mac = hmac.new(key, b"STATE_V1:" + obf, hashlib.sha256).digest()
    return "PFS1." + _b64url_encode(obf) + "." + _b64url_encode(mac)


def _unpack_state_blob(blob: str, hwid: str) -> Optional[Dict[str, Any]]:
    text = str(blob or "").strip()
    if not text.startswith("PFS1."):
        return None
    parts = text.split(".")
    if len(parts) != 3:
        return None
    try:
        obf = _b64url_decode(parts[1])
        mac = _b64url_decode(parts[2])
    except Exception:
        return None

    key = _derive_envelope_key(hwid)
    expected_mac = hmac.new(key, b"STATE_V1:" + obf, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, expected_mac):
        return None

    try:
        raw_json = _xor_obfuscate(obf, key)
        parsed = json.loads(raw_json.decode("utf-8"))
        if isinstance(parsed, dict) and normalize_hwid(str(parsed.get("hwid", ""))) == normalize_hwid(hwid):
            return parsed
    except Exception:
        return None
    return None


def _default_mirror_path() -> str:
    local_app = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or ""
    if local_app:
        return os.path.join(local_app, "PrintFlowPro", ".sysstate")
    return os.path.join(os.path.expanduser("~"), ".printflow_pro_state")


def _write_text_atomic(path: str, content: str, hide_on_windows: bool = False) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        fh.write(content)
    os.replace(tmp_path, path)
    if hide_on_windows and sys.platform.startswith("win"):
        try:
            FILE_ATTRIBUTE_HIDDEN = 0x02
            ctypes.windll.kernel32.SetFileAttributesW(  # type: ignore[attr-defined]
                ctypes.c_wchar_p(path),
                FILE_ATTRIBUTE_HIDDEN,
            )
        except Exception:
            pass


def _read_registry_blob() -> Optional[str]:
    if winreg is None or not sys.platform.startswith("win"):
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_SUBKEY, 0, winreg.KEY_READ) as key:
            val, _rtype = winreg.QueryValueEx(key, _REG_VALUE_NAME)
            return str(val or "").strip() or None
    except OSError:
        return None


def _write_registry_blob(blob: str) -> None:
    if winreg is None or not sys.platform.startswith("win"):
        return
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _REG_SUBKEY) as key:
            winreg.SetValueEx(key, _REG_VALUE_NAME, 0, winreg.REG_SZ, blob)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# License Manager
# ---------------------------------------------------------------------------
class LicenseManager:
    """Manages offline license verification, 7-day trial, and anti-clock-rollback state."""

    def __init__(
        self,
        license_path: Optional[str] = None,
        mirror_path: Optional[str] = None,
        hwid: Optional[str] = None,
        public_key_pem: str = EMBEDDED_PUBLIC_KEY_PEM,
        use_registry: Optional[bool] = None,
    ) -> None:
        self.license_path = license_path or os.path.join(get_app_dir(), LICENSE_DATA_FILENAME)
        self.mirror_path = mirror_path if mirror_path is not None else _default_mirror_path()
        self.hwid = normalize_hwid(hwid) if hwid else get_machine_id()
        self.public_key_pem = public_key_pem
        self.use_registry = (
            bool(use_registry)
            if use_registry is not None
            else (sys.platform.startswith("win") and winreg is not None)
        )

    def _read_file_state(self, path: str) -> Tuple[Optional[Dict[str, Any]], bool]:
        """Read a state file and return (parsed_dict_or_none, existed_but_corrupted)."""
        if not path or not os.path.isfile(path):
            return None, False
        try:
            with open(path, "r", encoding="utf-8") as fh:
                raw = fh.read().strip()
        except OSError:
            return None, False
        if not raw:
            return None, False
        parsed = _unpack_state_blob(raw, self.hwid)
        if parsed is None:
            return None, True
        return parsed, False

    def _load_merged_state(self) -> Tuple[Dict[str, Any], bool]:
        """Load and merge primary license.dat + hidden mirror + Windows Registry.

        Takes the highest ``last_seen_utc`` and preserves any recorded trial start
        across all mirrors so deleting ``license.dat`` cannot reset the trial or
        erase anti-rollback history.
        """
        primary, primary_corrupt = self._read_file_state(self.license_path)
        mirror, _mirror_corrupt = self._read_file_state(self.mirror_path) if self.mirror_path else (None, False)

        reg_state: Optional[Dict[str, Any]] = None
        if self.use_registry:
            reg_blob = _read_registry_blob()
            if reg_blob:
                reg_state = _unpack_state_blob(reg_blob, self.hwid)

        sources = [s for s in (primary, mirror, reg_state) if isinstance(s, dict)]

        merged: Dict[str, Any] = {
            "hwid": self.hwid,
            "license_key": "",
            "trial_started_utc": 0,
            "trial_exp_date": "",
            "last_seen_utc": 0,
        }

        # Prefer license_key from primary, falling back to mirror/registry if deleted
        for src in (primary, mirror, reg_state):
            if isinstance(src, dict) and str(src.get("license_key") or "").strip():
                merged["license_key"] = str(src["license_key"]).strip()
                break

        # Merge anti-rollback high-water mark and trial record monotonically
        for src in sources:
            try:
                seen = int(src.get("last_seen_utc") or 0)
                if seen > merged["last_seen_utc"]:
                    merged["last_seen_utc"] = seen
            except (TypeError, ValueError):
                pass

            try:
                t_start = int(src.get("trial_started_utc") or 0)
                t_exp = str(src.get("trial_exp_date") or "").strip()
                if t_start > 0 and (
                    merged["trial_started_utc"] == 0 or t_start < merged["trial_started_utc"]
                ):
                    merged["trial_started_utc"] = t_start
                    if t_exp:
                        merged["trial_exp_date"] = t_exp
                elif t_exp and not merged["trial_exp_date"]:
                    merged["trial_exp_date"] = t_exp
            except (TypeError, ValueError):
                pass

        return merged, primary_corrupt

    def _save_state(self, state: Dict[str, Any]) -> None:
        blob = _pack_state_blob(state, self.hwid)
        try:
            _write_text_atomic(self.license_path, blob, hide_on_windows=False)
        except OSError:
            pass
        if self.mirror_path:
            try:
                _write_text_atomic(self.mirror_path, blob, hide_on_windows=True)
            except OSError:
                pass
        if self.use_registry:
            _write_registry_blob(blob)

    @staticmethod
    def _utc_now(now_utc: Optional[float] = None) -> int:
        return int(time.time() if now_utc is None else now_utc)

    @staticmethod
    def _utc_date_from_ts(ts: int) -> date:
        return datetime.fromtimestamp(ts, tz=timezone.utc).date()

    def check_license(self, now_utc: Optional[float] = None) -> LicenseStatus:
        """Evaluate current license status, updating ``last_seen_utc`` when safe."""
        now_ts = self._utc_now(now_utc)
        today = self._utc_date_from_ts(now_ts)
        state, primary_corrupt = self._load_merged_state()

        last_seen = int(state.get("last_seen_utc") or 0)
        trial_used = int(state.get("trial_started_utc") or 0) > 0 or bool(state.get("trial_exp_date"))

        # 1. Anti-Clock-Rollback Protection (> 24 hours backward)
        if last_seen > 0 and now_ts < (last_seen - CLOCK_ROLLBACK_TOLERANCE_SECONDS):
            last_dt = datetime.fromtimestamp(last_seen, tz=timezone.utc).strftime("%Y-%m-%d")
            return LicenseStatus(
                status=LICENSE_CLOCK_TAMPERED,
                is_valid=False,
                can_start_trial=False,
                is_warning=False,
                days_remaining=0,
                expiry_date="",
                customer_name="",
                plan="",
                hwid=self.hwid,
                message=(
                    "تم اكتشاف رجوع في تاريخ وساعة الجهاز (آخر تشغيل مسجّل: {0}). "
                    "يرجى ضبط تاريخ وساعة الويندوز بشكل صحيح أو التواصل على واتساب {1} لتجديد التفعيل."
                ).format(last_dt, SUPPORT_WHATSAPP_NUMBER),
            )

        # Advance high-water timestamp if clock moved forward (or first run with state)
        if now_ts > last_seen and (state.get("license_key") or trial_used or last_seen > 0):
            state["last_seen_utc"] = now_ts
            self._save_state(state)

        # 2. Signed License Key Evaluation (takes precedence over trial)
        key_text = str(state.get("license_key") or "").strip()
        if key_text:
            ok, payload, err = verify_license_key(
                license_key=key_text,
                expected_hwid=self.hwid,
                public_key_pem=self.public_key_pem,
            )
            if not ok or payload is None:
                return LicenseStatus(
                    status=LICENSE_INVALID,
                    is_valid=False,
                    can_start_trial=not trial_used,
                    is_warning=False,
                    days_remaining=0,
                    expiry_date=payload.exp if payload is not None else "",
                    customer_name=payload.customer if payload is not None else "",
                    plan=payload.plan if payload is not None else "",
                    hwid=self.hwid,
                    message=err or "ملف الترخيص غير صالح.",
                )

            exp_date = payload.expiry_date_obj
            days_left = (exp_date - today).days
            if days_left < 0:
                return LicenseStatus(
                    status=LICENSE_EXPIRED,
                    is_valid=False,
                    can_start_trial=False,
                    is_warning=False,
                    days_remaining=0,
                    expiry_date=payload.exp,
                    customer_name=payload.customer,
                    plan=payload.plan,
                    hwid=self.hwid,
                    message=(
                        "انتهى اشتراك البرنامج بتاريخ {0}. للتجديد السريع تواصل على واتساب: {1}"
                    ).format(payload.exp, SUPPORT_WHATSAPP_NUMBER),
                )

            # Ensure last_seen_utc is persisted
            if last_seen == 0:
                state["last_seen_utc"] = now_ts
                self._save_state(state)

            is_warn = days_left <= EXPIRY_WARNING_DAYS
            return LicenseStatus(
                status=LICENSE_ACTIVE,
                is_valid=True,
                can_start_trial=False,
                is_warning=is_warn,
                days_remaining=days_left,
                expiry_date=payload.exp,
                customer_name=payload.customer,
                plan=payload.plan,
                hwid=self.hwid,
                message=(
                    "الترخيص ساري باسم ({0}) حتى {1} — متبقي {2} يوم."
                ).format(payload.customer or "عميل PrintFlow Pro", payload.exp, days_left),
            )

        # 3. 7-Day Free Trial Evaluation
        if trial_used:
            trial_exp_str = str(state.get("trial_exp_date") or "").strip()
            try:
                trial_exp_date = datetime.strptime(trial_exp_str, "%Y-%m-%d").date()
            except Exception:
                t_start = int(state.get("trial_started_utc") or now_ts)
                trial_exp_date = self._utc_date_from_ts(t_start) + timedelta(days=TRIAL_DURATION_DAYS)
                trial_exp_str = trial_exp_date.isoformat()

            days_left = (trial_exp_date - today).days
            if days_left < 0:
                return LicenseStatus(
                    status=LICENSE_EXPIRED,
                    is_valid=False,
                    can_start_trial=False,
                    is_warning=False,
                    days_remaining=0,
                    expiry_date=trial_exp_str,
                    customer_name="نسخة تجريبية",
                    plan=PLAN_TRIAL,
                    hwid=self.hwid,
                    message=(
                        "انتهت فترة التجربة المجانية (7 أيام) بتاريخ {0}. "
                        "لتفعيل النسخة الكاملة أرسل كود الجهاز على واتساب: {1}"
                    ).format(trial_exp_str, SUPPORT_WHATSAPP_NUMBER),
                )

            return LicenseStatus(
                status=LICENSE_TRIAL,
                is_valid=True,
                can_start_trial=False,
                is_warning=(days_left <= EXPIRY_WARNING_DAYS),
                days_remaining=days_left,
                expiry_date=trial_exp_str,
                customer_name="نسخة تجريبية (7 أيام)",
                plan=PLAN_TRIAL,
                hwid=self.hwid,
                message=(
                    "أنت تستخدم التجربة المجانية حتى {0} — متبقي {1} يوم."
                ).format(trial_exp_str, days_left),
            )

        # 4. Unlicensed (or corrupted license.dat with no mirror)
        if primary_corrupt:
            return LicenseStatus(
                status=LICENSE_INVALID,
                is_valid=False,
                can_start_trial=True,
                is_warning=False,
                days_remaining=0,
                expiry_date="",
                customer_name="",
                plan="",
                hwid=self.hwid,
                message="ملف الترخيص (license.dat) تالف أو تم تعديله يدوياً. يرجى إدخال كود التفعيل مجدداً.",
            )

        return LicenseStatus(
            status=LICENSE_UNLICENSED,
            is_valid=False,
            can_start_trial=True,
            is_warning=False,
            days_remaining=0,
            expiry_date="",
            customer_name="",
            plan="",
            hwid=self.hwid,
            message=(
                "البرنامج غير مفعّل بعد. يمكنك بدء التجربة المجانية لمدة 7 أيام أو إدخال كود التفعيل."
            ),
        )

    def start_free_trial(self, now_utc: Optional[float] = None) -> Tuple[bool, LicenseStatus, str]:
        """Activate the one-time 7-day free trial bound to this Machine ID."""
        now_ts = self._utc_now(now_utc)
        today = self._utc_date_from_ts(now_ts)
        state, _corrupt = self._load_merged_state()

        last_seen = int(state.get("last_seen_utc") or 0)
        if last_seen > 0 and now_ts < (last_seen - CLOCK_ROLLBACK_TOLERANCE_SECONDS):
            status = self.check_license(now_utc=now_ts)
            return False, status, status.message

        trial_used = int(state.get("trial_started_utc") or 0) > 0 or bool(state.get("trial_exp_date"))
        if trial_used:
            status = self.check_license(now_utc=now_ts)
            return (
                False,
                status,
                "تم استخدام التجربة المجانية (7 أيام) مسبقاً على هذا الجهاز ولا يمكن تكرارها.",
            )

        exp_date = today + timedelta(days=TRIAL_DURATION_DAYS)
        state["hwid"] = self.hwid
        state["trial_started_utc"] = now_ts
        state["trial_exp_date"] = exp_date.isoformat()
        state["last_seen_utc"] = max(now_ts, last_seen)
        self._save_state(state)

        status = self.check_license(now_utc=now_ts)
        return (
            True,
            status,
            "تم تفعيل التجربة المجانية بنجاح لمدة {0} أيام حتى {1}.".format(
                TRIAL_DURATION_DAYS, exp_date.isoformat()
            ),
        )

    def activate_license(
        self,
        license_key: str,
        now_utc: Optional[float] = None,
    ) -> Tuple[bool, LicenseStatus, str]:
        """Verify and persist a signed license key in license.dat and redundant mirrors."""
        now_ts = self._utc_now(now_utc)
        today = self._utc_date_from_ts(now_ts)
        cleaned_key = re.sub(r"\s+", "", str(license_key or ""))

        ok, payload, err = verify_license_key(
            license_key=cleaned_key,
            expected_hwid=self.hwid,
            public_key_pem=self.public_key_pem,
        )
        if not ok or payload is None:
            return False, self.check_license(now_utc=now_ts), err

        # Check calendar expiry before accepting
        exp_date = payload.expiry_date_obj
        days_left = (exp_date - today).days
        if days_left < 0:
            return (
                False,
                self.check_license(now_utc=now_ts),
                "كود التفعيل منتهي الصلاحية بتاريخ {0}. يرجى طلب كود تجديد جديد عبر واتساب: {1}".format(
                    payload.exp, SUPPORT_WHATSAPP_NUMBER
                ),
            )

        state, _corrupt = self._load_merged_state()
        last_seen = int(state.get("last_seen_utc") or 0)
        if last_seen > 0 and now_ts < (last_seen - CLOCK_ROLLBACK_TOLERANCE_SECONDS):
            # Refuse activation while clock is rolled back > 24h unless the user fixes clock
            status = self.check_license(now_utc=now_ts)
            return False, status, status.message

        state["hwid"] = self.hwid
        state["license_key"] = cleaned_key
        state["last_seen_utc"] = max(now_ts, last_seen)
        self._save_state(state)

        status = self.check_license(now_utc=now_ts)
        return (
            True,
            status,
            "تم تفعيل PrintFlow Pro بنجاح باسم ({0}) حتى {1} (متبقي {2} يوم).".format(
                payload.customer or "عميل PrintFlow Pro",
                payload.exp,
                status.days_remaining,
            ),
        )
