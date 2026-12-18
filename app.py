"""Streamlit entry point for the product workbench."""

import streamlit as st

st.set_page_config(page_title="Product Studio | TMA", page_icon="🧥", layout="wide")
import json, hmac, time, io, zipfile
from concurrent.futures import ThreadPoolExecutor
import config, state, jobs
from classic_upload import OPTIONS, local_attributes, category_ids, check_title
from pipeline import attributes
from gallery import process
from spec_rules import normalize, defaults, PRICES, price
from wordpress_uploader import health, signature, Store, category_guess, validation
from http_client import canonical


def account():
    password = config._get_secret("APP_PASSWORD")
    users = {}
    if password:
        users["admin"] = {
            "password": password,
            "role": "admin",
            "stores": list(config.STORES),
        }
    try:
        for n, v in st.secrets.get("users", {}).items():
            if n != "admin" and v.get("password"):
                users[n] = dict(v)
    except Exception:
        pass
    if not users:
        st.title("Product Studio")
        st.info(
            "Setup mode · Add APP_PASSWORD in Streamlit Secrets to enable URL processing. No AI key is needed."
        )
        st.code('APP_PASSWORD = "replace-with-a-private-password"')
        st.write(
            "Open SETUP_FIRST.md for the optional WooCommerce connection. You can test the text rules below."
        )
        demo = st.text_area(
            "Test supplier specifications",
            "Material: Denin\nCollar: Rib Knitted Collar\nCuffs: Ribbed Cuffs\nColor: Blue",
        )
        txt, notes = normalize(demo)
        st.code(txt)
        st.write("Suggested price", price(txt) or "Review")
        st.stop()
    if st.session_state.get("actor") not in users:
        st.title("Product Studio")
        with st.form("auth", clear_on_submit=True):
            user = st.text_input("User", value="admin")
            pw = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", type="primary"):
                if (
                    user in users
                    and pw
                    and hmac.compare_digest(
                        pw.encode(), str(users[user]["password"]).encode()
                    )
                ):
                    st.session_state.actor = user
                    st.rerun()
                time.sleep(1)
                st.error("Invalid login.")
        st.stop()
    user = st.session_state.actor
    return user, users[user]


user, profile = account()
admin = profile.get("role") == "admin"
can_write = profile.get("role") in ("admin", "publisher")
allowed = [n for n in profile.get("stores", []) if n in config.STORES]
connected = [
    n for n in allowed if not config.missing_store_credentials(config.STORES[n])
]
bucket = "queue:" + user


def save(j):
    state.save_item(user, j)


def flash(message):
    st.session_state.message = message
    st.rerun()


def current():
    return [v for _, v in state.items(bucket)]


def safe_targets(j):
    return all(t in connected for t in j["targets"])


def refresh(j):
    j["version"] = j.get("version", 0) + 1
    save(j)
    st.rerun()


def reset(j):
    j.update(approved=False, status="Review", ack=False)
    j["results"] = {
        n: r for n, r in j.get("results", {}).items() if r["status"] == "publish"
    }


rules = state.get("settings", "rules", defaults())
prices = state.get("settings", "prices", PRICES)
st.sidebar.title("Product Studio")
st.sidebar.caption("VERSION 2.4   /   " + user)
page = st.sidebar.radio(
    "Workspace",
    ["Import", "Review", "Uploads", "Rules", "Store catalog", "Activity"],
    label_visibility="collapsed",
)
st.sidebar.divider()
st.sidebar.caption("Store access · last result")
status_box = st.sidebar.empty()


def redraw():
    with status_box.container():
        for n in allowed:
            label = health(n) if n in connected else "Not configured"
            st.caption(n + " · " + label)


redraw()
st.sidebar.caption("Classic uses local options. Store connection checks are optional.")
if not connected:
    st.sidebar.info("Preview mode. Add store keys in Secrets to upload.")
if st.sidebar.button("Sign out"):
    st.session_state.clear()
    st.rerun()
if st.session_state.get("message"):
    st.success(st.session_state.pop("message"))
alljobs = current()


def summary():
    cols = st.columns(5)
    for col, (label, stages) in zip(
        cols,
        [
            ("Queued", ["Queued"]),
            ("Review", ["Review", "Needs photos"]),
            ("Approved", ["Approved"]),
            ("Draft / live", ["Draft", "Published"]),
            ("Failed", ["Failed", "Upload failed"]),
        ],
    ):
        col.metric(label, sum(j["status"] in stages for j in alljobs))


def history_csv():
    if alljobs:
        st.download_button(
            "Download results CSV",
            jobs.report(alljobs),
            "product-results.csv",
            "text/csv",
        )


def stage_label(j):
    return (
        j["status"] + "  ·  " + (j.get("title") or j["input"]) + "  ·  " + j["key"][:5]
    )


def manual_job(url):
    k = state.digest(url)
    return dict(
        key=k,
        input=url,
        url=url,
        title="",
        h2="",
        spec="",
        raw="",
        gender="Review",
        attrs=[],
        photos=[],
        price="",
        sale="",
        minimum=1,
        limit=0,
        method="Manual",
        targets=[],
        cats={},
        details={},
        results={},
        notes=[],
        status="Review",
        approved=False,
        mode="Auto",
    )


if page == "Import":
    st.title("Import products")
    st.caption(
        "Paste one product URL per line. A single source is prepared once for all selected stores."
    )
    summary()
    with st.form("queue"):
        urls = st.text_area(
            "Product URLs",
            height=112,
            placeholder="https://example.com/product/denim-jacket/",
        )
        c1, c2 = st.columns([1, 2])
        mode = c1.selectbox("Source", ["Auto", "WordPress", "Shopify"])
        targets = c2.multiselect("Target stores", connected, default=[])
        c1, c2, c3 = st.columns(3)
        classic_import = st.checkbox(
            "Classic · check duplicates at upload",
            True,
            help="No store requests during import. Uncheck to use the live catalog workflow.",
        )
        limit = c1.number_input(
            "Image limit · 0 = all up to 60", 0, 60, config.MAX_IMAGES
        )
        minimum = c2.number_input("Minimum photos to approve", 1, 60, 1)
        recheck = c3.checkbox(
            "Replace existing previews",
            help="Resets edits for these URLs only. Does not change live listings.",
        )
        submitted = st.form_submit_button("Add to queue", type="primary")
    if submitted:
        try:
            if limit and minimum > limit:
                raise ValueError("Minimum exceeds image limit.")
            count = jobs.enqueue(
                user,
                urls.splitlines(),
                mode,
                targets,
                limit,
                minimum,
                recheck,
                classic_import,
            )
            flash(f"{count} new URLs queued. Press Start / resume.")
        except Exception as e:
            st.error(str(e))
    with st.expander("Import saved HTML, add a manual product or resume from a file"):
        u = st.text_input("Original product URL")
        html = st.file_uploader("Saved product page (optional)", type=["htm", "html"])
        if st.button("Create review item"):
            try:
                link = canonical(u)
                if not link.startswith(("https://", "http://")):
                    raise ValueError("Provide the product URL.")
                j = manual_job(link)
                if state.get(bucket, j["key"]):
                    raise ValueError(
                        "Open the existing item in Review. Failed items accept saved HTML too."
                    )
                if html:
                    jobs.load_job(user, j, rules, prices, html.getvalue())
                else:
                    save(j)
                flash("Open Review to edit this item.")
            except Exception as e:
                st.error(str(e))
        backup = st.file_uploader("Restore a queue of source URLs", type=["txt"])
        if backup and st.button("Restore pending URLs"):
            try:
                flash(
                    str(
                        jobs.enqueue(
                            user,
                            backup.getvalue().decode().splitlines(),
                            mode,
                            targets,
                            limit,
                            minimum,
                        )
                    )
                    + " queued."
                )
            except Exception as e:
                st.error(str(e))
    with st.expander("Import browser preview · for dynamic galleries"):
        st.caption(
            "Use the optional browser-helper on a public product page. Upload its downloaded JSON here. This replaces the local preview for the same URL."
        )
        browser_files = st.file_uploader(
            "Browser previews", type=["json"], accept_multiple_files=True
        )
        if st.button("Import browser previews"):
            from pipeline import capture_import

            ok = 0
            for file in browser_files:
                try:
                    item = capture_import(file.getvalue(), rules, prices)
                    j = manual_job(item["url"])
                    j.update(item)
                    save(j)
                    state.event(user, "", j["url"], "Browser import")
                    ok += 1
                except Exception as e:
                    st.error(file.name + " · " + str(e)[:150])
            if ok:
                st.success(f"{ok} preview(s) ready. Open Review.")
    cols = st.columns(4)
    if cols[0].button("Start / resume", type="primary"):
        st.session_state.running = True
    if cols[1].button("Pause"):
        st.session_state.running = False
    if cols[2].button("Retry failed sources"):
        for j in alljobs:
            if j["status"] in ("Failed", "Needs photos"):
                j["status"] = "Queued"
                save(j)
        st.session_state.running = True
        st.rerun()
    if cols[3].button("Stop pending"):
        st.session_state.running = False
        for j in alljobs:
            if j["status"] == "Queued":
                j["status"] = "Stopped"
                save(j)
        st.rerun()
    if any(j["status"] == "Stopped" for j in alljobs) and st.button(
        "Return stopped items to queue"
    ):
        for j in alljobs:
            if j["status"] == "Stopped":
                j["status"] = "Queued"
                save(j)
        st.rerun()
    pending = [j for j in reversed(alljobs) if j["status"] == "Queued"]
    if alljobs:
        st.progress(
            1 - len(pending) / len(alljobs),
            text=f"{len(pending)} queued · pause or stop takes effect between batches",
        )
        st.dataframe(
            [
                {
                    "Stage": j["status"],
                    "Product": j.get("title", ""),
                    "Images": len(j["photos"]),
                    "Price": j.get("price", ""),
                    "Message": j.get("error", ""),
                    "Source": j["input"],
                }
                for j in alljobs
            ],
            width="stretch",
            hide_index=True,
        )
        history_csv()
        st.download_button(
            "Save unfinished URLs",
            "\n".join(
                j["input"]
                for j in alljobs
                if j["status"] not in ["Published", "Skipped"]
            ),
            "pending.txt",
        )
    if st.session_state.get("running"):
        if not pending:
            st.session_state.running = False
        else:
            with st.status("Reading up to two products in parallel…"):
                with ThreadPoolExecutor(2) as pool:
                    tasks = []
                    for j in pending[:2]:
                        j["targets"] = [n for n in j["targets"] if n in connected]
                        tasks.append(pool.submit(jobs.load_job, user, j, rules, prices))
                    for f in tasks:
                        f.result()
            st.rerun()

elif page == "Review":
    st.title("Review products")
    if not alljobs:
        st.info("Add a product in Import first.")
        st.stop()
    stage = st.selectbox(
        "Filter by stage", ["All"] + sorted(set(j["status"] for j in alljobs))
    )
    choices = {
        stage_label(j): j for j in alljobs if stage == "All" or j["status"] == stage
    }
    j = choices[st.selectbox("Product", list(choices))]
    key = j["key"][:12] + str(j.get("version", 0))
    st.link_button("Open source page", j["input"])
    if j.get("error"):
        st.warning(j["error"])
    with st.expander("Retry from saved HTML or URL"):
        saved = st.file_uploader("Saved HTML", type=["htm", "html"], key=key + "html")
        if st.button("Replace preview and edits", key=key + "retry"):
            j["targets"] = [n for n in j["targets"] if n in connected]
            jobs.load_job(user, j, rules, prices, saved.getvalue() if saved else None)
            refresh(j)
        if not j.get("title") and st.button("Enter product manually"):
            j = manual_job(j["input"])
            refresh(j)
    if "title" not in j:
        st.stop()
    for note in j.get("notes", []):
        store_name = note.split(" · ")[0]
        if (
            "Check connection:" in note
            and store_name in connected
            and health(store_name) == "Read access verified"
        ):
            continue
        st.warning(note)
    col1, col2 = st.columns([1, 1.3])
    with col1:
        st.subheader("Source")
        st.caption(j["method"])
        st.code(
            j["raw"] or "No specifications detected", language=None, wrap_lines=True
        )
        if st.button("Apply current dictionary and prices", key=key + "normalize"):
            j["spec"], j["notes"] = normalize(j["raw"], rules)
            j["price"] = price(j["spec"], prices)
            reset(j)
            refresh(j)
    with col2:
        title = st.text_input("Title · H1", j["title"], key=key + "title")
        h2 = st.text_input("Description · H2 only", j["h2"], key=key + "h2")
        specs = st.text_area(
            "Short description · specifications",
            j["spec"],
            height=200,
            key=key + "spec",
        )
        suggestion = price(specs, prices)
        st.caption(
            "Suggested regular price: " + (suggestion or "Manual review required")
        )
        a, b = st.columns(2)
        money = a.text_input("Regular price", j["price"], key=key + "reg")
        sale = b.text_input(
            "Sale price (optional)", j.get("sale", ""), key=key + "sale"
        )
        opts = ["Review", "Women", "Men", "Unisex", "Unspecified"]
        gender = st.selectbox(
            "Gender", opts, index=opts.index(j["gender"]), key=key + "g"
        )
        if gender == "Unspecified":
            st.caption(
                "No explicit gender. Generic size only by default. Select Men, Women or Unisex to change this."
            )
    st.subheader("Gallery")
    st.caption(
        "Check photo identity, resolution, order, watermarks and usage rights. Uncheck unwanted photos. A photo tagged Front becomes the cover."
    )
    extra = st.file_uploader(
        "Add your own photos",
        type=["jpg", "jpeg", "webp", "png", "avif"],
        accept_multiple_files=True,
        key=key + "extra",
    )
    if extra and st.button("Add selected photos"):
        try:
            for f in extra:
                i = process(f.getvalue(), f.name)
                if not any(i["hash"] == x["hash"] for x in j["photos"]):
                    j["photos"].append(i)
            reset(j)
            refresh(j)
        except Exception as e:
            st.error(str(e))
    imgs = []
    angles = ["Unspecified", "Front", "Back", "Side", "Detail", "Model"]
    for n, pic in enumerate(j["photos"]):
        if n % 4 == 0:
            cols = st.columns(4)
        with cols[n % 4]:
            try:
                from PIL import Image

                payload = state.content(pic)
                with Image.open(io.BytesIO(payload)) as encoded:
                    output_size = encoded.size
                st.image(payload, width="stretch")
            except OSError:
                st.error("File unavailable. Reimport.")
                st.stop()
            st.caption("Original · " + " × ".join(map(str, pic["size"])))
            st.caption("Upload · " + " × ".join(map(str, output_size)) + " WebP")
            if output_size != (config.IMAGE_SIZE, config.IMAGE_SIZE):
                st.warning("Older preview. Reimport the source to apply the new size.")
            pk = key + str(n)
            enabled = st.checkbox("Include", pic["enabled"], key=pk + "enabled")
            pos = st.number_input("Position", 1, 100, n + 1, key=pk + "pos")
            angle = st.selectbox(
                "Angle", angles, index=angles.index(pic["angle"]), key=pk + "angle"
            )
            imgs.append((pos, dict(pic, enabled=enabled, angle=angle)))
    photos = [i for _, i in sorted(imgs, key=lambda v: v[0])]
    targets = st.multiselect(
        "Target stores",
        connected,
        default=[n for n in j["targets"] if n in connected],
        key=key + "targets",
    )
    flow = st.selectbox(
        "Upload method",
        ["Classic", "Live catalog"],
        index=0 if j.get("classic", True) else 1,
        key=key + "flow",
    )
    classic = flow == "Classic"
    if classic:
        st.info(
            "Local product attributes · no store lookup during review. Duplicate check runs when you upload. Use Live catalog for global attributes and category menus."
        )
    cats = {}
    catalogs = []
    review_stores = {}
    issues = []
    for target in targets:
        try:
            if classic:
                raw = st.text_input(
                    target + " · category IDs (optional)",
                    value=", ".join(map(str, j["cats"].get(target, []))),
                    key=key + target + "catids",
                    help="Separate IDs with commas. Blank uses the shop default for new products and preserves existing draft categories.",
                )
                cats[target] = category_ids(raw)
                continue
            store = Store(target)

            @st.cache_data(ttl=900, show_spinner=False)
            def catalog(n, token):
                return Store(n).review_catalog()

            if health(target).startswith("Failed"):
                if not st.button(
                    "Retry connection · " + target, key=key + target + "retry"
                ):
                    raise ValueError(
                        health(target)
                        + " · Check Store catalog for details or retry here."
                    )
                catalog.clear(target, signature(target))
            tax, category = catalog(target, signature(target))
            store.cache["products/attributes"] = tax
            review_stores[target] = store
            catalogs.append([x["name"] for x in tax])
            ids = {c["id"]: c["name"] + " (#" + str(c["id"]) + ")" for c in category}
            suggested = j["cats"].get(target) or category_guess(category, title, gender)
            cats[target] = st.multiselect(
                target + " · categories",
                list(ids),
                format_func=ids.get,
                default=[c for c in suggested if c in ids],
                key=key + target + gender,
            )
        except Exception as e:
            issues.append(target + " · " + str(e))
    redraw()
    choices = [
        "Men Size",
        "Women Size",
        "Size",
        "Gender",
        "Blazer & Jacket Size",
        "Coat Size",
        "Pant Size",
        "Trouser Size",
        "Style",
        "Color",
        "Material",
    ]
    if classic:
        choices = list(OPTIONS)
    if catalogs:
        choices = list(dict.fromkeys(x for lst in catalogs for x in lst))
    start = j["attrs"] if gender == j["gender"] else attributes(gender, title)
    attrs = st.multiselect(
        "Variation attributes · choose in display order",
        choices,
        default=[x for x in start if x in choices],
        key=key + "at" + gender + flow,
    )
    st.caption(
        "One variation · "
        + " → ".join("Any " + a for a in attrs)
        + (
            ". Review the option lists below."
            if classic
            else ". Each selected attribute includes all terms."
        )
    )
    options = {}
    if classic:
        for attr in attrs:
            default = j.get("options", {}).get(attr, OPTIONS.get(attr, []))
            raw = st.text_input(
                attr + " · values in order",
                ", ".join(default),
                key=key + "values" + attr,
            )
            options[attr] = [x.strip() for x in raw.split(",") if x.strip()]
    details = {}
    for field in [] if classic else ["Material", "Color"]:
        if field in attrs:
            continue
        v = next(
            (
                x.partition(":")[2].strip()
                for x in specs.splitlines()
                if x.startswith(field + ":")
            ),
            "",
        )
        if v and st.checkbox(
            "Assign global " + field + " as a detail",
            field in j.get("details", {}),
            key=key + "dt" + field,
        ):
            details[field] = st.text_input(
                "Exact " + field + " term",
                j.get("details", {}).get(field, v),
                key=key + "term" + field,
            )
    for issue in issues:
        st.error(issue)
    ack = st.checkbox(
        "I checked any similar catalog items and this product is distinct.",
        key=key + "ack",
    )
    candidate = dict(
        j,
        title=title.strip(),
        h2=h2.strip(),
        spec=specs.strip(),
        photos=photos,
        attrs=attrs,
        gender=gender,
        price=money.strip(),
        sale=sale.strip(),
        details=details,
        targets=targets,
        cats=cats,
        classic=classic,
        options=options,
    )
    if st.button("Check selected store catalogs"):
        for n in targets:
            try:
                s = Store(n)
                if classic:
                    check_title(s, candidate)
                matches = (
                    s.index_flags(candidate) if classic else s.duplicate(candidate)
                )
                st.write(
                    n, matches[:12] or "No matching title or indexed similarity found."
                )
            except Exception as e:
                st.warning(str(e))
    c1, c2 = st.columns(2)
    if c1.button("Save edits"):
        reset(candidate)
        refresh(candidate)
    if c2.button("Approve for upload", type="primary"):
        try:
            validation(candidate)
            if issues:
                raise ValueError(
                    "Store verification failed. Open Store catalog to retry. No upload sent."
                )
            if not targets or (not classic and not all(cats.get(t) for t in targets)):
                raise ValueError(
                    "Select a connected store and category for each target."
                )
            if classic:
                local_attributes(candidate)
            else:
                for n in targets:
                    review_stores[n].attrs(candidate)
            candidate.update(approved=True, status="Approved", ack=ack, results={})
            state.event(user, "", j["input"], "Approved", title)
            refresh(candidate)
        except Exception as e:
            st.error(str(e))
    st.caption(
        "Save changes before switching products. Optional pants with separate prices require manual editing in WooCommerce."
    )
    if photos:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n, pic in enumerate(
                sorted(
                    [x for x in photos if x["enabled"]],
                    key=lambda x: x["angle"] != "Front",
                ),
                1,
            ):
                z.writestr(f"{n:02d}.webp", state.content(pic))
            z.writestr(
                "product.json",
                json.dumps(
                    {
                        k: candidate[k]
                        for k in [
                            "title",
                            "h2",
                            "spec",
                            "price",
                            "url",
                            "attrs",
                            "gender",
                        ]
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            )
        st.download_button(
            "Download preview and photos", buf.getvalue(), "product-preview.zip"
        )

elif page == "Uploads":
    st.title("Upload desk")
    summary()
    st.caption(
        "Draft first. Publish checks the same draft and its variation again. Store writes run one product at a time."
    )
    history_csv()
    for j in alljobs:
        if j.get("results"):
            with st.expander(stage_label(j), expanded=j["status"] == "Upload failed"):
                for store, r in j["results"].items():
                    st.write(store, r)
    if not can_write:
        st.info("This account can review but cannot upload.")
        st.stop()
    valid = {
        stage_label(j): j
        for j in alljobs
        if j.get("approved")
        and j["status"] in ("Approved", "Upload failed", "Draft")
        and safe_targets(j)
    }
    if not valid:
        st.info("Approve products in Review to enable store uploads.")
        st.stop()
    mode = st.radio(
        "Action",
        ["Save verified drafts", "Publish after verification"],
        horizontal=True,
    )
    live = mode.startswith("Publish")
    chosen = st.multiselect(
        "Approved products",
        list(valid),
        default=list(valid) if st.checkbox("Select all eligible") else [],
    )
    if chosen:
        st.dataframe(
            [
                {
                    "Title": valid[k]["title"],
                    "Regular": valid[k]["price"],
                    "Sale": valid[k]["sale"],
                    "Stores": ", ".join(valid[k]["targets"]),
                    "Method": "Classic" if valid[k].get("classic") else "Live catalog",
                }
                for k in chosen
            ],
            hide_index=True,
        )
    confirm = (
        st.checkbox("I confirm publication on all selected stores.") if live else True
    )
    c1, c2 = st.columns(2)
    if c1.button("Run selected", disabled=not chosen or not confirm, type="primary"):
        st.session_state.batch = ([valid[k]["key"] for k in chosen], live, False)
    if c2.button("Retry all failed uploads", disabled=not confirm):
        st.session_state.batch = (
            [j["key"] for j in valid.values() if j["status"] == "Upload failed"],
            live,
            True,
        )
    if "batch" in st.session_state:
        todo, go_live, retry = st.session_state.batch
        if st.button("Stop after current product") or not todo:
            del st.session_state.batch
            st.rerun()
        if go_live and not (confirm and live):
            st.warning("Publishing paused. Reconfirm the original action to continue.")
            st.stop()
        j = state.get(bucket, todo.pop(0))
        if j and safe_targets(j) and j.get("approved"):
            with st.spinner("Checking " + j["title"] + "…"):
                jobs.send_job(user, j, go_live, retry)
        st.rerun()

elif page == "Rules":
    st.title("Specification rules")
    st.caption(
        "Spelling corrections run before formatting and material pricing. Disable or remove any custom correction. Unknown prices need review."
    )
    if not admin:
        st.dataframe(rules)
        st.json(prices)
        st.stop()
    from spec_rules import FIELDS

    data = st.data_editor(
        rules,
        num_rows="dynamic",
        hide_index=True,
        column_config={
            "field": st.column_config.SelectboxColumn(
                options=["All", *FIELDS], required=True
            ),
            "enabled": st.column_config.CheckboxColumn(default=True),
        },
        key="dictionary" + str(st.session_state.get("epoch", 0)),
    )
    st.subheader("Material prices")
    cost = st.data_editor(
        [{"material": k, "price": float(v)} for k, v in prices.items()],
        num_rows="dynamic",
        hide_index=True,
        key="prices" + str(st.session_state.get("epoch", 0)),
    )
    st.download_button(
        "Export rules",
        json.dumps(dict(rules=rules, prices=prices), indent=2, ensure_ascii=False),
        "product-rules.json",
    )
    imported = st.file_uploader("Optional replacement rules JSON", type="json")
    if st.button("Save rules", type="primary"):
        try:
            if imported:
                settings = json.load(imported)
                data = settings["rules"]
                cost = [
                    dict(material=k, price=v) for k, v in settings["prices"].items()
                ]
            from wordpress_uploader import price_text

            clean = {
                r["material"].strip().lower(): price_text(str(r["price"])) for r in cost
            }
            if "" in clean or not clean:
                raise ValueError("Enter a material.")
            for row in data:
                if (
                    not row.get("find", "").strip()
                    or not row.get("replace", "").strip()
                    or row.get("field") not in ["All", *FIELDS]
                ):
                    raise ValueError("Fill all correction fields.")
                if len(row["find"]) > 90 or len(row["replace"]) > 90:
                    raise ValueError("Keep correction entries below 90 characters.")
            state.put("settings", "rules", data)
            state.put("settings", "prices", clean)
            st.session_state.epoch = st.session_state.get("epoch", 0) + 1
            state.event(user, "", "", "Rules saved")
            flash("Saved for new imports. Reapply manually to existing previews.")
        except Exception as e:
            st.error(str(e))
    trial = st.text_area(
        "Test saved rules",
        "Material: Denin\nPockets: Two Side Front Pocket\nInner: Viscose\nCuffs: Rib-Knitted",
    )
    text, warnings = normalize(trial, rules)
    st.code(text)
    st.write("Suggested price", price(text, prices) or "Review")
    for w in warnings:
        st.warning(w)
elif page == "Store catalog":
    st.title("Store catalog")
    if not connected:
        st.info("Add credentials to Streamlit Secrets first.")
        st.stop()
    if admin:
        if st.button(
            "Check all stores once",
            help="Read-only. Checks each configured store without downloading its terms or images.",
        ):
            from wordpress_uploader import check_store

            with (
                st.spinner("Checking store access…"),
                ThreadPoolExecutor(max_workers=2) as pool,
            ):
                st.session_state.store_report = list(pool.map(check_store, connected))
        if st.session_state.get("store_report"):
            with st.expander("Last all-store report · UTC", expanded=True):
                for row in st.session_state.store_report:
                    if row["Store"] in connected:
                        st.write(row["Store"], row["UTC"])
                        st.code(row["Result"], language=None, wrap_lines=True)
                st.download_button(
                    "Download support report",
                    json.dumps(st.session_state.store_report, indent=2),
                    "store-access.json",
                    "application/json",
                )
    name = st.selectbox("Store", connected)
    s = Store(name)
    st.caption(
        "Authentication · "
        + s.cfg.get("AUTH_MODE", "woo")
        + " · Checks products, attributes, categories and WordPress identity. No test writes."
    )
    if st.button("Check connection and refresh terms"):
        try:
            st.cache_data.clear()
            s.probe(full=True)
            at, ct = s.catalog()
            st.write(f"{len(at)} attributes · {len(ct)} categories")
            st.dataframe(
                [
                    dict(
                        ID=a["id"],
                        Attribute=a["name"],
                        Terms=len(
                            s.taxonomy("products/attributes/" + str(a["id"]) + "/terms")
                        ),
                    )
                    for a in at
                ],
                hide_index=True,
            )
        except Exception as e:
            st.error(str(e))
    redraw()
    if admin:
        st.subheader("Optional duplicate index")
        st.caption(
            "Checks similar titles and optional cover images from existing listings. Only indexed products can be compared by similarity. Exact live title and SKU checks also run during upload."
        )
        progress = state.get("scan", s.base, 1)
        st.write(
            "Next catalog page",
            progress,
            "· Indexed",
            len(state.items("index:" + s.base)),
        )
        photos = st.checkbox("Include cover images · slower")
        if st.button("Restart index from page 1"):
            state.query("DELETE FROM data WHERE bucket=?", ("index:" + s.base,))
            state.put("scan", s.base, 1)
            st.rerun()
        if st.button("Scan next page · up to 100 products"):
            try:
                n, pics = s.index(progress, photos)
                state.put("scan", s.base, progress + 1 if n == 100 else progress)
                st.success(
                    f"{n} products, {pics} cover fingerprints."
                    + (" End of catalog." if n < 100 else "")
                )
            except Exception as e:
                st.error(str(e))
elif page == "Activity":
    st.title("Activity")
    history_csv()
    rows = state.query(
        "SELECT * FROM events "
        + ("" if admin else "WHERE actor=? ")
        + "ORDER BY rowid DESC LIMIT 1000",
        () if admin else (user,),
    )
    st.dataframe(
        [
            dict(zip(["UTC", "User", "Store", "Source", "Action", "Result"], row))
            for row in rows
        ],
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "History and previews are saved on this server. Export results and pending URLs before a cloud restart."
    )
