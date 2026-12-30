"""
Apex auto-login for the scraper.

Signs in to Apex with APEX_EMAIL / APEX_PASSWORD (GitHub secrets) at the start
of every run and puts the fresh session into APEX_COOKIE, so nobody has to copy
a browser cookie any more.

If the two secrets are not set, or the sign-in fails, nothing changes: the
scraper falls back to the APEX_COOKIE secret exactly as before.

Nothing secret is printed: only status codes and short messages.
"""

import os
import urllib.parse

import requests

BASE = os.getenv("APEX_BASE_URL", "https://app.apextrading.com")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
# The Apex web app's sign-in calls the "auth/login" action; its API lives
# under /b-api (like /b-api/auth/self and /b-api/auth/status). The plain
# /login path is a fallback in case the route is the classic Laravel one.
LOGIN_PATHS = ("/b-api/auth/login", "/login")


def _xsrf(session):
    return urllib.parse.unquote(session.cookies.get("XSRF-TOKEN", "") or "")


def _headers(session, referer="/login"):
    return {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Origin": BASE,
        "Referer": BASE + referer,
        "X-Requested-With": "XMLHttpRequest",
        "X-XSRF-TOKEN": _xsrf(session),
    }


def _signed_in(session):
    try:
        r = session.get(BASE + "/b-api/auth/self", headers=_headers(session, "/"), timeout=30)
    except requests.RequestException:
        return False
    if r.status_code != 200:
        return False
    try:
        data = r.json()
    except ValueError:
        return False
    return bool(data)


def _cookie_string(session):
    parts = []
    seen = set()
    host = urllib.parse.urlparse(BASE).hostname or ""
    for c in session.cookies:
        dom = (c.domain or host).lstrip(".")
        if not host.endswith(dom):
            continue
        if c.name in seen:
            continue
        seen.add(c.name)
        parts.append(f"{c.name}={c.value}")
    return "; ".join(parts)


def login():
    """Return a fresh Apex cookie string, or None if sign-in did not work."""
    email = (os.getenv("APEX_EMAIL") or "").strip()
    password = os.getenv("APEX_PASSWORD") or ""
    if not email or not password:
        print("Apex auto-login: APEX_EMAIL / APEX_PASSWORD not set; using APEX_COOKIE.")
        return None

    s = requests.Session()
    s.headers.update({"User-Agent": UA})
    try:
        s.get(BASE + "/login", headers={"Accept": "text/html"}, timeout=30)
    except requests.RequestException as e:
        print(f"Apex auto-login: could not open the sign-in page ({type(e).__name__}).")
        return None
    if not _xsrf(s):
        print("Apex auto-login: sign-in page gave no XSRF-TOKEN cookie.")
        return None

    body = {"email": email, "password": password, "token": ""}
    for path in LOGIN_PATHS:
        try:
            r = s.post(BASE + path, json=body, headers=_headers(s),
                       timeout=30, allow_redirects=False)
        except requests.RequestException as e:
            print(f"Apex auto-login: {path} network error ({type(e).__name__}).")
            continue
        text = (r.text or "")[:400].lower()
        print(f"Apex auto-login: POST {path} -> {r.status_code}")

        if "two factor" in text or "2fa" in text:
            print("Apex auto-login: this Apex user has 2-factor sign-in turned on,")
            print("  which a robot can't answer. Turn 2FA off for the scraper's Apex")
            print("  user, or keep using the APEX_COOKIE secret.")
            return None
        if r.status_code in (404, 405):
            continue  # not the sign-in route; try the next one
        if r.status_code in (401, 403, 422) or "invalid" in text or "incorrect" in text:
            # Stop here: retrying a wrong password could lock the account.
            print("Apex auto-login: Apex refused the email/password. Check the")
            print("  APEX_EMAIL and APEX_PASSWORD secrets (password changed?).")
            return None
        if r.status_code == 419:
            print("Apex auto-login: CSRF mismatch (419); trying the next route.")
            continue
        if r.status_code < 400 and _signed_in(s):
            cookie = _cookie_string(s)
            if "XSRF-TOKEN=" in cookie:
                print("Apex auto-login: signed in, fresh session ready.")
                return cookie
        print(f"Apex auto-login: {path} did not give a working session.")
    return None


def apply():
    """Sign in and, if it worked, replace APEX_COOKIE for this run only."""
    try:
        cookie = login()
    except Exception as e:  # never let the login helper break the scraper
        print(f"Apex auto-login: unexpected error ({type(e).__name__}); using APEX_COOKIE.")
        return False
    if cookie:
        os.environ["APEX_COOKIE"] = cookie
        return True
    if os.getenv("APEX_COOKIE"):
        print("Apex auto-login: falling back to the saved APEX_COOKIE secret.")
    return False
