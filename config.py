import os

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

try:
    import streamlit as st
except Exception:  # streamlit is optional for CLI use
    st = None


def _get_secret(name: str, default: str = "") -> str:
    """Read from Streamlit secrets first, then environment variables."""
    if st is not None:
        try:
            if name in st.secrets:
                return str(st.secrets[name])
        except Exception:
            pass
    return os.getenv(name, default)


STORE_DEFINITIONS = {
    "Voggaci": ("VOGGACI", "https://voggaci.com"),
    "The Movie Attire": ("THE_MOVIE_ATTIRE", "https://themovieattire.com"),
    "Nyoshopping": ("NYOSHOPPING", "https://nyoshopping.com"),
    "Jacket Cult": ("JACKET_CULT", "https://jacketcult.shop"),
    "Maher Outfits": ("MAHER_OUTFITS", "https://maheroutfits.com"),
    "Urbn Leather": ("URBN_LEATHER", "https://urbnleather.com"),
}


def _build_store(prefix: str, default_url: str) -> dict:
    return {
        "STORE_URL": _get_secret(f"{prefix}_STORE_URL", default_url).rstrip("/"),
        "AUTH_MODE": _get_secret(f"{prefix}_AUTH_MODE", "woo").strip().lower(),
        "CK": _get_secret(f"{prefix}_CK"),
        "CS": _get_secret(f"{prefix}_CS"),
        "WP_USER": _get_secret(f"{prefix}_WP_USER"),
        "WP_PASS": _get_secret(f"{prefix}_WP_PASS"),
    }


STORES = {
    display_name: _build_store(prefix, default_url)
    for display_name, (prefix, default_url) in STORE_DEFINITIONS.items()
}


MAX_IMAGES = max(0, min(60, int(_get_secret("MAX_IMAGES", "0") or 0)))
IMAGE_SIZE = max(512, min(2048, int(_get_secret("IMAGE_SIZE", "1024"))))
IMAGE_QUALITY = max(60, min(100, int(_get_secret("IMAGE_QUALITY", "88"))))


def missing_store_credentials(store: dict) -> list[str]:
    required = ["STORE_URL", "CK", "CS", "WP_USER", "WP_PASS"]
    if store.get("AUTH_MODE") == "wordpress":
        required = ["STORE_URL", "WP_USER", "WP_PASS"]
    return [key for key in required if not str(store.get(key) or "").strip()]
