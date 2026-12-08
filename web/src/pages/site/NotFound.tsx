import { Link } from "react-router-dom";

export function NotFound() {
  return (
    <main className="container hero">
      <h1>Page not found</h1>
      <p className="lead">That page doesn't exist.</p>
      <div className="hero-actions"><Link className="btn btn-primary" to="/">Back home</Link></div>
    </main>
  );
}
