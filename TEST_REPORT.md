# Verification notes

16 automated tests cover text encoding, clothing rules, lining and prices, gallery filtering, more than six photos, browser JSON, imports, queue deduplication, validation and simulated WooCommerce retries. Run the suite using the README command.

Streamlit AppTest exercised admin sign-in, all six work areas and a populated Review item with a photo. Changing 109 to 119 persisted in the queue.

## Saved product samples

| Source | Gallery candidates | Check |
| --- | ---: | --- |
| Prime Jackets Michael Bublé | 4 | Accents, heading and Viscose Lining |
| Jiacca Gap x Jyt | 4 | Denim and Rib Knit Cuffs |
| Danezon Carhartt | 3 | Brown, Pullover Closure and Hooded Collar |
| Danezon Anthrax | 2 | Main gallery only |
| Jiacca Chris Brown | 5 | Leather and zipper |
| Wilson David Corenswet | 3 | Captured gallery markup only |
| California P Valley | 3 | Captured gallery markup including P-Logo |

These are candidate counts from saved data. They do not guarantee the current live count or successful downloads. A separate comparison of 59 saved galleries matched the reference URL sets on 58. The remaining sample included a twelfth .jpe slide absent from the reference. Reference agreement does not establish visual correctness.

Local WordPress and WooCommerce smoke testing checked a variable product with Women Size, one wildcard variation, price 109 and size matching. Full store credentials, remote media transfer and publication were not tested on the user's stores. No public deployment or production writes occurred. The browser helper passed JavaScript syntax checks. Interactive Chrome installation was not tested. Live source requests encountered DNS and HTTP access restrictions. JS-only pages, changing markup, image restrictions or a shop firewall can require manual review. No production speed benchmark was performed.

## 2.2 regression checks

The public JacketPop Arsenal page returned the product-desc H2, two gallery candidates, generic Size, Design with Print and Embroidery, and no explicit gender. The raw product page is not redistributed. A simulated WooCommerce 403 followed by a successful read was exercised in Streamlit. These checks do not verify production permissions or writes.
