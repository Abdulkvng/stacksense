import { Link } from "react-router-dom";
import { Check, Plus } from "lucide-react";

const PLANS = [
  {
    name: "Open source",
    price: "Free",
    note: "MIT licensed",
    features: ["Python SDK for 39 providers", "Self-hosted dashboard", "Savings, budgets and tags", "Anomaly detection", "SQLite or PostgreSQL"],
    cta: { label: "Read the docs", to: "/docs" },
  },
  {
    name: "Hosted",
    price: "Soon",
    note: "We run it for you",
    features: ["Everything in open source", "Managed database and backups", "Google sign-in for your team", "Many projects and environments"],
    cta: { label: "Try the dashboard", to: "/login" },
    featured: true,
  },
  {
    name: "Enterprise",
    price: "Custom",
    note: "Runtime controls",
    features: ["AI gateway and routing", "Budget enforcement", "Governance and audit logs", "SLA tracking and policies"],
    cta: { label: "Contact us", href: "https://github.com/Abdulkvng/stacksense/issues" },
  },
];

const FAQ = [
  { q: "Does StackSense see my prompts?", a: "No. The open-source SDK writes usage data to the database you configure. Nothing is sent to a StackSense server." },
  { q: "Which database should I use?", a: "SQLite is the default and needs no setup. Use PostgreSQL (pip install stacksense[postgresql]) when several services report to one dashboard." },
  { q: "How accurate are the savings estimates?", a: "They price your real input and output token counts at each model's list price. They don't measure answer quality, so roll a swap out to part of your traffic first." },
  { q: "What is in the Enterprise package?", a: "The AI gateway, routing, budget enforcement and governance features ship as a separate add-on and are not part of the open-source package." },
];

export function Pricing() {
  return (
    <main className="container">
      <section className="page-head">
        <h1 className="headline">Pricing</h1>
        <p className="lede">The SDK and dashboard are open source. Pay only if you want us to run it, or need runtime controls.</p>
      </section>

      <div className="plans">
        {PLANS.map((plan) => (
          <div key={plan.name} className={`plan${plan.featured ? " featured" : ""}`}>
            <div>
              <h3>{plan.name}</h3>
              <p className="faint" style={{ fontSize: 14, marginTop: 2 }}>{plan.note}</p>
            </div>
            <div className="price">{plan.price}</div>
            <ul>
              {plan.features.map((feature) => (
                <li key={feature}><Check strokeWidth={2} />{feature}</li>
              ))}
            </ul>
            {"to" in plan.cta && plan.cta.to ? (
              <Link to={plan.cta.to} className={`btn btn-lg ${plan.featured ? "btn-primary" : ""}`}>{plan.cta.label}</Link>
            ) : (
              <a href={plan.cta.href} target="_blank" rel="noreferrer" className="btn btn-lg">{plan.cta.label}</a>
            )}
          </div>
        ))}
      </div>

      <section className="section" style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 2fr)", gap: 48 }}>
        <h2 className="headline" style={{ fontSize: 32 }}>Questions</h2>
        <div className="faq">
          {FAQ.map((item) => (
            <details key={item.q}>
              <summary>{item.q}<Plus /></summary>
              <p>{item.a}</p>
            </details>
          ))}
        </div>
      </section>
    </main>
  );
}
