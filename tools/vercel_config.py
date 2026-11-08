"""Write vercel.json for a deployment (ADR 0019).

Vercel does not substitute environment variables in rewrite destinations or headers, so the two
backend hostnames are filled in here from the VM's base domain:

    uv run python tools/vercel_config.py --domain 203-0-113-7.sslip.io

The committed vercel.json carries `api.example.invalid`/`auth.example.invalid` placeholders so a
fresh clone cannot proxy to anything. tests/unit/test_vercel_config.py checks the rendered config
and that the committed file is still the placeholder one. Commit the generated file in your
deployment branch, or run
`vercel --prod` from a working copy where you generated it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "vercel.json"
PLACEHOLDER_DOMAIN = "example.invalid"


def render(domain: str) -> dict[str, Any]:
    api = f"https://api.{domain}"
    auth = f"https://auth.{domain}"
    csp = "; ".join(
        [
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self' 'unsafe-inline'",  # chart and layout inline styles; scripts stay self
            "img-src 'self' data:",
            "connect-src 'self'",
            "font-src 'self'",
            "frame-ancestors 'none'",
            "base-uri 'self'",
            f"form-action 'self' {auth}",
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
            {"source": "/(.*)", "destination": "/index.html"},
        ],
        "headers": [
            {"source": "/(.*)", "headers": security},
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
    ap.add_argument(
        "--domain", default=PLACEHOLDER_DOMAIN, help="base domain of the VM (PBIP_DOMAIN)"
    )
    args = ap.parse_args()
    OUT.write_text(json.dumps(render(args.domain), indent=2) + "\n", "utf-8", newline="\n")
    sys.stdout.write(f"wrote vercel.json for api.{args.domain} / auth.{args.domain}\n")


if __name__ == "__main__":
    main()
