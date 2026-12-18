# Product Studio 2.2 | Online

## Render with GitHub

1. ZIP extract karke andar ki files aur folders apni private GitHub repository ke root mein upload karein. GitHub par app.py, requirements.txt aur render.yaml root mein nazar aane chahiye. Real passwords kabhi commit na karein.
2. https://dashboard.render.com par New > Blueprint se repository connect karein. Blueprint render.yaml use karega. Service name agar pehle se liya gaya ho to change kar lein. APP_PASSWORD mein apna long random password daalein. Plan aur charges check karke deploy karein.
3. Render service ki Environment mein har key ko alag variable ke taur par add karein. Example names secrets.toml.example mein hain. Render par values ke gird quotes mat lagaayein. The Movie Attire ke liye THE_MOVIE_ATTIRE_STORE_URL mein https://themovieattire.com, THE_MOVIE_ATTIRE_WP_USER mein WordPress username, THE_MOVIE_ATTIRE_WP_PASS mein Application Password, THE_MOVIE_ATTIRE_CK aur THE_MOVIE_ATTIRE_CS mein WooCommerce read/write consumer key aur secret rakhein. Save aur redeploy karein. Store keys ke baghair preview kaam karta hai.
4. Service ka HTTPS URL kholein. Username admin aur password APP_PASSWORD hai. Store catalog mein connection check karein. Import > Add to queue > Start / resume > Review > Approve for upload > Uploads > Save verified drafts. WooCommerce mein pehle draft check karein. Browser tab active rakhein.
5. Render free hosting par local queue, photos aur settings restart, sleep ya redeploy par mit sakte hain. CSV, pending URLs, rules aur preview ZIPs export karein. Pehle ek URL use karein. Heavy batches ke liye Windows ya persistent server use karein. Dono editions ki history alag hai. Same product dono se aik waqt par upload na karein.

## Docker on your own server

Create a private .env file with APP_PASSWORD and each needed store variable on separate KEY=value lines. Run docker compose up -d --build in this directory. The service listens on localhost port 8501 and uses the products volume for /data. Use a private VPN or a secure HTTPS reverse proxy with WebSocket support and access restrictions for remote access. Back up the volume. Do not expose plain HTTP or share passwords. Use a single replica. The browser UI uses Streamlit as a Python library. Hosting on Streamlit Cloud is optional.

## Verification

The app passed 16 unit tests and six UI views locally. Local server root and health checks succeeded. Render deployment, Docker build, external media writes and production publication were not performed. See README.md and TEST_REPORT.md for coverage and limitations.
