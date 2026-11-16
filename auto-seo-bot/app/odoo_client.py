"""Small client for Odoo's JSON-2 API (Odoo 19+), used by the autopilot.

Configuration (environment variables):
    ODOO_URL          e.g. https://www.kriyonsoftworks.com
    ODOO_API_KEY      API key of a user with *Website editor* rights (not admin)
    ODOO_WEBSITE_ID   which website to edit (default 1)
    ODOO_DATABASE     only needed when the server hosts several databases

Lessons from editing a live Odoo site:
- Translatable fields (page descriptions, titles) must be written in the
  website's own language (e.g. en_IN). Writing without it saves the text under
  en_US, which the site never shows.
- Page HTML (ir.ui.view arch) is written without a language, which updates the
  source text that every language falls back to.
"""

from __future__ import annotations

import os

import httpx


class OdooError(RuntimeError):
    pass


def odoo_enabled() -> bool:
    return bool(os.getenv("ODOO_URL") and os.getenv("ODOO_API_KEY"))


class Odoo:
    def __init__(
        self,
        url: str | None = None,
        api_key: str | None = None,
        website_id: int | None = None,
        database: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.url = (url or os.getenv("ODOO_URL", "")).rstrip("/")
        key = api_key or os.getenv("ODOO_API_KEY", "")
        if not self.url or not key:
            raise OdooError("Set ODOO_URL and ODOO_API_KEY to let the autopilot edit your Odoo website.")
        self.website_id = website_id or int(os.getenv("ODOO_WEBSITE_ID", "1"))
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if database or os.getenv("ODOO_DATABASE"):
            headers["X-Odoo-Database"] = database or os.getenv("ODOO_DATABASE")
        self._http = httpx.AsyncClient(headers=headers, timeout=60.0, transport=transport)
        self._lang: str | None = None

    async def __aenter__(self) -> "Odoo":
        return self

    async def __aexit__(self, *exc) -> None:
        await self._http.aclose()

    async def call(self, model: str, method: str, **kwargs):
        try:
            resp = await self._http.post(f"{self.url}/json/2/{model}/{method}", json=kwargs)
        except httpx.HTTPError as exc:
            raise OdooError(f"Could not reach Odoo: {exc}") from exc
        if resp.status_code == 401:
            raise OdooError("Odoo rejected the API key (expired, deleted or wrong).")
        if resp.status_code >= 400:
            try:
                message = resp.json().get("message", resp.text)
            except ValueError:
                message = resp.text
            raise OdooError(f"Odoo error on {model}.{method} ({resp.status_code}): {message[:300]}")
        return resp.json() if resp.content else None

    # Website helpers -----------------------------------------------------
    async def website_lang(self) -> str:
        """The website's default language code, e.g. 'en_IN'."""
        if self._lang is None:
            site = await self.call("website", "read", ids=[self.website_id], fields=["default_lang_id"])
            lang_id = site[0]["default_lang_id"][0]
            lang = await self.call("res.lang", "read", ids=[lang_id], fields=["code"])
            self._lang = lang[0]["code"]
        return self._lang

    async def find_page(self, path: str) -> dict | None:
        """The website.page for a URL path, preferring this website's own copy."""
        pages = await self.call(
            "website.page", "search_read",
            domain=[("url", "=", path), ("website_id", "in", [self.website_id, False])],
            fields=["id", "url", "name", "website_id", "view_id", "website_meta_title", "website_meta_description"],
            context={"lang": await self.website_lang()},
        )
        if not pages:
            return None
        pages.sort(key=lambda p: 0 if p["website_id"] and p["website_id"][0] == self.website_id else 1)
        return pages[0]

    async def write_page_meta(self, page_id: int, vals: dict) -> None:
        await self.call("website.page", "write", ids=[page_id], vals=vals,
                        context={"lang": await self.website_lang()})

    async def read_view(self, view_id: int) -> dict:
        views = await self.call("ir.ui.view", "read", ids=[view_id], fields=["arch_db", "write_date"])
        if not views:
            raise OdooError(f"Page design {view_id} not found.")
        return views[0]

    async def write_view_arch(self, view_id: int, arch: str) -> None:
        await self.call("ir.ui.view", "write", ids=[view_id], vals={"arch_db": arch})

    async def get_robots(self) -> str:
        site = await self.call("website", "read", ids=[self.website_id], fields=["robots_txt"])
        return site[0]["robots_txt"] or ""

    async def set_robots(self, text: str) -> None:
        await self.call("website", "write", ids=[self.website_id], vals={"robots_txt": text})

    # Blog -------------------------------------------------------------------
    async def default_blog(self) -> dict | None:
        blogs = await self.call(
            "blog.blog", "search_read",
            domain=[("website_id", "in", [self.website_id, False])],
            fields=["id", "name"], limit=1,
        )
        return blogs[0] if blogs else None

    async def create_blog_draft(self, blog_id: int, title: str, html: str,
                                meta_title: str, meta_description: str, subtitle: str = "") -> int:
        """Create an UNPUBLISHED blog post. A person publishes it after review."""
        result = await self.call(
            "blog.post", "create",
            vals_list=[{
                "blog_id": blog_id,
                "name": title,
                "subtitle": subtitle,
                "content": html,
                "website_meta_title": meta_title,
                "website_meta_description": meta_description,
                "is_published": False,
            }],
            context={"lang": await self.website_lang()},
        )
        return result[0] if isinstance(result, list) else result

    async def delete_blog_post(self, post_id: int) -> None:
        await self.call("blog.post", "unlink", ids=[post_id])
