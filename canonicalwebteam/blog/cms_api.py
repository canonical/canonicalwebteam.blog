"""Client for the sites CMS (Wagtail) blog API.

Posts come back in the article shape the site templates already use
(``title.rendered``, ``excerpt.raw``, ``image.source_url`` and so on), with
one difference: ``tags``, ``categories`` and the term lookups use slugs
where WordPress used numeric IDs.
"""

# Standard library
import html
import math
from datetime import datetime
from urllib.parse import quote

# Packages
import requests

# Local
from canonicalwebteam.blog.blog_api import (
    apply_image_template,
    strip_excerpt,
    trim_excerpt,
)

# The API refuses a larger page (WAGTAILAPI_LIMIT_MAX).
MAX_PER_PAGE = 20
DEFAULT_AVATAR_URL = "https://secure.gravatar.com/avatar/?s=96&d=mm"


class CmsBlogAPI:
    def __init__(
        self,
        session,
        api_url,
        use_image_template=True,
        thumbnail_width=330,
        thumbnail_height=185,
        timeout=10,
        default_avatar_url=DEFAULT_AVATAR_URL,
        private_hosts=None,
    ):
        if not api_url or not api_url.strip():
            raise ValueError(
                "api_url is required, e.g. https://cms.example.com/api/v3/blog"
            )
        self.session = session
        self.api_url = api_url.strip().rstrip("/")
        self.use_image_template = use_image_template
        self.thumbnail_width = thumbnail_width
        self.thumbnail_height = thumbnail_height
        self.timeout = timeout
        self.default_avatar_url = default_avatar_url
        self.private_hosts = private_hosts

    def get_articles(self, page=1, per_page=12, with_body=False, **filters):
        """A page of articles, newest first, and the paging metadata.

        :param filters: category, tag, tag_exclude, group (lists of slugs),
            author (slug), featured (bool), exclude (post IDs), after and
            before (dates). Lists match any of their values.
        """
        per_page = max(1, min(per_page, MAX_PER_PAGE))
        params = {
            **filters,
            "limit": per_page,
            "offset": (max(page, 1) - 1) * per_page,
        }
        if with_body:
            params["include"] = "body"
        body = self._get("posts", params)
        total = body["count"]
        return (
            [self._to_article(post) for post in body["items"]],
            {
                "total_posts": total,
                "total_pages": math.ceil(total / per_page),
            },
        )

    def get_article(self, slug, **filters):
        """The article, or {} if it is not live within the filters."""
        post = self._get_or_none(f"posts/{_path_segment(slug)}", filters)
        return self._to_article(post) if post else {}

    def get_related_articles(self, slug, limit=4, **filters):
        posts = self._get_or_none(
            f"posts/{_path_segment(slug)}/related",
            {**filters, "limit": limit},
        )
        return [self._to_article(post) for post in posts or []]

    def get_sitemap_entries(self, **filters):
        return self._get("sitemap", filters)

    def get_tag(self, slug):
        return self._get_or_none(f"tags/{_path_segment(slug)}") or {}

    def get_group(self, slug):
        return self._get_or_none(f"groups/{_path_segment(slug)}") or {}

    def get_category(self, slug):
        return self._get_or_none(f"categories/{_path_segment(slug)}") or {}

    def get_author(self, slug):
        author = self._get_or_none(f"authors/{_path_segment(slug)}")
        return self._to_author(author) if author else {}

    def _get(self, path, params=None):
        response = self.session.get(
            f"{self.api_url}/{path}/",
            params=_query(params or {}),
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def _get_or_none(self, path, params=None):
        try:
            return self._get(path, params)
        except requests.exceptions.HTTPError as error:
            # 422 is a validation error (wrong parameter), not a missing
            # resource. Let it surface so callers don't silently mask bugs.
            if (
                error.response is not None
                and error.response.status_code == 404
            ):
                return None
            raise

    def _to_author(self, author):
        photo = author["photo"]["url"] if author["photo"] else None
        avatar = photo or self.default_avatar_url
        return {
            "name": author["name"],
            "slug": author["slug"],
            "description": author["bio"],
            "user_job_title": author["job_title"],
            "avatar_urls": {"24": avatar, "48": avatar, "96": avatar},
        }

    def _to_image(self, image):
        source_url = image["url"]
        rendered = f'<img src="{source_url}" loading="lazy">'
        if self.use_image_template:
            rendered = apply_image_template(
                rendered,
                width=self.thumbnail_width,
                height=self.thumbnail_height,
                use_e_sharpen=True,
                private_hosts=self.private_hosts,
            )
        return {
            "source_url": source_url,
            "alt_text": image["alt"],
            "media_details": {
                "width": image["width"],
                "height": image["height"],
            },
            "rendered": rendered,
        }

    def _to_article(self, post):
        published = _parse_datetime(post["publish_date"])
        updated = _parse_datetime(post["updated_at"]) or published
        plain_excerpt = post["excerpt"] or ""
        excerpt = (
            trim_excerpt(plain_excerpt)
            if strip_excerpt(plain_excerpt).strip()
            else ""
        )
        article = {
            "id": post["id"],
            "slug": post["slug"],
            # Escaped: templates print "rendered" fields as HTML, as
            # WordPress sent them. The CMS sends plain text.
            "title": {"rendered": html.escape(post["title"])},
            "excerpt": {
                "rendered": html.escape(post["excerpt"]),
                "raw": excerpt,
            },
            "date": published.strftime("%-d %B %Y"),
            "date_gmt": _gmt(published),
            "modified_gmt": _gmt(updated),
            "sticky": post["featured"],
            "author": (
                self._to_author(post["author"]) if post["author"] else None
            ),
            "image": (
                self._to_image(post["featured_image"])
                if post["featured_image"]
                else None
            ),
            "categories": [term["slug"] for term in post["categories"]],
            "groups": post["groups"],
            "group": post["groups"][0] if post["groups"] else None,
            "tags": [term["slug"] for term in post["tags"]],
            "tag_terms": post["tags"],
        }

        if "body_html" in post:
            content = post["body_html"]
            if self.use_image_template:
                content = apply_image_template(
                    content, width=720, private_hosts=self.private_hosts
                )
            article["content"] = {"rendered": content}

        search_desc = post.get("search_description") or ""
        article["meta_description"] = search_desc or excerpt
        return article


def _path_segment(value):
    """Escape a slug for use in a URL path, including "/", "?" and "#"."""
    return quote(value, safe="")


def _query(params):
    """Drop unset filters; send booleans the way the API reads them."""
    query = {}
    for key, value in params.items():
        if value is None or value == [] or value == "":
            continue
        if isinstance(value, bool):
            value = "true" if value else "false"
        query[key] = value
    return query


def _parse_datetime(value):
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _gmt(value):
    """WordPress' date_gmt format, which the templates slice and compare."""
    return value.strftime("%Y-%m-%dT%H:%M:%S")
