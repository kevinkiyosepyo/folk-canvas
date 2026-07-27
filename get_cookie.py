#!/usr/bin/env python3
"""Refresh CANVAS_COOKIE from your browser in one command.

Reads the `canvas_session` cookie straight out of your browser's cookie store
(on macOS this decrypts via Keychain — approve the one-time "Allow" prompt) and
writes it into .env, so you skip the DevTools copy-paste dance when it expires.

Requires:  pip install browser_cookie3

Usage:
    python get_cookie.py                  # default browser: Chrome
    python get_cookie.py --browser brave  # brave | edge | chromium | firefox | safari | opera
"""
import argparse
import os
import sys
from urllib.parse import urlparse

from config import load_env, set_env_var

COOKIE_NAME = "canvas_session"
BROWSERS = ["chrome", "brave", "edge", "chromium", "firefox", "safari", "opera"]


def fetch_cookie(browser, host):
    """Return the canvas_session cookie value from `browser`, or None."""
    import browser_cookie3 as bc3

    load = getattr(bc3, browser)
    # Prefer cookies scoped to the Canvas host; fall back to all cookies.
    for kwargs in ({"domain_name": host}, {}):
        try:
            jar = load(**kwargs)
        except TypeError:
            jar = load()
        # exact host match first, then any canvas_session as a last resort
        for want_host in (True, False):
            for c in jar:
                if c.name != COOKIE_NAME:
                    continue
                if want_host and host not in (c.domain or ""):
                    continue
                return c.value
    return None


def main():
    load_env()
    parser = argparse.ArgumentParser(description="refresh CANVAS_COOKIE from your browser")
    parser.add_argument("--browser", choices=BROWSERS, default="chrome")
    args = parser.parse_args()

    try:
        import browser_cookie3  # noqa: F401
    except ImportError:
        print("this helper needs browser_cookie3:\n  pip install browser_cookie3")
        sys.exit(1)

    base = os.getenv("CANVAS_BASE", "https://canvas.ucsd.edu/api/v1")
    host = urlparse(base).hostname or "canvas.ucsd.edu"

    print(f"reading {COOKIE_NAME} for {host} from {args.browser}...")
    try:
        value = fetch_cookie(args.browser, host)
    except Exception as e:
        print(f"couldn't read cookies from {args.browser}: {e}")
        print("- make sure you're logged into canvas in that browser")
        print("- if macOS shows a keychain prompt, click Allow")
        sys.exit(1)

    if not value:
        print(f"no {COOKIE_NAME} cookie found for {host} in {args.browser}.")
        print(f"log into {host} in that browser, then rerun "
              "(or try --browser safari/brave/edge).")
        sys.exit(1)

    set_env_var("CANVAS_COOKIE", value)
    print(f"CANVAS_COOKIE updated ({len(value)} chars). "
          "next: python main.py --dry-run")


if __name__ == "__main__":
    main()
