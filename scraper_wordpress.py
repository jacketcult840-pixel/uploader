from __future__ import annotations

import html as html_lib
import json
import re

from bs4 import BeautifulSoup

from text_clean import clean_line as clean_text


def _first_product_jsonld(soup: BeautifulSoup) -> dict:
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text() or ""
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except Exception:
            continue

        stack = obj if isinstance(obj, list) else [obj]
        while stack:
            item = stack.pop(0)
            if isinstance(item, list):
                stack.extend(item)
                continue
            if not isinstance(item, dict):
                continue
            if item.get("@type") == "Product":
                return item
            graph = item.get("@graph")
            if isinstance(graph, list):
                stack.extend(graph)
    return {}


def _parse_variations(form) -> list[dict]:
    if not form:
        return []
    raw = form.get("data-product_variations") or ""
    if not raw or raw == "false":
        return []
    try:
        return json.loads(html_lib.unescape(raw))
    except Exception:
        return []


def _variation_gender_hint(form, variations: list[dict]) -> str | None:
    if not form:
        return None

    def normalize_name(value: str) -> str:
        value = clean_text(value or "").lower()

        # WooCommerce prefixes remove
        value = value.replace("attribute_", "")
        value = value.replace("pa_", "")

        # _, - ko spaces mein normalize
        value = re.sub(r"[_\-]+", " ", value)
        value = re.sub(r"\s+", " ", value).strip()

        return value

    attribute_names = set()
    options_by_name = {}

    # ==========================================================
    # 1. ACTUAL SELECT FIELDS
    # ==========================================================
    for select in form.select("select"):
        raw_name = select.get("name") or select.get("id") or ""

        name = normalize_name(raw_name)

        if name:
            attribute_names.add(name)

        options = set()

        for option in select.find_all("option"):
            option_text = clean_text(option.get_text(" ", strip=True)).lower().strip()

            option_value = (option.get("value") or "").lower().strip()

            if option_text:
                options.add(option_text)

            if option_value:
                options.add(option_value)

        options_by_name[name] = options

    # ==========================================================
    # 2. LABELS
    # ==========================================================
    for label in form.select("label"):
        label_text = normalize_name(label.get_text(" ", strip=True))

        if label_text:
            attribute_names.add(label_text)

    # ==========================================================
    # 3. VARIATION JSON ATTRIBUTE KEYS
    # ==========================================================
    for variation in variations:
        attrs = variation.get("attributes") or {}

        for key in attrs.keys():
            normalized = normalize_name(str(key))

            if normalized:
                attribute_names.add(normalized)

    # ==========================================================
    # 4. SIZE ATTRIBUTE DETECTION
    # IMPORTANT:
    # Women/Men Size has HIGHER priority than Gender selector.
    # ==========================================================

    women_size_names = {
        "women size",
        "women sizes",
        "womens size",
        "womens sizes",
        "women's size",
        "women's sizes",
    }

    men_size_names = {
        "men size",
        "men sizes",
        "mens size",
        "mens sizes",
        "men's size",
        "men's sizes",
    }

    has_women_size = any(name in women_size_names for name in attribute_names)

    has_men_size = any(name in men_size_names for name in attribute_names)

    # Women-specific product
    if has_women_size and not has_men_size:
        return "Women"

    # Men-specific product
    if has_men_size and not has_women_size:
        return "Men"

    # Both Men + Women size attributes
    if has_women_size and has_men_size:
        return "Unisex"

    # ==========================================================
    # 5. GENDER SELECTOR
    # Only check this if no Men/Women-specific size was found.
    # ==========================================================

    for name, options in options_by_name.items():
        if name == "gender" or "gender" in name.split():
            # IMPORTANT:
            # exact option comparison.
            # "male" must NOT match inside "female".
            has_male = "male" in options
            has_female = "female" in options

            if has_male and has_female:
                return "Unisex"

            if has_female and not has_male:
                return "Women"

            if has_male and not has_female:
                return "Men"

    return None
