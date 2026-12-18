"""Adapted from products-main/wordpress_uploader.py for reviewed products."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import state
from wordpress_uploader import Duplicate, key, slug

SIZES = ["XXS", "XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL"]
OPTIONS = {n: SIZES for n in ("Size", "Women Size", "Men Size")}
OPTIONS.update(
    {
        "Gender": ["Female", "Male"],
        "Blazer & Jacket Size": [
            "XXS-32",
            "XS-34",
            "S-36",
            "M-38",
            "L-40",
            "XL-42",
            "2XL-44",
            "3XL-46",
            "4XL-48",
        ],
        "Coat Size": [f"{n} Chest" for n in range(36, 53, 2)],
        "Pant Size": [f"{n} Waist" for n in range(32, 49, 2)] + ["No Pant"],
        "Trouser Size": [f"Waist {n}" for n in range(34, 49, 2)] + ["No Trouser"],
        "Style": [],
        "Color": [],
        "Material": [],
    }
)


def category_ids(text):
    if not text.strip():
        return []
    if not re.fullmatch(r"\s*[1-9]\d*(?:\s*,\s*[1-9]\d*)*\s*", text):
        raise ValueError("Enter positive category IDs separated by commas.")
    return list(dict.fromkeys(int(x) for x in text.split(",")))


def local_attributes(p):
    attrs = []
    for name in p["attrs"]:
        values = p.get("options", {}).get(name, OPTIONS.get(name, []))
        values = list(dict.fromkeys(x.strip() for x in values if x.strip()))
        if not values or any("|" in x for x in values):
            raise ValueError("Check values for " + name)
        attrs.append(
            dict(
                name=name,
                position=len(attrs),
                visible=True,
                variation=True,
                options=values,
            )
        )
    return attrs


def title_search(store, p):
    # Original first request. Check following pages if necessary.
    page = 1
    while True:
        params = {"search": p["title"], "per_page": 10}
        if page > 1:
            params["page"] = page
        rows = store.request("GET", "products", params=params)
        if not isinstance(rows, list):
            raise ValueError("Title lookup failed")
        for row in rows:
            if key(row["name"]) == key(p["title"]):
                yield row
        if len(rows) < 10:
            return
        page += 1
        if page > 100:
            raise ValueError("Too many search results. Review title.")


def check_title(store, p):
    from wordpress_uploader import sku_for

    for row in title_search(store, p):
        if row.get("sku") != sku_for(p["url"]) or row.get("status") != "draft":
            raise Duplicate("Same title on " + store.name + " #" + str(row["id"]))


def _upload_prepared_image(store, photo, title):
    filename = slug(title) + "-" + photo["hash"][:12] + ".webp"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Content-Type": "image/webp",
    }
    response = store.request(
        "POST",
        "wp/v2/media",
        headers=headers,
        data=state.content(photo),
        params={"title": title, "alt_text": title},
    )
    return int(response["id"])


def _upload_images(store, p, old):
    photos = [x for x in p["photos"] if x["enabled"]]
    photos.sort(key=lambda x: x["angle"] != "Front")
    bucket = "classic-media:" + state.digest(store.base + "|" + p["url"])

    def one(i, photo):
        ident = photo["hash"]
        mid = state.get(bucket, ident)
        if mid and old and not any(int(x["id"]) == mid for x in old.get("images", [])):
            mid = None
        if not mid:
            mid = _upload_prepared_image(store, photo, p["title"])
            state.put(bucket, ident, mid)
        return {
            "id": mid,
            "alt": p["title"]
            + " — "
            + (photo["angle"] if photo["angle"] != "Unspecified" else "View " + str(i)),
        }

    uploaded = {}
    with ThreadPoolExecutor(
        max_workers=min(3, len(photos)), thread_name_prefix="image-upload"
    ) as executor:
        futures = {
            executor.submit(one, i, photo): i for i, photo in enumerate(photos, 1)
        }
        for future in as_completed(futures):
            uploaded[futures[future]] = future.result()
    return [uploaded[i] for i in sorted(uploaded)]
