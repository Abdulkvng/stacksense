import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the Flask dashboard (stacksense dashboard) runs on :5001.
// Everything the browser needs from it is proxied so the session cookie stays same-origin.
const flask = process.env.STACKSENSE_API ?? "http://127.0.0.1:5001";
const proxied = ["/api", "/auth", "/local", "/dev", "/logout", "/metrics"];

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: Object.fromEntries(proxied.map((path) => [path, { target: flask }])),
  },
});
