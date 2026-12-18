# Product Studio 2.0

Start with SETUP_FIRST.md. This Streamlit app prepares products from individual or batched WooCommerce and Shopify URLs, saved pages or manual input. No AI subscription, model download or text-generation service is used. Store writes require authorized WordPress and WooCommerce REST access.

## Workflow and boundaries

- Import prepares up to two products together. Downloads and media transfers use bounded workers. A prepared product can go to multiple stores. Pause takes effect between batches. Store uploads run one product at a time.
- Only one gallery source is used per page. Full images take priority over resized copies. Exact duplicates are filtered and close matches need visual review. A cover-only fallback may be incomplete. Default MAX_IMAGES 0 allows up to 60 candidates. The app processes images as square WebP. Use only images you have permission to reuse.
- H1 supplies the name. Description contains one H2. If the heading is missing the title is suggested for review. Supplier paragraphs are excluded. Check the original and normalized specifications side by side. Missing facts and spelling outside the dictionary may require edits. Inner fabric is preserved when recognized.
- Rules has editable replacements and suggested prices. Check the included amounts in your store currency before approving. Prices are numeric. Decimal display is controlled by the shop. No currency conversion.
- Selected global attributes use all store terms in the selected attribute order. Check terms on each store first. Store themes may change the final display. A new variable product uses one Any variation for the same price across selections. Separate jacket and trouser prices require the full store editor. This app does not bulk-edit existing live products or install a WordPress Quick Edit panel.
- Duplicate checks use stable source SKUs and title checks. Store catalog indexing adds similarity checks for scanned pages. Scan subsequent pages to extend coverage. Similarity is approximate. Products imported by other tools may have different SKUs. Review flagged items before proceeding.
- Draft retries can update the matching tool-created draft. Check interrupted uploads in WooCommerce before retrying. Media may remain after failure. Store writes across several shops are independent. Inspect each result. Stop the queue before editing a draft manually.
- Accounts use separate queues. Optional staff roles are reviewer for preparation and publisher for uploads. Restrict stores using their exact display names. Only grant access to trusted users. Use private hosting with outbound access limited to trusted public sites.
- Local SQLite and processed photos use .state by default. Set the UPLOADER_DATA environment variable to a persistent directory for durable local storage. Use one instance. On temporary hosting export reports, unfinished URLs, rules and preview ZIPs regularly. Restoring URLs fetches them again and does not restore edits. Clean up local storage only after backups.

## Optional browser fallback

In Chrome open chrome://extensions, enable Developer mode and Load unpacked using browser-helper. Open the permitted product page, let its gallery load, scroll through it, open the extension and choose Save product preview. Import the downloaded JSON under Import. This user-triggered helper reads the active tab. Browser restrictions can prevent canvas access to photos from other domains. Review the result and add missing photos manually. It does not solve access challenges.

## Local run with Python 3.12

Create a private .streamlit/secrets.toml from the example and fill APP_PASSWORD. Use a virtual environment.

    python -m pip install -r requirements.txt
    python -m unittest discover -s tests -v
    python -m streamlit run app.py

Keep real credentials, .state and downloaded product data out of Git. See TEST_REPORT.md for coverage.
