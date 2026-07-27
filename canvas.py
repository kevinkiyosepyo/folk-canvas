"""Canvas REST client: Bearer or cookie auth, Link-header pagination."""
import os
import re
import httpx

_LINK_NEXT = re.compile(r'<([^>]+)>\s*;\s*rel="next"')

SETUP_MESSAGE = (
    "no canvas credentials found. set one of these in .env:\n"
    "  CANVAS_TOKEN=<personal access token>   "
    "(canvas.ucsd.edu > Account > Settings > New Access Token)\n"
    "  CANVAS_COOKIE=<canvas_session cookie>   "
    "(fallback: copy canvas_session from browser devtools, expires ~24h)"
)


class CanvasError(Exception):
    """Raised for auth/setup problems and Canvas API failures."""


class CanvasClient:
    def __init__(self, base=None, token=None, cookie=None):
        self.base = (base or os.getenv("CANVAS_BASE", "https://canvas.ucsd.edu/api/v1")).rstrip("/")
        token = token if token is not None else os.getenv("CANVAS_TOKEN")
        cookie = cookie if cookie is not None else os.getenv("CANVAS_COOKIE")
        # treat empty / whitespace-only values as unset
        token = (token or "").strip()
        cookie = (cookie or "").strip()

        headers = {"Accept": "application/json"}
        # Auth precedence, checked in order:
        #   1) CANVAS_TOKEN  -> Authorization: Bearer <token>
        #   2) CANVAS_COOKIE -> Cookie: canvas_session=<value>   (fallback, ~24h)
        if token:
            self.auth_mode = "token"
            headers["Authorization"] = f"Bearer {token}"
        elif cookie:
            self.auth_mode = "cookie"
            headers["Cookie"] = f"canvas_session={cookie}"
        else:
            raise CanvasError(SETUP_MESSAGE)

        self._client = httpx.Client(timeout=30.0, headers=headers, follow_redirects=True)

    # ---- low-level ----------------------------------------------------------
    def _request(self, path_or_url, params=None):
        url = path_or_url if path_or_url.startswith("http") else f"{self.base}{path_or_url}"
        resp = self._client.get(url, params=params)
        if resp.status_code == 401:
            if getattr(self, "auth_mode", "token") == "cookie":
                raise CanvasError(
                    "canvas returned 401 unauthorized — your CANVAS_COOKIE (canvas_session) "
                    "is invalid or expired. cookies last ~24h; copy a fresh canvas_session "
                    "from browser devtools (Application > Cookies > canvas.ucsd.edu) and "
                    "update .env."
                )
            raise CanvasError(
                "canvas returned 401 unauthorized — your CANVAS_TOKEN is invalid or expired. "
                "regenerate it, or use the CANVAS_COOKIE fallback, and update .env."
            )
        if resp.status_code >= 400:
            raise CanvasError(f"canvas {resp.status_code} on {url}: {resp.text[:200]}")
        return resp

    def _paginated(self, path, params=None):
        """Follow rel=next Link headers, collecting a flat list."""
        params = dict(params or {})
        params.setdefault("per_page", 100)
        results = []
        url, first_params = path, params
        while url:
            resp = self._request(url, first_params)
            body = resp.json()
            if isinstance(body, list):
                results.extend(body)
            else:
                results.append(body)
            # subsequent 'next' URLs already carry their query params
            first_params = None
            match = _LINK_NEXT.search(resp.headers.get("link", ""))
            url = match.group(1) if match else None
        return results

    # ---- endpoints ----------------------------------------------------------
    def get_courses(self):
        return self._paginated(
            "/courses",
            {"enrollment_state": "active", "include[]": "total_scores"},
        )

    def get_todo(self):
        return self._paginated("/users/self/todo")

    def get_course_assignments(self, course_id):
        return self._paginated(
            f"/courses/{course_id}/assignments",
            {"bucket": "upcoming", "order_by": "due_at"},
        )

    def get_assignments_with_submissions(self, course_id):
        # all assignments (any bucket) with the caller's own submission/score attached
        return self._paginated(
            f"/courses/{course_id}/assignments",
            {"include[]": "submission"},
        )

    def get_submission_self(self, course_id, assignment_id):
        # single object, not a list
        resp = self._request(
            f"/courses/{course_id}/assignments/{assignment_id}/submissions/self",
            {"include[]": "submission_comments"},
        )
        return resp.json()

    def get_announcements(self, course_ids):
        if not course_ids:
            return []
        params = [("context_codes[]", f"course_{cid}") for cid in course_ids]
        params.append(("per_page", 100))
        # httpx accepts a list of tuples for repeated query keys
        results = []
        url = "/announcements"
        first = params
        while url:
            resp = self._request(url, first)
            results.extend(resp.json())
            first = None
            match = _LINK_NEXT.search(resp.headers.get("link", ""))
            url = match.group(1) if match else None
        return results

    def close(self):
        self._client.close()
