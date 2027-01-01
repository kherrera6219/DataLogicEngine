import logging
import base64
import importlib.util
import os

logger = logging.getLogger("UKG-DPAPI")


class DPAPIError(RuntimeError):
    """Raised when Windows DPAPI encryption or decryption fails or is unavailable."""


# Optional secondary entropy to prevent other apps from decrypting this app's data easily
# In production, this can be set via UKG_DPAPI_ENTROPY env var
_DEFAULT_ENTROPY = "DataLogicEngine_Secret_V1_Pepper"
ENTROPY = os.environ.get("UKG_DPAPI_ENTROPY", _DEFAULT_ENTROPY).encode("utf-8")


def is_available() -> bool:
    """Returns True if DPAPI (win32crypt) is available."""
    return importlib.util.find_spec("win32crypt") is not None


def get_dpapi_status() -> dict[str, object]:
    """Return honest, secret-free DPAPI and Windows CNG FIPS mode status."""
    from dataclasses import asdict

    from backend.security.encryption_manager import check_windows_cng_fips_mode

    fips = check_windows_cng_fips_mode()
    return {
        "available": is_available(),
        "platform": os.name,
        "custom_entropy_configured": bool(os.environ.get("UKG_DPAPI_ENTROPY")),
        "fips_status": asdict(fips),
    }


def encrypt_data(data: str) -> str:
    """
    Encrypts data using Windows DPAPI (tied to current user/machine).
    Includes secondary entropy for additional isolation.
    Returns base64 encoded string.
    """
    if not data:
        raise ValueError("Cannot encrypt empty data with DPAPI")
    if not is_available():
        logger.error("DPAPI not available on this platform")
        raise DPAPIError("DPAPI (win32crypt) is not available on this platform")
    try:
        import win32crypt

        data_bytes = data.encode("utf-8")
        # CryptProtectData(data, description, entropy, reserved, prompt, flags)
        encrypted_bytes = win32crypt.CryptProtectData(
            data_bytes, "UKG_Data", ENTROPY, None, None, 0
        )
        return base64.b64encode(encrypted_bytes).decode("utf-8")
    except Exception as e:
        logger.error(f"DPAPI Encryption Failure: {type(e).__name__}")
        raise DPAPIError(f"DPAPI encryption failed: {type(e).__name__}") from e


def decrypt_data(encrypted_data_b64: str) -> str:
    """
    Decrypts data using Windows DPAPI.
    Input is base64 encoded string.
    """
    if not encrypted_data_b64:
        raise ValueError("Cannot decrypt empty data with DPAPI")
    if not is_available():
        logger.error("DPAPI not available on this platform")
        raise DPAPIError("DPAPI (win32crypt) is not available on this platform")
    try:
        import win32crypt

        encrypted_bytes = base64.b64decode(encrypted_data_b64.encode("utf-8"))
        # CryptUnprotectData(data, entropy, reserved, prompt, flags)
        _description, decrypted_bytes = win32crypt.CryptUnprotectData(
            encrypted_bytes, ENTROPY, None, None, 0
        )
        return decrypted_bytes.decode("utf-8")
    except Exception as e:
        logger.error(f"DPAPI Decryption Failure: {type(e).__name__}")
        raise DPAPIError(f"DPAPI decryption failed: {type(e).__name__}") from e
