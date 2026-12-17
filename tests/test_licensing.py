# -*- coding: utf-8 -*-
"""Comprehensive unit tests for PrintFlow Pro offline ECDSA P-256 licensing & anti-tamper."""
from __future__ import annotations

import base64
from datetime import date, datetime, timezone
import json
import os
import sys

import pytest

# Allow importing private admin signing helpers in tests without coupling client code to them
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ADMIN_DIR = os.path.join(_PROJECT_ROOT, "admin_keygen")
if _ADMIN_DIR not in sys.path:
    sys.path.insert(0, _ADMIN_DIR)

from core.licensing import (
    APP_PRODUCT_NAME,
    LICENSE_ACTIVE,
    LICENSE_CLOCK_TAMPERED,
    LICENSE_EXPIRED,
    LICENSE_INVALID,
    LICENSE_TOKEN_PREFIX,
    LICENSE_TRIAL,
    LICENSE_UNLICENSED,
    LicenseManager,
    PLAN_12M,
    PLAN_6M,
    PLAN_CUSTOM,
    PLAN_TRIAL,
    SUPPORT_WHATSAPP_NUMBER,
    get_machine_id,
    is_valid_hwid_format,
    normalize_hwid,
    verify_license_key,
)
from generate_keys import (
    compute_expiry_for_plan,
    create_signed_license_key,
    generate_ecdsa_p256_keypair,
)


def _ts(year: int, month: int, day: int, hour: int = 12) -> float:
    return datetime(year, month, day, hour, 0, 0, tzinfo=timezone.utc).timestamp()


def _make_manager(tmp_path, pub_pem: str, hwid: str = "PF-1A2B-3C4D-5E6F") -> LicenseManager:
    return LicenseManager(
        license_path=os.path.join(str(tmp_path), "license.dat"),
        mirror_path=os.path.join(str(tmp_path), "hidden", ".sysstate"),
        hwid=hwid,
        public_key_pem=pub_pem,
        use_registry=False,
    )


def test_hwid_format_and_normalization() -> None:
    mid = get_machine_id()
    assert is_valid_hwid_format(mid)
    assert mid.startswith("PF-")
    assert len(mid) == 17  # PF-XXXX-XXXX-XXXX

    assert normalize_hwid("pf 1a2b 3c4d 5e6f") == "PF-1A2B-3C4D-5E6F"
    assert normalize_hwid("1a2b3c4d5e6f") == "PF-1A2B-3C4D-5E6F"
    assert is_valid_hwid_format("pf-a1b2-c3d4-e5f6") is True
    assert is_valid_hwid_format("INVALID-HWID") is False


def test_valid_license_key_acceptance_and_warning_threshold(tmp_path) -> None:
    priv_pem, pub_pem = generate_ecdsa_p256_keypair()
    hwid = "PF-1A2B-3C4D-5E6F"
    mgr = _make_manager(tmp_path, pub_pem, hwid=hwid)

    # Fresh install -> unlicensed, trial available
    st0 = mgr.check_license(now_utc=_ts(2026, 6, 1))
    assert st0.status == LICENSE_UNLICENSED
    assert st0.is_valid is False
    assert st0.can_start_trial is True

    # Issue a valid 1-year key expiring 2027-06-01
    key = create_signed_license_key(
        hwid=hwid,
        expiry_date="2027-06-01",
        plan=PLAN_12M,
        customer="مكتبة الأمل - فرع الجامعة",
        private_key_pem=priv_pem,
    )
    assert key.startswith(LICENSE_TOKEN_PREFIX)

    # Activate even with extra whitespace/newlines (WhatsApp copy-paste)
    ok, st1, msg = mgr.activate_license("  \n" + key[:40] + "\n" + key[40:] + "  ", now_utc=_ts(2026, 6, 1))
    assert ok is True
    assert st1.status == LICENSE_ACTIVE
    assert st1.is_valid is True
    assert st1.is_warning is False
    assert st1.days_remaining == 365
    assert st1.customer_name == "مكتبة الأمل - فرع الجامعة"
    assert "PrintFlow Pro" in msg

    # 5 days before expiry -> valid AND amber warning flag active (<= 7 days)
    st_warn = mgr.check_license(now_utc=_ts(2027, 5, 27))
    assert st_warn.status == LICENSE_ACTIVE
    assert st_warn.is_valid is True
    assert st_warn.is_warning is True
    assert st_warn.days_remaining == 5

    # After expiry -> expired & blocked
    st_exp = mgr.check_license(now_utc=_ts(2027, 6, 2))
    assert st_exp.status == LICENSE_EXPIRED
    assert st_exp.is_valid is False
    assert st_exp.days_remaining == 0


def test_wrong_hwid_rejection(tmp_path) -> None:
    priv_pem, pub_pem = generate_ecdsa_p256_keypair()
    mgr = _make_manager(tmp_path, pub_pem, hwid="PF-1111-2222-3333")

    other_pc_key = create_signed_license_key(
        hwid="PF-AAAA-BBBB-CCCC",
        expiry_date="2028-01-01",
        plan=PLAN_12M,
        customer="مكتبة أخرى",
        private_key_pem=priv_pem,
    )

    ok, status, err = mgr.activate_license(other_pc_key, now_utc=_ts(2026, 6, 1))
    assert ok is False
    assert status.is_valid is False
    assert "جهاز آخر" in err
    assert "PF-AAAA-BBBB-CCCC" in err


def test_expired_key_rejection_on_activation(tmp_path) -> None:
    priv_pem, pub_pem = generate_ecdsa_p256_keypair()
    hwid = "PF-1A2B-3C4D-5E6F"
    mgr = _make_manager(tmp_path, pub_pem, hwid=hwid)

    expired_key = create_signed_license_key(
        hwid=hwid,
        expiry_date="2026-05-01",
        plan=PLAN_6M,
        customer="مكتبة قديمة",
        private_key_pem=priv_pem,
    )

    ok, status, err = mgr.activate_license(expired_key, now_utc=_ts(2026, 6, 1))
    assert ok is False
    assert status.is_valid is False
    assert "منتهي" in err
    assert SUPPORT_WHATSAPP_NUMBER in err


def test_tampered_signature_and_tampered_payload_rejection(tmp_path) -> None:
    priv_pem, pub_pem = generate_ecdsa_p256_keypair()
    _other_priv, other_pub = generate_ecdsa_p256_keypair()
    hwid = "PF-1A2B-3C4D-5E6F"

    valid_key = create_signed_license_key(
        hwid=hwid,
        expiry_date="2027-01-01",
        plan=PLAN_6M,
        customer="مكتبة السلام",
        private_key_pem=priv_pem,
    )

    # 1. Tamper 1 character in the signature part
    payload_part, sig_part = valid_key[len(LICENSE_TOKEN_PREFIX):].split(".")
    flipped_char = "A" if sig_part[5] != "A" else "B"
    tampered_sig_key = LICENSE_TOKEN_PREFIX + payload_part + "." + sig_part[:5] + flipped_char + sig_part[6:]
    ok_sig, _p, err_sig = verify_license_key(tampered_sig_key, expected_hwid=hwid, public_key_pem=pub_pem)
    assert ok_sig is False
    assert "التوقيع الرقمي" in err_sig

    # 2. Tamper JSON payload (attacker tries extending exp to 2099-12-31 with original signature)
    forged_payload = json.dumps(
        {"customer": "مكتبة السلام", "exp": "2099-12-31", "hwid": hwid, "plan": "12m"},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    forged_b64 = base64.urlsafe_b64encode(forged_payload).rstrip(b"=").decode("ascii")
    forged_key = LICENSE_TOKEN_PREFIX + forged_b64 + "." + sig_part
    ok_payload, _p2, _err2 = verify_license_key(forged_key, expected_hwid=hwid, public_key_pem=pub_pem)
    assert ok_payload is False

    # 3. Wrong public key MUST fail verification
    ok_wrong_pub, _p3, _err3 = verify_license_key(valid_key, expected_hwid=hwid, public_key_pem=other_pub)
    assert ok_wrong_pub is False

    # 4. Corrupting license.dat manually (breaking HMAC envelope) is rejected
    mgr = _make_manager(tmp_path, pub_pem, hwid=hwid)
    with open(mgr.license_path, "w", encoding="utf-8") as fh:
        fh.write("PFS1.AAAA.BBBB")
    st_corrupt = mgr.check_license(now_utc=_ts(2026, 6, 1))
    assert st_corrupt.status == LICENSE_INVALID
    assert st_corrupt.is_valid is False


def test_clock_rollback_detection_and_mirror_resilience(tmp_path) -> None:
    priv_pem, pub_pem = generate_ecdsa_p256_keypair()
    hwid = "PF-9988-7766-5544"
    mgr = _make_manager(tmp_path, pub_pem, hwid=hwid)

    key = create_signed_license_key(
        hwid=hwid,
        expiry_date="2027-06-01",
        plan=PLAN_12M,
        customer="مكتبة النجاح",
        private_key_pem=priv_pem,
    )
    t_now = _ts(2026, 10, 15, hour=12)
    ok, st, _msg = mgr.activate_license(key, now_utc=t_now)
    assert ok is True and st.is_valid is True

    # Small backward drift (20 hours, within 24h tolerance) -> still allowed
    st_drift = mgr.check_license(now_utc=t_now - (20 * 3600))
    assert st_drift.status == LICENSE_ACTIVE
    assert st_drift.is_valid is True

    # Clock rolled back > 24 hours (26 hours) -> flagged as clock tampering & print blocked!
    st_rollback = mgr.check_license(now_utc=t_now - (26 * 3600))
    assert st_rollback.status == LICENSE_CLOCK_TAMPERED
    assert st_rollback.is_valid is False
    assert SUPPORT_WHATSAPP_NUMBER in st_rollback.message

    # Even if user deletes license.dat, redundant hidden mirror STILL detects clock rollback!
    os.remove(mgr.license_path)
    st_after_delete = mgr.check_license(now_utc=t_now - (48 * 3600))
    assert st_after_delete.status == LICENSE_CLOCK_TAMPERED
    assert st_after_delete.is_valid is False

    # Fixing the clock back to >= t_now restores normal valid operation
    st_fixed = mgr.check_license(now_utc=t_now + 3600)
    assert st_fixed.status == LICENSE_ACTIVE
    assert st_fixed.is_valid is True


def test_one_time_7_day_free_trial_and_anti_reset(tmp_path) -> None:
    _priv, pub_pem = generate_ecdsa_p256_keypair()
    mgr = _make_manager(tmp_path, pub_pem, hwid="PF-CAFE-BABE-1234")

    t_day0 = _ts(2026, 7, 1)
    ok, st_trial, _msg = mgr.start_free_trial(now_utc=t_day0)
    assert ok is True
    assert st_trial.status == LICENSE_TRIAL
    assert st_trial.is_valid is True
    assert st_trial.can_start_trial is False
    assert st_trial.days_remaining == 7
    assert st_trial.expiry_date == "2026-07-08"

    # Trying to start trial a second time fails
    ok2, _st2, err2 = mgr.start_free_trial(now_utc=_ts(2026, 7, 2))
    assert ok2 is False
    assert "مسبقاً" in err2

    # Deleting license.dat CANNOT reset the trial (hidden mirror remembers trial_started_utc)
    os.remove(mgr.license_path)
    ok3, st3, _err3 = mgr.start_free_trial(now_utc=_ts(2026, 7, 10))
    assert ok3 is False
    assert st3.status == LICENSE_EXPIRED
    assert st3.is_valid is False
    assert st3.can_start_trial is False


def test_admin_keygen_helpers_and_client_isolation(tmp_path) -> None:
    # Verify plan duration math
    base = date(2026, 1, 1)
    assert compute_expiry_for_plan(PLAN_TRIAL, from_date=base) == "2026-01-08"
    assert compute_expiry_for_plan(PLAN_6M, from_date=base) == "2026-06-30"
    assert compute_expiry_for_plan(PLAN_12M, from_date=base) == "2027-01-01"
    assert compute_expiry_for_plan(PLAN_CUSTOM, custom_expiry="2028-03-15", from_date=base) == "2028-03-15"

    # Verify client code NEVER contains a private key and NEVER imports admin_keygen
    import ast

    licensing_src = open(
        os.path.join(_PROJECT_ROOT, "core", "licensing.py"), "r", encoding="utf-8"
    ).read()
    assert "BEGIN PRIVATE KEY" not in licensing_src
    assert "BEGIN EC PRIVATE KEY" not in licensing_src

    client_files = [os.path.join(_PROJECT_ROOT, "main.py")]
    for sub in ("core", "ui"):
        sub_dir = os.path.join(_PROJECT_ROOT, sub)
        for fname in os.listdir(sub_dir):
            if fname.endswith(".py"):
                client_files.append(os.path.join(sub_dir, fname))

    for cpath in client_files:
        src = open(cpath, "r", encoding="utf-8").read()
        tree = ast.parse(src, filename=cpath, feature_version=(3, 8))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("admin_keygen"), cpath
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not mod.startswith("admin_keygen"), cpath

    assert APP_PRODUCT_NAME == "PrintFlow Pro"
    assert SUPPORT_WHATSAPP_NUMBER == "01000640799"

