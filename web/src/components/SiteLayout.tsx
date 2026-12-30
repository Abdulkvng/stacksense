import { Link, NavLink, Outlet } from "react-router-dom";
import { Logo } from "./Logo";
import { PixelWordmark } from "./PixelWordmark";

export const GITHUB = "https://github.com/Abdulkvng/stacksense";

export function SiteLayout() {
  return (
    <div className="site">
      <header className="site-header">
        <div className="container">
          <Link to="/" aria-label="StackSense home"><Logo /></Link>
          <nav className="site-nav">
            <NavLink to="/docs">Docs</NavLink>
            <NavLink to="/pricing">Pricing</NavLink>
            <a href={GITHUB} target="_blank" rel="noreferrer">GitHub</a>
          </nav>
          <Link to="/login" className="btn btn-ghost">Sign in</Link>
          <Link to="/login" className="btn btn-primary">Get started</Link>
        </div>
      </header>
      <Outlet />
      <footer className="site-footer">
        <div className="container">
          <div style={{ display: "grid", gap: 12 }}>
            <Logo />
            <p className="faint">Open source LLM cost monitoring. MIT licensed. Built by <a href="https://kvng.dev/">Abdulrahman Sadiq</a>.</p>
          </div>
          <nav>
            <Link to="/docs">Docs</Link>
            <Link to="/pricing">Pricing</Link>
            <Link to="/privacy">Privacy</Link>
            <a href={GITHUB} target="_blank" rel="noreferrer">GitHub</a>
            <a href="https://pypi.org/project/stacksense/" target="_blank" rel="noreferrer">PyPI</a>
          </nav>
        </div>
        <div className="footer-mark">
          <PixelWordmark />
        </div>
      </footer>
    </div>
  );
}
