"""Public-source reads only. Store credentials are never sent here."""

from urllib.parse import urlsplit, urljoin, urlunsplit, parse_qsl, urlencode
import ipaddress, socket, time, threading
import requests

local = threading.local()


def public(url):
    p = urlsplit(url)
    if (
        p.scheme not in ("https", "http")
        or not p.hostname
        or p.username is not None
        or p.port not in (None, 80, 443)
        or "\\" in url
    ):
        raise ValueError("Enter a public product URL.")
    for rec in socket.getaddrinfo(p.hostname, p.port or 443, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(rec[4][0])
        if not ip.is_global or ip.is_multicast:
            raise ValueError("Only public web addresses are allowed.")
    return url


def canonical(url):
    p = urlsplit(url.strip())
    args = [
        (k, v)
        for k, v in parse_qsl(p.query)
        if not k.lower().startswith(("utm_", "fbclid", "gclid", "variant", "ref_"))
    ]
    return urlunsplit(
        (p.scheme, p.netloc.lower(), p.path.rstrip("/"), urlencode(sorted(args)), "")
    )


def get(url, limit=7_000_000):
    if not hasattr(local, "s"):
        local.s = requests.Session()
        local.s.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (compatible; ProductGallery/2.0)",
                "Accept-Language": "en-US,en;q=0.9",
            }
        )
    for attempt in range(5):
        with local.s.get(
            public(url), stream=True, timeout=(10, 28), allow_redirects=False
        ) as r:
            if r.is_redirect:
                url = urljoin(url, r.headers["Location"])
                continue
            if r.status_code in (502, 503, 504, 520) and attempt == 0:
                time.sleep(0.6)
                continue
            if r.status_code != 200:
                raise ValueError(
                    f"Source HTTP {r.status_code}. Use a saved product page or manual entry."
                )
            data = bytearray()
            for chunk in r.iter_content(65536):
                data.extend(chunk)
                if len(data) > limit:
                    raise ValueError("File too large.")
            return bytes(data), r.url, r.headers.get("Content-Type", "")
    raise ValueError("Redirect limit reached.")
