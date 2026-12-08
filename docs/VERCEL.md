# Deploy StackSense on Vercel

StackSense can run on Vercel as a Flask-backed Python Function. The landing page can deploy without durable storage, but the authenticated dashboard needs persistent Postgres for production use.

## What You Need

- A Vercel project connected to this repository.
- A Postgres database from Vercel Marketplace, Neon, Supabase, or another hosted provider.
- Google OAuth credentials for the deployed domain.
- Stable secrets for sessions and encrypted API keys.

## Storage

Use Postgres for production. SQLite is only safe for local development. Vercel Functions do not provide a durable writable filesystem for application data, so user accounts, encrypted provider keys, events, and anomaly history must live in a hosted database.

StackSense reads database URLs from these environment variables, in order:

```bash
STACKSENSE_DATABASE_URL
STACKSENSE_DB_URL
DATABASE_URL
POSTGRES_URL
POSTGRES_URL_NON_POOLING
```

If none are set on Vercel, StackSense falls back to `/tmp/stacksense.db` so the app can boot for smoke tests. That file is ephemeral and should not be used for production.

## Vercel Environment Variables

Set these for Production and Preview:

```bash
STACKSENSE_DATABASE_URL="postgresql://user:password@host:5432/stacksense?sslmode=require"
STACKSENSE_SESSION_SECRET="replace-with-a-long-random-secret"
STACKSENSE_ENCRYPTION_KEY="replace-with-a-long-random-secret"
STACKSENSE_SECURE_COOKIES="true"
STACKSENSE_GOOGLE_CLIENT_ID="your-google-client-id"
STACKSENSE_GOOGLE_CLIENT_SECRET="your-google-client-secret"
STACKSENSE_GOOGLE_REDIRECT_URI="https://your-domain.vercel.app/auth/google/callback"
STACKSENSE_LOCAL_AUTH="false"
STACKSENSE_PROJECT_ID="production-project"
STACKSENSE_ENVIRONMENT="production"
```

## Google OAuth Redirects

In Google Cloud Console, add the deployed callback URL:

```text
https://your-domain.vercel.app/auth/google/callback
```

For preview deployments, either add the preview callback URL too or use a stable custom domain before turning on Google sign-in.

## Deploy

With the Vercel CLI:

```bash
vercel
vercel env add STACKSENSE_DATABASE_URL production
vercel env add STACKSENSE_SESSION_SECRET production
vercel env add STACKSENSE_ENCRYPTION_KEY production
vercel env add STACKSENSE_GOOGLE_CLIENT_ID production
vercel env add STACKSENSE_GOOGLE_CLIENT_SECRET production
vercel env add STACKSENSE_GOOGLE_REDIRECT_URI production
vercel --prod
```

The repository includes:

- `app.py`: Flask entrypoint for Vercel.
- `requirements.txt`: installs StackSense with dashboard and Postgres extras.

## Notes

- Live stats work through `/api/live/stats`.
- The browser event stream reconnects periodically on Vercel because functions have runtime limits.
- Prometheus `/metrics` is still available, but in-memory request counters are per function instance and should not be treated as durable analytics.
