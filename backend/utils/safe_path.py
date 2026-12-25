from pathlib import Path


def get_safe_path(base_dir: str, user_path: str) -> str:
    """Resolve a path within the base directory or raise ValueError."""
    base = Path(base_dir).resolve()

    # Remove leading separators to prevent absolute path injection
    cleaned_user_path = user_path.lstrip("/\\")

    # Join and resolve
    requested_path = (base / cleaned_user_path).resolve()

    if not requested_path.is_relative_to(base):
        raise ValueError(
            f"Security Violation: Path {user_path} is outside of {base_dir}"
        )

    return str(requested_path)
