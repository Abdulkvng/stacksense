const UPDATED = "December 8, 2026";

export function Privacy() {
  return (
    <main className="container legal">
      <h1>Privacy</h1>
      <p className="lead">Last updated {UPDATED}. This covers the hosted dashboard at stacksense.xyz. If you run StackSense yourself, your data never reaches us.</p>

      <h2>What we collect</h2>
      <ul>
        <li><strong>Your Google account basics.</strong> When you sign in with Google we receive your email address, name and profile picture. We use them to create your account and show who is signed in. We ask Google for nothing else.</li>
        <li><strong>Usage events your SDK sends.</strong> For each LLM call: provider, model, token counts, cost, latency, whether it succeeded, the error message if it failed, the SDK method name, and any tags you add. The SDK does not send prompts or responses.</li>
        <li><strong>Site analytics.</strong> Vercel Web Analytics and Speed Insights record page views and load times without cookies.</li>
      </ul>

      <h2>How we use it</h2>
      <p>To show you your own costs, budgets and alerts. Your events are visible only to your account. We don't sell data or use it for advertising.</p>

      <h2>Where it lives</h2>
      <p>The app runs on Vercel and stores data in a Neon Postgres database. Ingest keys are stored as one-way hashes.</p>

      <h2>Deleting your data</h2>
      <p>Revoke your ingest keys in the dashboard to stop new events. To delete your account and everything in it, open an issue on <a href="https://github.com/Abdulkvng/stacksense/issues" target="_blank" rel="noreferrer">GitHub</a>.</p>
    </main>
  );
}
