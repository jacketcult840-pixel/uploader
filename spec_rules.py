"""Normalize facts before pricing. Never infer a lining or pocket location."""

import re
from text_clean import clean_line
from bs4 import BeautifulSoup

FIELDS = {
    "Material": "fabric|external material|outer material|external|shell material|outer shell|material type",
    "Inner": "internal|internal lining|inner lining|lining|interior|inside lining|lining material",
    "Front": "closure|closure type|front closure|closure style|front style",
    "Collar": "collar style|collar type|neckline",
    "Pockets": "pocket|pocket style|pockets style",
    "Sleeves": "sleeve|sleeve style|sleeve length",
    "Cuffs": "cuff|cuff style|cuffs style",
    "Color": "colour|colors|colours|available colors",
    "Hood": "hood style",
    "Waistband": "waist band",
    "Fit": "fitting",
    "Design": "pattern",
    "Embroidery": "embroidery details",
    "Style": "product style",
    "Length": "coat length",
    "Waist": "waist style",
    "Patches": "patch",
    "Fabric Composition": "composition",
}
ALIASES = {k.lower(): f for f, v in FIELDS.items() for k in [f, *v.split("|")]}
LABEL = re.compile(
    r"(?<!\w)("
    + "|".join(map(re.escape, sorted(ALIASES, key=len, reverse=True)))
    + r")\s*(?::|：|\s[-–—]\s)\s*",
    re.I,
)
WORDS = {
    "denin": "Denim",
    "denen": "Denim",
    "denem": "Denim",
    "dennim": "Denim",
    "poliest": "Polyester",
    "polyster": "Polyester",
    "polyestor": "Polyester",
    "coton": "Cotton",
    "cotten": "Cotton",
    "cottom": "Cotton",
    "flece": "Fleece",
    "fleeze": "Fleece",
    "fleeec": "Fleece",
    "leathar": "Leather",
    "geniune": "Genuine",
    "genune": "Genuine",
    "sued leather": "Suede Leather",
    "visocse": "Viscose",
    "parachut": "Parachute",
    "fabirc": "Fabric",
    "pocktes": "Pockets",
    "kangroo": "Kangaroo",
    "kengroo": "Kangaroo",
    "outter": "Outside",
    "bule": "Blue",
    "balck": "Black",
    "brwon": "Brown",
    "navyblue": "Navy Blue",
    "skyblue": "Sky Blue",
    "darkbrown": "Dark Brown",
}
PRICES = {
    "shearling": 159,
    "suede leather": 159,
    "leather": 159,
    "wool": 109,
    "cotton": 99,
    "polyester": 99,
    "fleece": 89,
    "parachute": 99,
    "suiting": 109,
    "denim": 99,
    "satin": 99,
    "velvet": 109,
    "corduroy": 109,
    "sequin": 129,
    "fur": 169,
    "suede": 129,
    "puffer": 99,
}


def defaults():
    return [
        {"enabled": True, "field": "All", "find": k, "replace": v}
        for k, v in WORDS.items()
    ]


def replace_words(text, field, rules):
    for row in rules:
        a = row.get("find", "").strip()
        if a and row.get("enabled", True) and row.get("field", "All") in ("All", field):
            text = re.sub(
                r"(?<!\w)" + re.escape(a) + r"(?!\w)",
                lambda m: row["replace"].strip(),
                text,
                flags=re.I,
            )
    return text


def title_clean(t, host):
    t = clean_line(t)
    t = re.sub(r"^(?:NEW!\s*|Buy\s+(?=.+ Online$))|\s+Online$", "", t, flags=re.I)
    t = re.sub(
        r"\s+[|–—-]\s*(?:free shipping.*|\d+% off.*|"
        + re.escape(host.split(".")[0])
        + r"(?:\.\w+)?)$",
        "",
        t,
        flags=re.I,
    )
    return re.sub(
        r"\b(jacket|coat|hoodie|shirt|peacoat|vest)\s+\1\b", r"\1", t, flags=re.I
    ).strip()


def caps(t):
    return " ".join(
        w.lower()
        if w.lower() in ("and", "or", "with", "of", "for", "at", "on", "in")
        else "YKK"
        if w.lower() == "ykk"
        else w[:1].upper() + w[1:]
        for w in t.split()
    )


def pockets(t):
    nums = "Zero One Two Three Four Five Six Seven Eight Nine Ten".split()
    t = re.sub(r"\b(10|[1-9])\b", lambda m: nums[int(m[0])], t)
    t = re.sub(r"\b(?:inner|inside)\b", "inside", t, flags=re.I)
    t = re.sub(r"\b(?:outer|outside)\b", "outside", t, flags=re.I)
    t = re.sub(r"\bside front\b", "side", t, flags=re.I)
    t = re.sub(r"\bwelted\b", "welt", t, flags=re.I)
    parts = re.split(r"\s*(?:,|;|&|\band\b|\+)\s*", t, flags=re.I)
    if not all(
        re.match(r"^(?:one|two|three|four|five|six|seven|eight|nine|ten)\b", v, re.I)
        for v in parts
    ):
        return re.sub("kangaroo style pocket", "Kangaroo Pocket", t, flags=re.I)

    def part(v):
        tail = (
            "Pocket"
            if v.lower().startswith("one ") or v.lower() == "one"
            else "Pockets"
        )
        if re.search(r"\bpockets?\b", v, re.I):
            return re.sub(r"\bpockets?\b", tail, v, count=1, flags=re.I)
        return v + " " + tail

    return " and ".join(part(v) for v in parts)


def normal(field, t, rules):
    t = replace_words(clean_line(t), field, rules)
    t = re.sub(r"\s*&\s*", " and ", t)
    t = re.sub(
        r"\b(fabric|lining|collar|closure|pockets|sleeves|cuffs)\s+\1\b",
        r"\1",
        t,
        flags=re.I,
    )
    if field in ("Front", "Collar", "Cuffs", "Sleeves"):
        t = re.sub(r"(?<=[A-Za-z])[-‐‑–](?=[A-Za-z])", " ", t)
        t = re.sub(
            r"\b(?:rib(?:bed)? knit(?:ted)?|ribbed)\b", "Rib Knit", t, flags=re.I
        )
    key = t.casefold().strip()
    if field == "Inner" and key in (
        "viscose",
        "satin",
        "polyester",
        "mesh",
        "fur",
        "faux fur",
        "sherpa",
        "quilted",
        "cotton",
        "silk",
        "fleece",
        "soft viscose",
    ):
        t += " Lining"
    if field == "Material" and re.fullmatch(
        r"(?:fleece|cotton|denim|polyester|wool) fabric", t, re.I
    ):
        t = t.rsplit(" ", 1)[0]
    if field == "Front":
        t = re.sub(r"^front\s+", "", t, flags=re.I)
        t = re.sub(r"\bbuttoned\b", "Button", t, flags=re.I)
        t = re.sub(r"\bpull over\b", "Pullover", t, flags=re.I)
        t = re.sub(r"\bzip up\b", "Zipper", t, flags=re.I)
        supplied = bool(re.search(r"\bclosure$", t, re.I))
        t = re.sub(r"\s+(?:style|closure)\s*(?:closure)?$", "", t, flags=re.I)
        if supplied or re.search(
            r"\b(button|buttons|zip|zipper|pullover|press stud|snap|toggle|frog|magnetic|buckle|velcro|hook and eye|lace up|drawstring)$",
            t,
            re.I,
        ):
            t += " Closure"
    elif field == "Pockets":
        t = pockets(t)
    elif field == "Collar":
        t = re.sub("standup", "Stand Up", t, flags=re.I)
        t = re.sub(r"\b(hooded|lapel) style\b", r"\1", t, flags=re.I)
        if not re.search(r"collar|neck|hood$|collarless", t, re.I):
            t += " Collar"
    elif field == "Cuffs":
        t = re.sub(
            r"\b(?:buttoned|zipped)\b",
            lambda m: {
                "buttoned": "Button",
                "zipped": "Zipper",
            }[m[0].lower()],
            t,
            flags=re.I,
        )
        if not re.search("cuffs?", t, re.I):
            t += " Cuffs"
        t = re.sub(r"\bcuff$", "Cuffs", t, flags=re.I)
    elif field == "Sleeves" and re.fullmatch(
        r"(?:full(?: length)?|long|half|short)(?: sleeves?)?", key
    ):
        t = ("Full Length" if key.startswith("full") else t.split()[0]) + " Sleeves"
    elif field == "Color":
        t = re.sub(r"\s+colou?r$", "", t, flags=re.I)
        t = re.sub(r",\s*", ", ", t)
    return caps(t)


def extract(soup, ld=None):
    nodes = soup.select(
        ".woocommerce-product-details__short-description,.product-short-description,.short-description,.short-description__content,#tab-description,.woocommerce-Tabs-panel--description,.product-description,.product__description,.product-specifications,.product-details__description,.decormi-accordion-content,.product-specs,table.woocommerce-product-attributes,[itemprop=description]"
    )
    sources = []
    for node in nodes:
        copy = BeautifulSoup(str(node), "lxml")
        for el in copy.select("script,style,form,.related,.reviews"):
            el.decompose()
        for tr in copy.select("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.select("th,td")]
            if len(cells) == 2:
                tr.replace_with("\n" + cells[0].rstrip(":") + ": " + cells[1] + "\n")
        for tag in copy.select("li,p,br,h2,h3,h4,div"):
            tag.insert_before("\n")
            tag.insert_after("\n")
        sources.append(copy.get_text(" ", strip=False))
    if ld:
        sources.append(
            BeautifulSoup(str(ld.get("description") or ""), "lxml").get_text("\n")
        )
    lines = []
    for src in sources:
        for line in src.splitlines():
            line = clean_line(line)
            if re.fullmatch(
                r"(?i)(?:jacket|trouser|pant|pants|blazer|coat)(?: details| specifications| specs)?\s*:?",
                line,
            ):
                lines.append("[" + line.rstrip(":") + "]")
            matches = list(LABEL.finditer(line))
            for i, m in enumerate(matches):
                if i == 0 and m.start() > 4 and len(matches) == 1:
                    continue
                v = line[
                    m.end() : matches[i + 1].start() if i + 1 < len(matches) else None
                ].strip(" ;|•")
                if v and len(v) <= 150:
                    lines.append(m[1] + ": " + v)
        if len(lines) >= 3:
            break
    if not any(
        s.lower().startswith(("material:", "fabric:", "external material:"))
        for s in lines
    ):
        for el in soup.select(
            ".summary li,#tab-description li,.product-short-description li,.product-info li,.woocommerce-product-attributes tr,.product-specifications li"
        ):
            value = clean_line(el.get_text(" ", strip=True))
            m = re.fullmatch(
                r"(material|fabric|collar|pockets?|cuffs?|closure|lining|sleeves?|colour|color)\s*[:–-]?\s+(.{1,85})",
                value,
                re.I,
            )
            if m and m[2].lower() not in ("guide", "chart", "options", "sizing"):
                pair = m[1] + ": " + m[2]
                if pair not in lines:
                    lines.append(pair)
    return "\n".join(lines)


def normalize(text, rules=None):
    rules = defaults() if rules is None else rules
    parts = {"": {}}
    section = ""
    alerts = []
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line
            parts.setdefault(section, {})
            continue
        k, sep, v = line.partition(":")
        field = ALIASES.get(k.lower().strip())
        if (
            not field
            or not sep
            or not v.strip()
            or re.search(
                r"please select|choose an option|^(?:n/a|none|-+)$", v.strip(), re.I
            )
        ):
            alerts.append("Check specification: " + line[:90])
            continue
        v = normal(field, v, rules)
        if field == "Front" and "lining" in v.lower():
            alerts.append("Lining found under Front. Check manually.")
            continue
        if field in parts[section] and parts[section][field] != v:
            alerts.append("Conflicting " + field + ": " + v)
            continue
        parts[section][field] = v
    out = []
    for sec, values in parts.items():
        if not values:
            continue
        if sec:
            out.append(sec)
        out.extend(k + ": " + values[k] for k in FIELDS if k in values)
    return "\n".join(out), alerts


def price(spec, prices=PRICES):
    m = re.search(r"^Material:\s*(.*)$", spec, re.M | re.I)
    if not m:
        return ""
    material = m[1].lower()
    if "wool" in material and "leather" in material and "sleeve" in material:
        return str(prices.get("wool", ""))
    if "suede leather" in material:
        return str(prices.get("suede leather", ""))
    matches = {
        str(val)
        for k, val in prices.items()
        if re.search(r"\b" + re.escape(k.lower()) + r"\b", material)
    }
    return matches.pop() if len(matches) == 1 else ""
