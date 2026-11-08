"""Write vercel.json for a deployment (ADR 0021).

Vercel does not substitute environment variables in rewrite destinations or headers, so the two
backend URLs (the BFF and Keycloak, on the Oracle VM, or on Render) are filled in here:

    uv run python tools/vercel_config.py --domain 203-0-113-7.sslip.io        # Oracle VM
    uv run python tools/vercel_config.py --api https://... --auth https://...  # Render (paid)

The committed vercel.json carries `*.example.invalid` placeholders so a fresh clone cannot proxy
to anything. tests/unit/test_vercel_config.py checks the rendered config and that the committed
file is still the placeholder one. Commit the generated file on your deployment branch.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "vercel.json"
PLACEHOLDER_API = "https://api.example.invalid"
PLACEHOLDER_AUTH = "https://auth.example.invalid"
ORIGIN = re.compile(r"^https://[A-Za-z0-9.-]+$")


def render(api: str, auth: str | None) -> dict[str, Any]:
    """Build vercel.json. `auth=None` means Keycloak is served under /kc on the app's own origin
    (the PC + tunnel layout, ADR 0022): the browser then never leaves the Vercel address."""
    for name, value in (("api", api), ("auth", auth)):
        if value is not None and not ORIGIN.match(value):
            raise SystemExit(f"--{name} must be an https origin with no path or slash: {value!r}")
    csp = "; ".join(
        [
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self' 'unsafe-inline'",  # chart and layout inline styles; scripts stay self
            "img-src 'self' data:",
            "connect-src 'self'",  # the browser only talks to the app origin (no CORS needed)
            "font-src 'self'",
            "frame-ancestors 'none'",
            "base-uri 'self'",
            f"form-action 'self' {auth}" if auth else "form-action 'self'",
        ]
    )
    security = [
        {"key": "Content-Security-Policy", "value": csp},
        {"key": "X-Content-Type-Options", "value": "nosniff"},
        {"key": "X-Frame-Options", "value": "DENY"},
        {"key": "Referrer-Policy", "value": "no-referrer"},
        {"key": "Permissions-Policy", "value": "camera=(), microphone=(), geolocation=()"},
        {"key": "Cross-Origin-Opener-Policy", "value": "same-origin"},
        {"key": "Strict-Transport-Security", "value": "max-age=31536000; includeSubDomains"},
    ]
    return {
        "$schema": "https://openapi.vercel.sh/vercel.json",
        "framework": None,
        "installCommand": "pnpm install --frozen-lockfile",
        # VITE_ENV=prod hides the dev OTP inbox in the UI; set here so it cannot be forgotten.
        "buildCommand": "VITE_ENV=prod pnpm --filter @aurora/web exec vite build",
        "outputDirectory": "apps/web/dist",
        "cleanUrls": False,
        "trailingSlash": False,
        # Order matters: the API proxies first, the SPA fallback last. Files in the build output
        # (assets, favicon) are served before any rewrite applies.
        "rewrites": [
            {"source": "/api/:path*", "destination": f"{api}/api/:path*"},
            {"source": "/auth/:path*", "destination": f"{api}/auth/:path*"},
            *([] if auth else [{"source": "/kc/:path*", "destination": f"{api}/kc/:path*"}]),
            {"source": "/(.*)", "destination": "/index.html"},
        ],
        "headers": [
            # Keycloak's pages (under /kc) carry their own CSP; ours would block its inline scripts.
            {"source": "/(.*)" if auth else "/((?!kc/).*)", "headers": security},
            {
                "source": "/assets/(.*)",
                "headers": [
                    {"key": "Cache-Control", "value": "public, max-age=31536000, immutable"}
                ],
            },
            {
                "source": "/index.html",
                "headers": [{"key": "Cache-Control", "value": "no-cache"}],
            },
        ],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--domain", help="base domain of the Oracle VM (PBIP_DOMAIN): api./auth. hosts")
    ap.add_argument("--api", default=PLACEHOLDER_API, help="public https URL of the BFF")
    ap.add_argument("--auth", default=PLACEHOLDER_AUTH, help="public https URL of Keycloak")
    ap.add_argument(
        "--kc-same-origin",
        action="store_true",
        help="Keycloak is served under /kc through --api (PC + Cloudflare tunnel layout)",
    )
    args = ap.parse_args()
    api, auth = args.api, (None if args.kc_same_origin else args.auth)
    if args.domain:
        api, auth = f"https://api.{args.domain}", f"https://auth.{args.domain}"
    OUT.write_text(json.dumps(render(api, auth), indent=2) + "\n", "utf-8", newline="\n")
    sys.stdout.write(f"wrote vercel.json: /api and /auth -> {api}; sign-in at {auth or '/kc'}\n")


if __name__ == "__main__":
    main()
