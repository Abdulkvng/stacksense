# StackSense web

The website and dashboard UI: landing page, pricing, docs, sign-in, and the signed-in
dashboard (overview, requests, insights, API keys, settings). It reads everything from the
Flask dashboard's JSON API in `stacksense/dashboard/server.py`.

## Develop

Run the API and the web app side by side:

```bash
stacksense dashboard              # Flask API on http://127.0.0.1:5001
cd web && npm install && npm run dev   # http://localhost:5173, proxies /api and /auth to Flask
```

Set `STACKSENSE_API` to point the dev server at a Flask instance on another port.

## Build

```bash
cd web && npm run build
```

When `web/dist` exists, `stacksense dashboard` serves the built app at `/`, `/login`,
`/dashboard` and every client-side route. Delete the build (or point `STACKSENSE_WEB_DIST`
at another directory) to fall back to the Jinja templates.
