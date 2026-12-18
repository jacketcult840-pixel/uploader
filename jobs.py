import csv, io, json
import state
from wordpress_uploader import Store, Duplicate, upload, sku_for
from pipeline import prepare_product
from http_client import canonical


def enqueue(user, urls, mode, targets, limit, minimum, recheck=False, classic=True):
    count = 0
    for u in dict.fromkeys(urls):
        if not u.strip():
            continue
        url = canonical(u)
        if not url.startswith(("https://", "http://")):
            raise ValueError("Supply one complete http(s) URL per line.")
        k = state.digest(url)
        old = state.get("queue:" + user, k)
        if old and not recheck:
            continue
        job = dict(
            key=k,
            url=url,
            input=u.strip(),
            mode=mode,
            classic=classic,
            targets=targets,
            status="Queued",
            limit=limit,
            minimum=minimum,
            results={},
            photos=[],
            approved=False,
        )
        state.save_item(user, job)
        count += 1
    return count


def load_job(actor, j, rules, prices, saved=None):
    j["error"] = ""
    j["approved"] = False
    try:
        j["targets_checked"] = {}
        records = {}
        stores = {}
        for name in [] if j.get("classic", True) else j["targets"]:
            try:
                stores[name] = Store(name)
                old = stores[name].find(sku_for(j["input"]))
                records[name] = old
                if old and old["status"] != "draft":
                    j["targets_checked"][name] = "Existing SKU #" + str(old["id"])
            except Exception as e:
                j["targets_checked"][name] = "Check connection: " + str(e)[:500]

        def check(title):
            for name in [] if j.get("classic", True) else j["targets"]:
                if name in j["targets_checked"]:
                    continue
                try:
                    s = stores[name]
                    old = records.get(name)
                    s.duplicate({"title": title}, old["id"] if old else 0)
                except Duplicate as e:
                    j["targets_checked"][name] = str(e)
                except Exception as e:
                    j["targets_checked"][name] = "Check connection: " + str(e)[:500]
            if (
                not j.get("classic", True)
                and j["targets"]
                and all(
                    j["targets_checked"]
                    .get(n, "")
                    .startswith(("Existing SKU", "Same title", "Indexed title"))
                    for n in j["targets"]
                )
            ):
                raise Duplicate("All selected stores already have this SKU or title.")

        p = prepare_product(
            j["input"], j["mode"], rules, prices, j["limit"], saved, check
        )
        j.update(p)
        for k, v in j["targets_checked"].items():
            j["notes"].append(k + " · " + v)
        j["status"] = "Review" if j["photos"] else "Needs photos"
        j["cats"] = {}
        j["details"] = {}
        j["sale"] = ""
    except Duplicate as e:
        j.update(status="Skipped", error=str(e))
    except Exception as e:
        j.update(status="Failed", error=str(e)[:300])
    state.save_item(actor, j)
    state.event(actor, "", j["input"], j["status"], j.get("error", ""))
    return j


def send_job(actor, j, publish=False, retry=False):
    for target in j["targets"]:
        result = j["results"].get(target, {})
        if result.get("status") == "publish" or (
            retry and result.get("status") != "error"
        ):
            continue
        try:
            if not j.get("approved"):
                raise ValueError("Review edits first.")
            result = upload(
                Store(target),
                j,
                j["cats"].get(target, []),
                publish,
                j.get("ack", False),
            )
        except Duplicate as e:
            result = {"status": "skipped", "message": str(e)}
        except Exception as e:
            result = {"status": "error", "message": str(e)[:300]}
        j["results"][target] = result
        state.event(actor, target, j["url"], result["status"], json.dumps(result))
        state.save_item(actor, j)
    statuses = {x["status"] for x in j["results"].values()}
    j["status"] = (
        "Upload failed"
        if "error" in statuses
        else "Draft"
        if "draft" in statuses
        else "Published"
        if "publish" in statuses
        else "Skipped"
    )
    state.save_item(actor, j)


def report(jobs):
    f = io.StringIO()
    w = csv.writer(f)
    w.writerow(
        [
            "Source",
            "Title",
            "Store",
            "Stage",
            "Images",
            "Price",
            "Sale",
            "SKU",
            "Product ID",
            "Variation ID",
            "Product URL",
            "Notes",
        ]
    )
    for j in jobs:
        for n in j["targets"] or ["Preview"]:
            r = j["results"].get(n, {})
            values = [
                j["input"],
                j.get("title", ""),
                n,
                r.get("status", j["status"]),
                sum(x["enabled"] for x in j["photos"]),
                j.get("price", ""),
                j.get("sale", ""),
                r.get("sku", ""),
                r.get("id", ""),
                r.get("variation", ""),
                r.get("link", ""),
                r.get("message") or j.get("error") or " / ".join(j.get("notes", [])),
            ]
            w.writerow(
                [
                    "'" + v
                    if isinstance(v, str)
                    and v.lstrip().startswith(("=", "+", "-", "@"))
                    else v
                    for v in values
                ]
            )
    return f.getvalue().encode("utf-8-sig")
