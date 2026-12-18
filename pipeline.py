import json, re
from urllib.parse import urlsplit, urlunsplit
from bs4 import BeautifulSoup
from text_clean import decode_page
from http_client import get, canonical
from scraper_wordpress import (
    _first_product_jsonld,
    _variation_gender_hint,
    _parse_variations,
)
from spec_rules import extract, normalize, price, title_clean
from gallery import gallery, groups, prepare


def heading(soup, title, host):
    for el in soup.select(
        '.product-desc h2,#tab-description h2,.woocommerce-Tabs-panel--description h2,.product-description h2,.product__description h2,[itemprop="description"] h2,.rte h2'
    ):
        if (
            el.find_parent(attrs={"hidden": True})
            or el.has_attr("hidden")
            or el.get("aria-hidden") == "true"
        ):
            continue
        t = title_clean(el.get_text(" ", strip=True), host)
        t = re.sub(r"^(?:product )?description\s*[:–-]?\s*", "", t, flags=re.I)
        if len(t) < 4 or re.match(
            r"^(?:product (?:details|specifications|features)|specifications?|description|shipping|size (?:guide|chart)|related products|frequently asked|reviews|customer reviews|you may|additional information|faq|returns?)\b",
            t,
            re.I,
        ):
            continue
        if set(re.findall(r"\w{3,}", title.casefold())) & set(
            re.findall(r"\w{3,}", t.casefold())
        ):
            return t
    return ""


def suggest(title, hint):
    t = title.lower()
    w = bool(re.search(r"\b(?:women(?:['’]?s)?|female|ladies)\b", t))
    m = bool(re.search(r"\b(?:men(?:['’]?s)?|male)\b", t))
    if "unisex" in t:
        return "Unisex"
    if w != m:
        return "Women" if w else "Men"
    if w and m or "unisex" in t:
        return "Unisex"
    return hint or "Review"


def attributes(gender, title):
    if re.search(r"\b(?:peacoat|overcoat|coat|trenchcoat)\b", title, re.I):
        return ["Coat Size"]
    if re.search(r"\bblazer\b", title, re.I):
        return ["Blazer & Jacket Size"]
    if re.search(r"\btrousers?\b", title, re.I):
        return ["Trouser Size"]
    if re.search(r"\bpants?\b", title, re.I):
        return ["Pant Size"]
    if gender in ("Women", "Men"):
        return [gender + " Size"]
    return ["Size", "Gender"] if gender == "Unisex" else ["Size"]


def parse_page(data, url, shop=False):
    host = urlsplit(url).hostname.removeprefix("www.")
    if shop:
        j = json.loads(data)
        title = title_clean(j["title"], host)
        soup = BeautifulSoup(
            '<div class="product-description">'
            + (j.get("description") or "")
            + "</div>",
            "lxml",
        )
        arr = groups(
            [[v.get("src") if isinstance(v, dict) else v] for v in j.get("images", [])],
            url,
        )
        hint = None
        source = "Shopify product feed"
        ld = {}
    else:
        soup = BeautifulSoup(data, "lxml")
        ld = _first_product_jsonld(soup)
        h = soup.select_one(
            "h1.product_title,h1.product-title,h1.entry-title,.summary h1,main h1,h1"
        )
        title = title_clean(
            h.get_text(" ", strip=True) if h else ld.get("name", ""), host
        )
        if not (
            ld
            or soup.select_one(
                'form.cart,.woocommerce-product-gallery,figure.image-item,.product-images,.product__media-list,meta[property="og:type"][content="product"],.product-info-main,.wrap-detail-gallery,#button-cart,body.single-product,form[action*="/cart/add"]'
            )
        ):
            raise ValueError("No product markup. Check the URL or import saved HTML.")
        arr, source = gallery(soup, url, ld)
        form = soup.select_one("form.variations_form")
        hint = _variation_gender_hint(form, _parse_variations(form))
    if not title or re.search(
        "access denied|just a moment|404 not found|captcha", title, re.I
    ):
        raise ValueError("Missing or blocked product title.")
    h2 = heading(soup, title, host)
    meta = [
        el.get_text(" ", strip=True)
        for el in soup.select(
            ".posted_in a,.woocommerce-breadcrumb a,.product_meta .gender"
        )
    ]
    meta.extend(str(ld.get(k, "")) for k in ("category", "gender", "audience"))
    meta.extend(
        x.get("content", "")
        for x in soup.select('meta[property="product:gender"],meta[itemprop="gender"]')
    )
    signals = {
        x
        for x in (
            hint,
            suggest(title, None),
            suggest(h2, None),
            suggest(" ".join(meta), None),
        )
        if x and x != "Review"
    }
    gender = (
        next(iter(signals))
        if len(signals) == 1
        else "Review"
        if signals
        else "Unspecified"
    )
    design = soup.select_one('form.variations_form select[name*="design"]')
    return {
        "design": [
            o.get_text(" ", strip=True)
            for o in design.select('option[value]:not([value=""])')
        ]
        if design
        else [],
        "url": url,
        "title": title,
        "h2": h2,
        "raw": extract(soup, ld),
        "gender": gender,
        "hint": hint,
        "gallery": arr,
        "method": source,
    }


def read_source(url, mode="Auto", saved=None):
    slash = urlsplit(url).path.endswith("/")
    url = canonical(url)
    if slash:
        before, mark, after = url.partition("?")
        url = before + "/" + mark + after
    if saved is not None:
        return parse_page(decode_page(saved), url)
    if mode == "Shopify" or (mode == "Auto" and "/products/" in urlsplit(url).path):
        try:
            p = urlsplit(url)
            b, _, _ = get(
                urlunsplit(
                    (
                        p.scheme,
                        p.netloc,
                        p.path.rstrip("/").removesuffix(".js") + ".js",
                        "",
                        "",
                    )
                )
            )
            return parse_page(decode_page(b), url, True)
        except Exception:
            if mode == "Shopify":
                raise
    b, final, mime = get(url)
    return parse_page(decode_page(b, mime), final)


def prepare_product(url, mode, rules, prices, limit, saved=None, check=None):
    item = read_source(url, mode, saved)
    if check:
        check(item["title"])
    spec, notes = normalize(item["raw"], rules)
    money = price(spec, prices)
    if not money:
        notes.append("Unrecognized or mixed material. Enter a verified price.")
    if item["gender"] == "Review" or item["hint"] and item["gender"] != item["hint"]:
        notes.append("Confirm gender and sizes.")
    if item["method"] in ("Cover only", "Product schema"):
        notes.append("Gallery fallback. Confirm completeness.")
    if item["design"]:
        notes.append(
            "Source Design options: "
            + ", ".join(item["design"])
            + ". Separate prices are not imported. Check the base price and use WooCommerce for paid options."
        )
    if not item["h2"]:
        notes.append(
            "No product description H2 found. Enter a heading before approval."
        )
    elif item["h2"] == item["title"]:
        notes.append("Source H2 matches H1.")
    if re.search(r"\b(?:suit|tracksuit|two piece|2 piece)\b", item["title"], re.I):
        notes.append(
            "Set detected. Use the full editor for optional pants or multiple prices."
        )
    photos, more = prepare(item["gallery"], limit)
    item.update(
        spec=spec,
        price=money,
        notes=notes + more,
        photos=photos,
        attrs=attributes(item["gender"], item["title"]),
        approved=False,
    )
    return item


def capture_import(blob, rules, prices):
    from base64 import b64decode
    from html import escape
    from gallery import process

    if len(blob) > 48_000_000:
        raise ValueError("Preview exceeds 48 MB.")
    source = json.loads(blob)
    if source.get("format") != "studio-2":
        raise ValueError("Use a Product Studio browser export.")
    url = canonical(source["url"])
    if not url.startswith(("https://", "http://")) or not urlsplit(url).hostname:
        raise ValueError("Missing URL.")
    html = (
        "<main><h1>"
        + escape(source["title"])
        + '</h1><div id="tab-description" class="product-description">'
        + "".join("<h2>" + escape(t) + "</h2>" for t in source["h2"])
        + "".join(
            "<li>" + escape(line) + "</li>" for line in dict.fromkeys(source["specs"])
        )
        + '</div><form class="variations_form cart">'
        + "".join(
            '<select name="'
            + escape(s["name"])
            + '">'
            + "".join(
                '<option value="' + escape(v) + '">' + escape(v) + "</option>"
                for v in s["values"]
            )
            + "</select>"
            for s in source.get("choices", [])
        )
        + "</form></main>"
    )
    item = prepare_product(url, "Auto", rules, prices, 0, html.encode())
    item["method"] = "Browser preview"
    item["notes"].append("Check rendered photos and sizes against the original.")
    seen = set()
    for i, b in enumerate(source["photos"][:30]):
        try:
            photo = process(b64decode(b, validate=True), "Browser photo " + str(i + 1))
        except Exception:
            item["notes"].append("Invalid browser photo " + str(i + 1))
            continue
        if photo["hash"] not in seen:
            item["photos"].append(photo)
        seen.add(photo["hash"])
    return item
