"use client";

import { useEffect } from "react";

export default function GlobalError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <html lang="en">
      <head>
        <meta name="color-scheme" content="light dark" />
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){var t=null;try{t=localStorage.getItem("stitch.theme");}catch(e){}if(t!=="light"&&t!=="dark"){t=window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";}document.documentElement.setAttribute("data-theme",t);})();`,
          }}
        />
        <style>{`
          :root { --bg: #FFFFFF; --fg: #111827; --muted: #6B7280; --btn-bg: #1E3A8A; --btn-fg: #FFFFFF; --bd: rgba(17,24,39,0.16); --sec-bg: #FFFFFF; }
          :root[data-theme="dark"] { --bg: #0F1115; --fg: #F3F4F6; --muted: #9CA3AF; --btn-bg: #93AAE6; --btn-fg: #0F1115; --bd: rgba(243,244,246,0.16); --sec-bg: #0F1115; }
          body { background: var(--bg); color: var(--fg); font-family: Inter, system-ui, sans-serif; font-size: 14px; margin: 0; padding: 4rem 1.5rem; }
          main { max-width: 32rem; }
          .actions { display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 1rem; }
          .btn { display: inline-flex; min-height: 32px; align-items: center; padding: 0 0.75rem; font-size: 0.875rem; font-weight: 450; font-family: inherit; text-decoration: none; cursor: pointer; border-radius: 3px; }
          .btn-primary { background: var(--btn-bg); color: var(--btn-fg); border: 1px solid var(--btn-bg); }
          .btn-secondary { background: var(--sec-bg); color: var(--fg); border: 1px solid var(--bd); }
        `}</style>
      </head>
      <body>
        <main role="alert">
          <h1 style={{ fontSize: "1.5rem", fontWeight: 560, letterSpacing: "-0.025em", lineHeight: 1.1, margin: 0 }}>Stitch couldn&apos;t load</h1>
          <p style={{ color: "var(--muted)", lineHeight: 1.6 }}>Something went wrong before the page could start. Your data and questions are safe.</p>
          <div className="actions">
            <button type="button" onClick={reset} className="btn btn-primary">
              Try again
            </button>
            <a href="/ask" className="btn btn-secondary">
              Go to Ask
            </a>
          </div>
          {error.digest && <p style={{ fontFamily: "monospace", fontSize: "0.75rem", color: "var(--muted)", marginTop: "1rem" }}>Reference: {error.digest}</p>}
        </main>
      </body>
    </html>
  );
}
