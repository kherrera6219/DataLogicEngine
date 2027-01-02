#!/usr/bin/env python3
"""
Generate secure secrets for production deployment.
Run this script to generate cryptographically secure keys for your .env file.

Usage:
    python scripts/generate_secrets.py

Output:
    Displays credentials on an interactive terminal. Do not record the session.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
import os
import secrets
import stat
import sys


@contextmanager
def _credential_terminal() -> Iterator[int]:
    """Reject redirection and use a separate handle for private display."""
    stream = sys.stdout
    message = (
        "Credential display requires an interactive terminal. "
        "Run without redirection, piping or session recording."
    )
    if stream is None or stream is not sys.__stdout__:
        raise SystemExit(message)
    try:
        if stream.fileno() != 1 or not stream.isatty():
            raise SystemExit(message)
        # A Windows character device such as NUL can pass isatty().
        os.get_terminal_size(1)
        # Open an existing device only, without creating or truncating a file.
        # Check the same descriptor used for the unbuffered display below.
        device = "CONOUT$" if os.name == "nt" else "/dev/tty"
        flags = os.O_WRONLY | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(device, flags)
        try:
            if not stat.S_ISCHR(os.fstat(fd).st_mode) or not os.isatty(fd):
                raise SystemExit(message)
            yield fd
        finally:
            os.close(fd)
    except (AttributeError, OSError, ValueError):
        raise SystemExit(message) from None


def require_credential_terminal() -> None:
    """Verify console access before generating or saving new credentials."""
    with _credential_terminal():
        return


def display_credential(line: str) -> None:
    """Recheck the output destination at the point of disclosure."""
    with _credential_terminal() as fd:
        remaining = (line + os.linesep).encode("ascii")
        while remaining:
            written = os.write(fd, remaining)
            if written <= 0:
                raise SystemExit("Credential display failed on the terminal.")
            remaining = remaining[written:]


def generate_secret(length=32):
    """Generate a cryptographically secure secret key."""
    return secrets.token_hex(length)


def main():
    require_credential_terminal()
    print("=" * 80)
    print("DataLogicEngine - Production Secrets Generator")
    print("=" * 80)
    print()
    print("⚠️  SECURITY WARNING:")
    print("   - Never commit these secrets to version control")
    print("   - Store them securely (password manager, vault, etc.)")
    print("   - Generate NEW secrets for each environment")
    print("   - Rotate secrets regularly (every 90 days recommended)")
    print()
    print("=" * 80)
    print()

    # Generate secrets
    secret_key = generate_secret(32)  # 64 characters
    jwt_secret_key = generate_secret(32)  # 64 characters
    session_secret = generate_secret(32)  # 64 characters

    # Display in .env format
    print("Add these lines to your .env.production file:")
    print()
    print(
        "# ============================================================================"
    )
    print(
        "# SECURITY SETTINGS - Generated on",
        datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC"),
    )
    print(
        "# ============================================================================"
    )
    display_credential(f"SECRET_KEY={secret_key}")
    display_credential(f"JWT_SECRET_KEY={jwt_secret_key}")
    display_credential(f"SESSION_SECRET={session_secret}")
    print()
    print(
        "# ============================================================================"
    )
    print("# ADMIN CREDENTIALS - CHANGE THESE!")
    print(
        "# ============================================================================"
    )
    print("# Generate strong admin credentials:")
    admin_username = f"admin_{secrets.token_hex(4)}"
    admin_password = secrets.token_urlsafe(24)  # 24 characters, URL-safe
    display_credential(f"ADMIN_USERNAME={admin_username}")
    display_credential(f"ADMIN_PASSWORD={admin_password}")
    print()

    # Additional security tokens
    print(
        "# ============================================================================"
    )
    print("# OPTIONAL: Additional Security Tokens")
    print(
        "# ============================================================================"
    )
    csrf_key = generate_secret(32)
    encryption_key = generate_secret(32)
    display_credential(f"WTF_CSRF_SECRET_KEY={csrf_key}")
    display_credential(f"ENCRYPTION_KEY={encryption_key}")
    print()

    print("=" * 80)
    print("✅ Secrets generated successfully!")
    print()
    print("NEXT STEPS:")
    print("1. Copy the secrets above to your .env.production file")
    print("2. Set FLASK_ENV=production")
    print("3. Configure CORS_ORIGINS with your actual domains")
    print("4. Set SESSION_COOKIE_SECURE=true")
    print("5. Configure your SSL/TLS certificates")
    print("6. Run: python scripts/validate_production_config.py")
    print("=" * 80)


if __name__ == "__main__":
    main()
