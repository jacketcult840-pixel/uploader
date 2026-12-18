from __future__ import annotations
from decimal import Decimal
from html import escape, unescape
from urllib.parse import urlsplit, urljoin
from concurrent.futures import ThreadPoolExecutor
import threading, re, requests, unicodedata
from difflib import SequenceMatcher
from bs4 import BeautifulSoup
import state, config
from http_client import canonical, get
from gallery import process, similar
from text_clean import clean_line

locks = [threading.Lock() for _ in range(32)]


class Duplicate(ValueError):
    pass


def key(s):
    return " ".join(re.findall(r"\w+", unescape(s).casefold()))


def slug(t):
    s = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    return re.sub("[^a-z0-9]+", "-", s.lower()).strip("-")[:85] or "product"


def price_text(s):
    s = str(s).strip()
    if not re.fullmatch(r"\d{1,7}(?:\.\d{1,2})?", s) or Decimal(s) <= 0:
        raise ValueError("Enter a positive price with up to two decimals.")
    return re.sub(r"\.00$", "", s)


def sku_for(url):
    return "TMA-" + state.digest(canonical(url))[:16].upper()


def validation(p):
    for f in ("title", "h2", "spec"):
        if not p.get(f, "").strip() or re.search(
            r"<[^>]*>|\[/?(?:script|gallery|products?)\b|\ufffd|please select",
            p[f],
            re.I,
        ):
            raise ValueError(
                "Check " + f + " for missing text, placeholders or markup."
            )
    if "\n" in p["h2"] or len(p["h2"]) > 300:
        raise ValueError("Enter one heading only.")
    if not re.search("^Material: .+", p["spec"], re.M):
        raise ValueError("A verified Material line is required.")
    if any(
        not re.fullmatch(r"[^:<>]+:\s*\S.*", v) and not re.fullmatch(r"\[[\w -]+\]", v)
        for v in p["spec"].splitlines()
        if v.strip()
    ):
        raise ValueError("Use one Label: Value per specification line.")
    if p.get("gender") == "Review":
        raise ValueError("Select Men, Women or Unisex.")
    price_text(p["price"])
    if p.get("sale") and Decimal(price_text(p["sale"])) >= Decimal(str(p["price"])):
        raise ValueError("Sale price must be lower than regular price.")
    if not p["attrs"] or len(set(p["attrs"])) != len(p["attrs"]):
        raise ValueError("Select ordered attributes.")
    if sum(i["enabled"] for i in p["photos"]) < p.get("minimum", 1):
        raise ValueError("Too few enabled images.")
    if sum(i.get("angle") == "Front" for i in p["photos"] if i["enabled"]) > 1:
        raise ValueError("Select at most one Front photo.")


def specs_html(spec):
    rows = []
    for line in spec.splitlines():
        if line.startswith("["):
            rows.append("<strong>" + escape(line.strip("[]")) + "</strong>")
        elif line.strip():
            rows.append(escape(line))
    return "<strong>Product Specifications:</strong><br><br>" + "<br>".join(rows)


def category_guess(cats, title, gender):
    t = key(title)
    names = [key(c["name"]) for c in cats]

    def stem(s):
        return (
            re.sub(r"\b(women|men) s\b", r"\1", s)
            .replace("womens ", "women ")
            .replace("mens ", "men ")
        )

    kinds = [
        "leather jacket",
        "denim jacket",
        "varsity jacket",
        "bomber jacket",
        "track jacket",
        "hoodie",
        "sweatshirt",
        "peacoat",
        "coat",
        "blazer",
        "jacket",
        "shirt",
        "vest",
        "suit",
    ]
    g = gender.lower() if gender in ("Women", "Men") else ""
    for prefix in [g, ""] if g else [""]:
        for kind in kinds:
            if not re.search(r"\b" + kind + r"\b", t):
                continue
            hits = [
                c["id"]
                for c, n in zip(cats, names)
                if stem(n).rstrip("s") == (prefix + " " + kind).strip()
            ]
            if len(hits) == 1:
                return hits
    hits = [c["id"] for c, n in zip(cats, names) if n == g and g]
    return hits if len(hits) == 1 else []


import time, hashlib, json
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class ReadRetry(Retry):
    """Leave long delays to an operator. Never replay a refused request."""

    def is_retry(self, method, status_code, has_retry_after=False):
        return method == "GET" and status_code in self.status_forcelist

    def sleep(self, response=None):
        if response is not None and response.headers.get("Retry-After"):
            from urllib3.exceptions import InvalidHeader

            try:
                delay = self.get_retry_after(response)
            except InvalidHeader:
                delay = None
            if delay is None or delay > 10:
                raise requests.exceptions.RetryError("Retry later")
            time.sleep(delay)
        else:
            time.sleep(max(0.6, self.get_backoff_time()))


def make_session():
    """Product Studio uses the original session pool with separate write policy."""
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": "ProductStudio/2.4 (WooCommerce integration)",
            "Accept": "application/json",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )
    # No automatic retry on writes, including connect failures.
    session.mount(
        "https://", HTTPAdapter(max_retries=0, pool_connections=10, pool_maxsize=10)
    )
    return session


def read_session():
    session = make_session()
    retry = ReadRetry(
        total=3,
        connect=3,
        read=2,
        status=3,
        other=0,
        backoff_factor=0.6,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    session.mount(
        "https://", HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
    )
    return session


_health = {}


def signature(name):
    return hashlib.sha256(
        json.dumps(config.STORES[name], sort_keys=True).encode()
    ).hexdigest()


def health(name):
    stamp, label = _health.get(signature(name), (0, "Not verified"))
    if not stamp:
        return "Not checked"
    age = int((time.monotonic() - stamp) // 60)
    return label if age < 3 else f"Last check {age} min ago · {label}"


def check_store(name):
    from datetime import datetime, timezone

    row = {
        "Store": name,
        "UTC": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    try:
        store = Store(name)
        store.probe()
        row["Result"] = "Read access verified"
    except ValueError as exc:
        row["Result"] = str(exc)
    except Exception as exc:
        row["Result"] = type(exc).__name__
    return row


class Store:
    def __init__(self, name):
        self.name = name
        self.cfg = config.STORES[name]
        self.base = self.cfg["STORE_URL"].rstrip("/")
        if config.missing_store_credentials(self.cfg):
            raise ValueError("Store credentials missing. Check Secrets.")
        if urlsplit(self.base).scheme != "https" or urlsplit(self.base).username:
            raise ValueError("Set an HTTPS store URL.")
        self.token = signature(name)
        if self.cfg.get("AUTH_MODE", "woo") not in ("woo", "wordpress"):
            raise ValueError("Use woo or wordpress for AUTH_MODE.")
        self.cache = {}
        self.session = read_session()
        self.wp_session = read_session()
        self.writers = threading.local()

    def writer(self, wp):
        # Each parallel media worker owns its own connection and cookies.
        key = "wp" if wp else "wc"
        if not hasattr(self.writers, key):
            setattr(self.writers, key, make_session())
        return getattr(self.writers, key)

    def review_catalog(self):
        result = self.catalog()
        _health[self.token] = (time.monotonic(), "Catalog loaded")
        return result

    def probe(self, full=False):
        for route in ("products", "products/attributes", "products/categories"):
            if full and route != "products":
                self.taxonomy(route)
                continue
            params = (
                {"per_page": 1, "orderby": "date", "order": "desc", "_fields": "id"}
                if route == "products"
                else {"per_page": 1, "_fields": "id"}
            )
            rows = self.request("GET", route, params=params)
            if not isinstance(rows, list):
                _health[self.token] = (time.monotonic(), "Unexpected response")
                raise ValueError("Expected a product catalog list at " + route)
        account = self.request("GET", "wp/v2/users/me", params={"_fields": "id"})
        if not isinstance(account, dict) or not account.get("id"):
            _health[self.token] = (time.monotonic(), "WP login failed")
            raise ValueError("WordPress user could not be verified.")
        _health[self.token] = (time.monotonic(), "Read access verified")

    def request(self, verb, path, **kw):
        try:
            return self._request(verb, path, **kw)
        except Exception as exc:
            code = re.search(r"HTTP [0-9]{3}", str(exc))
            _health[self.token] = (
                time.monotonic(),
                "Failed" + (" " + code[0] if code else ""),
            )
            raise

    def _request(self, verb, path, **kw):
        wp = path.startswith("wp/")
        auth = (
            ("WP_USER", "WP_PASS")
            if wp or self.cfg.get("AUTH_MODE") == "wordpress"
            else ("CK", "CS")
        )
        url = self.base + "/wp-json/" + ("" if wp else "wc/v3/") + path
        client = (
            (self.wp_session if wp else self.session)
            if verb == "GET"
            else self.writer(wp)
        )
        fn = client.request
        try:
            redirected = False
            for attempt in range(2):
                res = fn(
                    verb,
                    url,
                    auth=tuple(self.cfg[k].strip() for k in auth),
                    timeout=(10, 65),
                    allow_redirects=False,
                    **kw,
                )
                if verb != "GET" or attempt == 1:
                    break
                if res.status_code in (301, 302, 307, 308) and not redirected:
                    original = urlsplit(url)
                    destination = urlsplit(
                        urljoin(url, res.headers.get("Location", ""))
                    )
                    # Rebuild the request locally. Only a trailing slash may change.
                    if (
                        destination.scheme == "https"
                        and destination.netloc == original.netloc
                        and destination.path == original.path + "/"
                        and not destination.fragment
                        and destination.query in ("", urlsplit(res.url).query)
                    ):
                        redirected = True
                        url += "/"
                        continue
                break
        except requests.exceptions.RetryError:
            raise ValueError("Store asked for a longer wait. Retry later.") from None
        except requests.RequestException as e:
            raise ValueError(
                "Store connection failed. Verify store before retry. "
                + type(e).__name__
            ) from None
        ctype = str(res.headers.get("Content-Type", "")).split(";")[0].lower()
        if not 200 <= res.status_code < 300 or ctype == "text/html":
            from datetime import datetime, timezone

            stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
            rid = str(res.headers.get("x-hcdn-request-id", ""))
            rid = rid if re.fullmatch(r"[A-Za-z0-9_.-]{5,110}", rid) else ""
            bot = bool(
                re.search(
                    r"<title[^>]*>\s*Bot Verification\s*</title>",
                    str(res.text)[:8192],
                    re.I,
                )
            )
            try:
                reason = res.json().get("code", "")
            except Exception:
                reason = ""
            reason = (
                reason
                if isinstance(reason, str)
                and re.fullmatch(r"[a-zA-Z0-9_-]{1,65}", reason)
                else ""
            )
            tip = ""
            if res.status_code in (401, 403):
                if reason:
                    tip = (
                        "Check "
                        + (
                            "WP Application Password and user permissions"
                            if auth[0] == "WP_USER"
                            else "WooCommerce read/write key and its user's product permissions"
                        )
                        + "."
                    )
                else:
                    tip = "No REST error code. Check hosting/firewall logs, access rules and forwarding of the Authorization header."
            if 300 <= res.status_code < 400:
                tip = "Redirect stopped. Check CDN or hosting rules. No credentials forwarded."
                try:
                    dest = urlsplit(urljoin(url, res.headers.get("Location", "")))
                    if dest.hostname and re.fullmatch("[a-zA-Z0-9.-]+", dest.hostname):
                        tip += " Target host " + dest.hostname
                        tip += (
                            " · same API path"
                            if dest.path.rstrip("/") == urlsplit(url).path.rstrip("/")
                            else " · different path"
                        )
                except ValueError:
                    pass
            if bot:
                tip = "Bot Verification page received. Check CDN bot filtering with hosting support."
            elif ctype == "text/html" and not reason and res.status_code == 403:
                tip = "HTML denial instead of REST JSON. Check CDN or hosting logs."
            elif 200 <= res.status_code < 300:
                tip = "HTML instead of JSON. Check the API route and hosting rules."
            tip += " | " + stamp + " | " + verb + " " + url
            if rid:
                tip += " | x-hcdn-request-id " + rid
            raise ValueError(f"{verb} {path} HTTP {res.status_code} {reason} {tip}")
        try:
            return res.json()
        except ValueError:
            raise ValueError(
                "Expected REST JSON. Check store domain, login redirects and hosting rules."
            ) from None

    def pages(self, path, **params):
        for i in range(1, 1001):
            rows = self.request("GET", path, params=dict(params, per_page=100, page=i))
            if not isinstance(rows, list):
                raise ValueError("Unexpected store response.")
            yield from rows
            if len(rows) < 100:
                return
        raise ValueError("Page limit reached.")

    def taxonomy(self, path):
        if path not in self.cache:
            self.cache[path] = list(self.pages(path))
        return self.cache[path]

    def catalog(self):
        return self.taxonomy("products/attributes"), self.taxonomy(
            "products/categories"
        )

    def attrs(self, p):
        opts = []
        for pos, label in enumerate(p["attrs"] + list(p.get("details", {}))):
            hits = [
                a
                for a in self.taxonomy("products/attributes")
                if key(a["name"]) == key(label)
                or key(a.get("slug", "").removeprefix("pa_").replace("_", " "))
                == key(label)
            ]
            if len(hits) != 1:
                raise ValueError("Missing/ambiguous global attribute: " + label)
            aid = hits[0]["id"]
            values = [
                unescape(t["name"])
                for t in self.taxonomy(f"products/attributes/{aid}/terms")
            ]
            if label in p.get("details", {}):
                values = [x for x in values if key(x) == key(p["details"][label])]
            if not values:
                raise ValueError("No matching terms: " + label)
            opts.append(
                dict(
                    id=aid,
                    position=pos,
                    visible=True,
                    variation=label in p["attrs"],
                    options=values,
                )
            )
        return opts

    def index(self, page, photos=False):
        rows = self.request(
            "GET",
            "products",
            params={
                "page": page,
                "per_page": 100,
                "orderby": "id",
                "order": "asc",
                "status": "any",
                "_fields": "id,name,images,sku",
            },
        )

        def entry(row):
            sig = None
            pic = next(iter(row.get("images", [])), {}).get("src")
            if photos and pic:
                try:
                    sig = process(get(pic, 20000000)[0], pic)["sig"]
                except Exception:
                    pass
            state.put("index:" + self.base, str(row["id"]), [row["name"], sig])
            return bool(sig)

        with ThreadPoolExecutor(3) as pool:
            count = sum(pool.map(entry, rows))
        return len(rows), count

    def find(self, sku):
        rows = self.request("GET", "products", params={"sku": sku, "status": "any"})
        return next((r for r in rows if r.get("sku") == sku), None)

    def duplicate(self, p, exclude=0):
        t = key(p["title"])
        for r in self.pages(
            "products", search=p["title"], status="any", _fields="id,name"
        ):
            if r["id"] != exclude and key(r["name"]) == t:
                raise Duplicate("Same title on " + self.name + " #" + str(r["id"]))
        return self.index_flags(p, exclude)

    def index_flags(self, p, exclude=0):
        t = key(p["title"])
        flags = []
        for pid, (name, sig) in state.items("index:" + self.base):
            if int(pid) == exclude:
                continue
            n = key(name)
            if t == n:
                raise Duplicate(
                    "Indexed title match #" + pid + ". Refresh the index if stale."
                )
            if (
                sig
                and any(
                    similar(sig, i["sig"]) for i in p.get("photos", []) if i["enabled"]
                )
            ) or (
                abs(len(n) - len(t)) < 14 and SequenceMatcher(None, t, n).ratio() > 0.89
            ):
                flags.append("#" + pid + " " + name)
        return flags

    def media(self, pid, photo, title, n):
        file = slug(title) + "-" + photo["hash"][:12] + ".webp"
        mime = {
            "Content-Disposition": f'attachment; filename="{file}"',
            "Content-Type": "image/webp",
        }
        return self.request(
            "POST",
            "wp/v2/media",
            params={"post": pid},
            headers=mime,
            data=state.content(photo),
        )["id"]


def build(p, attrs, cats, sku):
    return {
        "type": "variable",
        "status": "draft",
        "name": p["title"],
        "sku": sku,
        "description": "<h2>" + escape(p["h2"]) + "</h2>",
        "short_description": specs_html(p["spec"]),
        "categories": [{"id": i} for i in cats],
        "attributes": attrs,
        "meta_data": [
            {"key": k, "value": v}
            for k, v in {
                "tma_source_hash": state.digest(canonical(p["url"])),
                "tma_source_url": canonical(p["url"]),
                "_yoast_wpseo_title": p["title"],
                "_yoast_wpseo_focuskw": p["title"],
            }.items()
        ],
    }


def wildcard(p, attrs, sku):
    return dict(
        sku=sku + "-V1",
        regular_price=price_text(p["price"]),
        sale_price=price_text(p["sale"]) if p.get("sale") else "",
        attributes=[
            dict(({"id": a["id"]} if a.get("id") else {"name": a["name"]}), option="")
            for a in attrs
            if a["variation"]
        ],
    )


def identifier(a):
    return a.get("id") or key(a.get("name", ""))


def verify(parent, v, body, variation):
    def check(ok, why):
        if not ok:
            raise ValueError("Verification failed: " + why)

    check(
        parent["type"] == "variable"
        and parent["sku"] == body["sku"]
        and unescape(parent["name"]) == body["name"],
        "product identity",
    )
    soup = BeautifulSoup(parent["description"], "lxml")
    check(
        len(soup.select("h2")) == 1
        and soup.get_text(" ", strip=True)
        == BeautifulSoup(body["description"], "lxml").get_text(" ", strip=True),
        "H2",
    )
    check(
        clean_line(
            BeautifulSoup(parent["short_description"], "lxml").get_text(" ", strip=True)
        )
        == clean_line(
            BeautifulSoup(body["short_description"], "lxml").get_text(" ", strip=True)
        ),
        "specifications",
    )
    check(
        [i["id"] for i in parent["images"]] == [i["id"] for i in body["images"]],
        "photo order",
    )
    if body.get("categories"):
        check(
            {c["id"] for c in parent["categories"]}
            == {c["id"] for c in body["categories"]},
            "categories",
        )

    def attr(a):
        return (identifier(a), a["variation"], set(unescape(t) for t in a["options"]))

    check(
        [attr(a) for a in sorted(parent["attributes"], key=lambda x: x["position"])]
        == [attr(a) for a in body["attributes"]],
        "attribute order or values",
    )
    check(v["sku"] == variation["sku"] and v.get("status") == "publish", "variation")
    # WooCommerce omits wildcard entries from some REST responses.
    allowed = {identifier(a) for a in variation["attributes"]}
    check(
        bool(allowed)
        and all(
            identifier(a) in allowed and a["option"] == "" for a in v["attributes"]
        ),
        "wildcard",
    )
    check(parent.get("variations") == [v["id"]], "single linked variation")
    for k in ["regular_price", "sale_price"]:
        check(Decimal(v.get(k) or 0) == Decimal(variation[k] or 0), k)
    check(v.get("stock_status") == "instock", "variation stock")


def upload(store, p, cats, publish=False, ack=False):
    validation(p)
    if not p.get("approved"):
        raise ValueError("Review and approve this product first.")
    classic = p.get("classic", False)
    if classic:
        from classic_upload import check_title, local_attributes, _upload_images
    if not classic and not cats:
        raise ValueError("Choose a product category.")
    sku = sku_for(p["url"])
    path = "products"
    with locks[int(sku[-2:], 16) % len(locks)]:
        if classic:
            check_title(store, p)
        old = store.find(sku)
        if old:
            if not any(
                m["key"] == "tma_source_hash"
                and m["value"] == state.digest(canonical(p["url"]))
                for m in old["meta_data"]
            ):
                raise Duplicate("SKU belongs to a different product.")
            if old["status"] != "draft":
                raise Duplicate(
                    "Already exists #" + str(old["id"]) + " (" + old["status"] + ")"
                )
            if old["type"] != "variable":
                raise ValueError("Draft type changed. Review in WooCommerce.")
        flags = (store.index_flags if classic else store.duplicate)(
            p, old["id"] if old else 0
        )
        if flags and not ack:
            raise ValueError("Possible duplicate: " + ", ".join(flags[:4]))
        attrs = local_attributes(p) if classic else store.attrs(p)
        body = build(p, attrs, cats, sku)
        variation = wildcard(p, attrs, sku)
        if classic:
            if not cats:
                body.pop("categories")
            body["images"] = _upload_images(store, p, old)
            body["meta_data"].append(
                {
                    "key": "_yoast_wpseo_metadesc",
                    "value": (" ".join([p["title"], *p["spec"].splitlines()]))[:155],
                }
            )
        is_new = not old
        if is_new:
            old = store.request("POST", path, json=body)
        pid = old["id"]
        route = f"products/{pid}"
        vp = route + "/variations"

        def current():
            vs = store.request("GET", vp, params={"status": "any", "per_page": 2})
            if len(vs) > 1 or vs and vs[0]["sku"] != variation["sku"]:
                raise ValueError("Draft variation changed. Review manually.")
            return vs

        vs = [] if classic and is_new and old.get("variations") == [] else current()
        if not classic:
            photos = [i for i in p["photos"] if i["enabled"]]
            photos.sort(key=lambda i: i["angle"] != "Front")
            known = (
                []
                if is_new
                else list(store.pages("wp/v2/media", parent=pid, media_type="image"))
            )

            def send(pair):
                n, photo = pair
                mid = next(
                    (m["id"] for m in known if photo["hash"][:12] in m["source_url"]),
                    None,
                )
                if not mid:
                    mid = store.media(pid, photo, p["title"], n)
                suffix = (
                    photo["angle"]
                    if photo["angle"] != "Unspecified"
                    else "View " + str(n)
                )
                return {"id": mid, "alt": p["title"] + " — " + suffix}

            with ThreadPoolExecutor(3) as pool:
                body["images"] = list(pool.map(send, enumerate(photos, 1)))
        if not (classic and is_new):
            if store.request("GET", route)["status"] != "draft":
                raise ValueError("Draft status changed. Stopped.")
            store.request("PUT", route, json=body)
        elif old.get("status") != "draft":
            raise ValueError("Unexpected product status. Check store.")
        store.request(
            "PUT" if vs else "POST",
            vp + ("/" + str(vs[0]["id"]) if vs else ""),
            json=variation,
        )
        parent = store.request("GET", route)
        vs = current()
        if len(vs) != 1 or parent["status"] != "draft":
            raise ValueError("Draft or variation incomplete.")
        verify(parent, vs[0], body, variation)
        if publish:
            if not parent.get("price") or parent.get("stock_status") != "instock":
                raise ValueError(
                    "Draft price or stock not synchronized. Retry the draft after WooCommerce sync."
                )
            store.request("PUT", route, json={"status": "publish"})
            parent = store.request("GET", route)
            if (
                parent["status"] != "publish"
                or not parent.get("purchasable")
                or not parent.get("price")
            ):
                raise ValueError("Check published product manually #" + str(pid))
            verify(parent, current()[0], body, variation)
        return {
            "status": parent["status"],
            "id": pid,
            "link": parent["permalink"],
            "sku": sku,
            "variation": vs[0]["id"],
        }
