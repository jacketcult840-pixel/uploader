"""One scoped gallery per product, ordered URL alternatives per photo."""

import re, hashlib, io, threading
from urllib.parse import urlsplit, urljoin, unquote
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageOps, ImageStat
from http_client import get
import config


def identity(u):
    path = unquote(urlsplit(u).path)
    return re.sub(
        r"-(?:\d{2,5}x\d{2,5}|\d{2,5}x)(?:-\d+)?(?=\.\w+$)", "", re.sub("/+", "/", path)
    )


def valid(u):
    p = urlsplit(u)
    return (
        p.scheme in ("http", "https")
        and p.hostname
        and not re.search(r"\.(?:svg|pdf|mp4|html?|js)$", p.path, re.I)
        and not re.search(
            r"(?:^|/)(?:size[-_ ]?(?:chart|guide)|payment[-_]?(?:logo|options)|logo|placeholder|spinner|loading|blank)(?:-\d+x\d+)?\.\w+$",
            p.path,
            re.I,
        )
    )


def blocked(el):
    for node in [el, *el.parents]:
        c = " ".join(node.get("class", []))
        if re.search(
            r"(?:^|\s)(?:slick-cloned|swiper-slide-duplicate|cloned|next-prev-thumbs|related|related-products|upsells|up-sells|cross-sells|recommendations|product-recommendations|size-chart|product-video|product-thumb-link)(?:$|\s)",
            c,
        ):
            return True
    return False


def groups(values, url):
    seen = {}
    for arr in values:
        good = []
        for raw in arr:
            if (
                not isinstance(raw, str)
                or not raw.strip()
                or raw.strip().startswith(("#", "data:", "javascript:"))
            ):
                continue
            u = urljoin(url, raw.strip())
            if valid(u) and urlsplit(u).path.rstrip("/") != urlsplit(url).path.rstrip(
                "/"
            ):
                good.append(u)
        if good:
            key = identity(good[0])
            seen[key] = list(dict.fromkeys(seen.get(key, []) + good))
    return list(seen.values())


def gallery(soup, url, ld):
    scopes = [
        ".wrap-detail-gallery",
        ".woocommerce-product-gallery__image",
        "figure.image-item",
        ".product-images.images",
        ".woocommerce-product-gallery__wrapper",
        ".woocommerce-product-gallery",
        ".product-gallery",
        "media-gallery",
        ".product__media-list",
        ".product-media-gallery",
        ".product-image-gallery",
        ".product-gallery-slider",
        ".product-single__photos",
        ".product__media-wrapper",
        ".productView-images",
        "#product-gallery",
        "#productImageGallery",
        ".product-info .thumbnails",
        "div.product .images",
    ]
    for sel in scopes:
        roots = soup.select(sel)
        if sel == ".woocommerce-product-gallery__image" and any(
            i.name == "a" for i in roots
        ):
            roots = soup.select(
                "a.woocommerce-product-gallery__image, a.woocommerce-additional-image"
            )
        values = []
        for root in roots:
            if blocked(root):
                continue
            if root.name == "a" and root.get("href") and not root.find("img"):
                values.append([root["href"]])
            for el in root.select("a[href],img"):
                if blocked(el):
                    continue
                if el.name == "a":
                    if el.find("img"):
                        continue
                    href = el.get("href", "")
                    if re.search(
                        r"\.(?:jpg|jpeg|jpe|webp|avif|png)(?:\?|$)", href, re.I
                    ):
                        values.append([href])
                    continue
                a = el.find_parent("a")
                href = a.get("href", "") if a else ""
                arr = []
                if re.search(r"\.(?:jpg|jpeg|jpe|webp|avif|png)(?:\?|$)", href, re.I):
                    arr.append(href)
                arr.extend(
                    el.get(k)
                    for k in ["data-large_image", "data-zoom-image", "data-original"]
                )
                sizes = []
                for k in ("data-srcset", "srcset", "data-lazy-srcset"):
                    for item in el.get(k, "").split(","):
                        m = re.fullmatch(r"\s*(\S+)\s+(\d+)w\s*", item)
                        if m:
                            sizes.append((int(m[2]), m[1]))
                arr.extend(v for _, v in sorted(sizes, reverse=True))
                arr.extend(el.get(k) for k in ("data-src", "data-lazy-src", "src"))
                if "woocommerce-main-image" in el.get("class", []):
                    values.insert(0, arr)
                else:
                    values.append(arr)
        result = groups(values, url)
        if result:
            # Only one identity for a main file and its lazy-loaded thumbnail.
            return result, sel
    raw = ld.get("image", [])
    if not isinstance(raw, list):
        raw = [raw]
    result = groups(
        [
            [i.get("url") or i.get("contentUrl")] if isinstance(i, dict) else [i]
            for i in raw
        ],
        url,
    )
    if result:
        return result, "Product schema"
    return groups(
        [[i.get("content")] for i in soup.select('meta[property="og:image"]')], url
    ), "Cover only"


def signature(im):
    small = im.resize((9, 8)).convert("L")
    px = list(small.tobytes())
    h = sum(
        1 << (y * 8 + x)
        for y in range(8)
        for x in range(8)
        if px[y * 9 + x] > px[y * 9 + x + 1]
    )
    return [h, *map(int, ImageStat.Stat(im.resize((16, 16))).mean[:3])]


def similar(a, b):
    return (int(a[0]) ^ int(b[0])).bit_count() <= 4 and max(
        abs(x - y) for x, y in zip(a[1:], b[1:])
    ) < 18


slots = threading.BoundedSemaphore(3)


def process(data, src):
    with slots, Image.open(io.BytesIO(data)) as im:
        if im.width * im.height > 24000000:
            raise ValueError("Image above 24 MP")
        if min(im.size) < 100:
            raise ValueError("Thumbnail below 100 px")
        im = ImageOps.exif_transpose(im)
        original = im.size
        im.thumbnail((config.IMAGE_SIZE, config.IMAGE_SIZE), Image.Resampling.LANCZOS)
        rgba = im.convert("RGBA")
        rgb = Image.new("RGB", im.size, "white")
        rgb.paste(rgba, mask=rgba.getchannel("A"))
        sig = signature(rgb)
        out = (
            ImageOps.pad(rgb, (config.IMAGE_SIZE, config.IMAGE_SIZE), color="white")
            if max(im.size) == config.IMAGE_SIZE
            else ImageOps.pad(rgb, (max(im.size),) * 2, color="white")
        )
        buf = io.BytesIO()
        out.save(buf, "WEBP", quality=config.IMAGE_QUALITY, method=4)
        b = buf.getvalue()
        return {
            "src": src,
            "bytes": b,
            "hash": hashlib.sha256(b).hexdigest(),
            "sig": sig,
            "size": original,
            "enabled": True,
            "angle": "Unspecified",
        }


def one(arr):
    error = "No usable image"
    for u in arr[:5]:
        try:
            data, _, mime = get(u, 20000000)
            if "html" in mime:
                raise ValueError("Page returned instead of image")
            return process(data, u)
        except Exception as e:
            error = str(e)[:110]
    return {"error": error}


def prepare(arrays, limit=0):
    photos = []
    notes = []
    seen = set()
    with ThreadPoolExecutor(3) as pool:
        for start in range(0, min(len(arrays), 60), 3):
            for i, item in enumerate(
                pool.map(one, arrays[start : start + 3]), start + 1
            ):
                if "error" in item:
                    notes.append(f"Photo {i} unavailable. " + item["error"])
                    continue
                if item["hash"] in seen:
                    notes.append(f"Photo {i} repeated exactly. Removed.")
                    continue
                seen.add(item["hash"])
                if min(item["size"]) < 400:
                    notes.append(f"Photo {i} below 400 px. Inspect resolution.")
                for j, prev in enumerate(photos, 1):
                    if similar(prev["sig"], item["sig"]):
                        notes.append(
                            f"Photo {i} resembles retained photo {j}. Compare before approval."
                        )
                        break
                photos.append(item)
                if limit and len(photos) >= limit:
                    return photos, notes
    if len(arrays) > 60:
        notes.append("Above 60 gallery entries. Check manually.")
    return photos, notes
