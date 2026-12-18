"""Decode page bytes before parsing. Do not strip valid accented letters."""

import codecs
from ftfy import fix_text
import re
import unicodedata
from bs4 import UnicodeDammit


def decode_page(raw, content_type=""):
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        labels = re.findall(
            r'charset\s*=\s*["\x27]?([\w.-]+)',
            raw[:8192].decode("ascii", "ignore") + " " + content_type,
            re.I,
        )
        for label in labels:
            try:
                return raw.decode(
                    "cp1252" if label.lower() in ("iso-8859-1", "latin1") else label
                )
            except (LookupError, UnicodeError):
                continue
        return UnicodeDammit(raw, is_html=True).unicode_markup or raw.decode(
            "utf8", "replace"
        )


def clean_line(value):
    return " ".join(
        unicodedata.normalize("NFC", fix_text(value or ""))
        .replace("\u200b", "")
        .replace("\ufeff", "")
        .split()
    )
