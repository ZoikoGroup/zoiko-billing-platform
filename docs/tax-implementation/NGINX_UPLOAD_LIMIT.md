**For:** the person with SSH access to the production VM (same audience as the host nginx patch).

# Upload size: allow tax evidence files up to 25 MB

**Symptom (2026-12-24):** Tax Control Center → Source register → Capture
evidence with a 2.3 MB PDF failed with "Couldn't reach the server".
**Cause:** nginx refuses any request body over `client_max_body_size`, and its
default is **1 MB**. The repo's Docker config (`frontend/nginx.conf`) already
sets `client_max_body_size 25m;` on `/api/`, but the production host config is
not in the repo. A 413 from nginx while the browser is still uploading often
reaches the browser as a dropped connection, hence "Couldn't reach the server".
The API's own limit is 25 MB (anything over gets a clear 413
"File too large (max 25 MB).").

**Change (server admin, on the VM):** in the `server` block for
`app.zoikobilling.com` (the `listen 443` one, found with `sudo nginx -T | grep -n server_name`), inside
`location /api/ { ... }` (or at `server` level if there is no such block), add
or raise:

```nginx
    client_max_body_size 26m;   # 25 MB evidence uploads plus multipart overhead
```

If a long upload on a slow link is cut off, also check that
`proxy_read_timeout` / `proxy_send_timeout` / `client_body_timeout` are at
least 120s in the same block.

Back up the site file first (`sudo cp -a <SITE_CONF> <SITE_CONF>.bak-$(date +%Y%m%d-%H%M%S)`), then `sudo nginx -t && sudo systemctl reload nginx`.
Check: upload a 2-5 MB PDF as evidence on a test source; it should succeed,
and a 30 MB file should show "File too large (max 25 MB)." in the form.
