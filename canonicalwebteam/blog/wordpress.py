import base64
import html
import re
from string import ascii_lowercase, ascii_uppercase
from urllib.parse import quote, unquote, urlencode

from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .constants import (
    CATEGORY_FIELDS,
    DEFAULT_POST_FIELDS,
    POST_DETAILS_FIELDS,
    TAG_FIELDS,
    USER_FIELDS,
)


class NotFoundError(Exception):
    pass


def unescape_name(item):
    """Decode the HTML entities WordPress puts in an item's name

    WordPress returns names of tags, categories, groups and users
    HTML-encoded (e.g. "Cloud &amp; server"). Templates autoescape them,
    so the entities would show on the page.

    :param item: A WordPress object, or None

    :returns: The same object, with its name decoded
    """

    if isinstance(item, dict) and isinstance(item.get("name"), str):
        item["name"] = html.unescape(item["name"])

    return item


class Wordpress:
    def __init__(
        self,
        session,
        api_url="https://admin.insights.ubuntu.com/wp-json/wp/v2",
        wordpress_username=None,
        wordpress_password=None,
        timeout=30,
    ):
        """
        Wordpress API object, for making calls to the wordpress API
        """

        self.session = session
        self.api_url = api_url
        self.wordpress_username = wordpress_username
        self.wordpress_password = wordpress_password
        self.timeout = timeout

        if self.wordpress_username and self.wordpress_password:
            creds = f"{self.wordpress_username}:{self.wordpress_password}"
            encoded_credentials = base64.b64encode(creds.encode()).decode()
            self.session.headers.update(
                {"Authorization": f"Basic {encoded_credentials}"}
            )
        # Encourage compressed responses for performance
        if "Accept-Encoding" not in self.session.headers:
            self.session.headers.update(
                {"Accept-Encoding": "gzip, deflate, br"}
            )
        if "Accept" not in self.session.headers:
            self.session.headers.update({"Accept": "application/json"})

        # Configure retry logic for transient failures
        retry_strategy = Retry(
            total=3,
            backoff_factor=1,
            status_forcelist=[502, 503, 504],
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("https://", adapter)

    def request(
        self, endpoint, params={}, method="get", embed=True, fields=None
    ):
        """
        Build url to fetch articles from Wordpress api
        :param endpoint: The REST endpoint to fetch data from
        :param params: Dictionary of parameter keys and their values
        :param embed: Whether to request embedded resources via _embed=true
        :param fields: Optional list or comma-separated
                        string of fields to include

        :returns: Response from Wordpress api
        """

        clean_params = {}
        for key, value in params.items():
            if value:
                if type(value) is list:
                    clean_params[key] = ",".join(str(item) for item in value)
                else:
                    clean_params[key] = value

        # Apply field filtering if provided
        if fields:
            if isinstance(fields, list):
                clean_params["_fields"] = ",".join(fields)
            else:
                clean_params["_fields"] = str(fields)

        # Apply embedding only when requested
        if embed is True:
            clean_params["_embed"] = "true"

        query = urlencode(clean_params)

        response = self.session.request(
            method, f"{self.api_url}/{endpoint}?{query}", timeout=self.timeout
        )
        response.raise_for_status()

        return response

    def get_first_item(self, endpoint, params={}, embed=True, fields=None):
        response = self.request(endpoint, params, embed=embed, fields=fields)

        if len(response.json()) == 0:
            raise NotFoundError(f"No items returned from {response.url}")

        return response.json()[0]

    def _get_named_item(self, endpoint, params={}, embed=True, fields=None):
        """Get the first tag, category, group or user, with its name
        decoded"""

        return unescape_name(
            self.get_first_item(endpoint, params, embed=embed, fields=fields)
        )

    def get_articles(
        self,
        tags=None,
        tags_exclude=None,
        exclude=None,
        categories=None,
        sticky=None,
        before=None,
        after=None,
        author=None,
        groups=None,
        per_page=12,
        page=1,
        status=None,
        fields=None,
    ):
        """
        Get articles from Wordpress api
        :param tags: Array of tag ids to fetch articles for
        :param per_page: Articles to get per page
        :param page: Page number to get
        :param tags_exclude: Array of IDs of tags that will be excluded
        :param exclude: Array of article IDs to be excluded
        :param categories: Array of categories, which articles
            should be fetched for
        :param sticky: string 'true' or 'false' to only get featured articles
        :param before: ISO8601 compliant date string to limit by date
        :param after: ISO8601 compliant date string to limit by date
        :param author: Name of the author to fetch articles from
        :param status: Array of post statuses to include
            (e.g., ['publish', 'draft'])

        :returns: response, metadata dictionary
        """
        response = self.request(
            "posts",
            {
                "tags": tags,
                "per_page": per_page,
                "page": page,
                "tags_exclude": tags_exclude,
                "exclude": exclude,
                "categories": categories,
                "group": groups,
                "sticky": sticky,
                "before": before,
                "after": after,
                "author": author,
                "status": status,
            },
            fields=(fields if fields else DEFAULT_POST_FIELDS),
        )
        total_pages = response.headers.get("X-WP-TotalPages")
        total_posts = response.headers.get("X-WP-Total")

        articles = response.json()

        return (
            articles,
            {"total_pages": total_pages, "total_posts": total_posts},
        )

    def get_article(
        self,
        slug,
        tags=None,
        tags_exclude=None,
        categories=None,
        status=None,
        fields=None,
    ):
        """
        Get an article from Wordpress api
        :param slug: Article slug to fetch
        :param tags: Array of tag ids to fetch the article for
        :param tags_exclude: Array of tag ids to exclude
        :param categories: Array of category ids the article
            must belong to
        :param status: Array of post statuses to include
            (e.g., ['publish', 'draft'])
        """
        sanitized_slug = self._sanitize_slug_decode(slug)
        if not sanitized_slug:
            return {}
        try:
            article = self.get_first_item(
                "posts",
                {
                    "slug": sanitized_slug,
                    "tags": tags,
                    "tags_exclude": tags_exclude,
                    "categories": categories,
                    "status": status,
                },
                fields=(fields if fields else POST_DETAILS_FIELDS),
            )

            return article
        except NotFoundError:
            return {}

    def get_tag_by_id(self, id):
        return unescape_name(
            self.request(f"tags/{id}", embed=False, fields=TAG_FIELDS).json()
        )

    def get_tag_by_slug(self, slug):
        sanitized_slug = self._sanitize_slug_decode(slug)
        if not sanitized_slug:
            return {}
        try:
            return self._get_named_item(
                "tags",
                {"slug": sanitized_slug},
                embed=False,
                fields=TAG_FIELDS,
            )
        except NotFoundError:
            return {}

    def get_tag_by_name(self, name):
        try:
            return self._get_named_item(
                "tags", {"search": name}, embed=False, fields=TAG_FIELDS
            )
        except NotFoundError:
            return {}

    def get_categories(self):
        categories = self.request(
            "categories",
            {"per_page": 100},
            embed=False,
            fields=CATEGORY_FIELDS,
        ).json()

        return [unescape_name(category) for category in categories]

    def get_group_by_slug(self, slug):
        sanitized_slug = self._sanitize_slug_decode(slug)
        if not sanitized_slug:
            return {}
        try:
            return self._get_named_item(
                "group",
                {"slug": sanitized_slug},
                embed=False,
                fields=CATEGORY_FIELDS,
            )
        except NotFoundError:
            return {}

    def get_group_by_id(self, id):
        return unescape_name(
            self.request(
                f"group/{str(id)}", embed=False, fields=CATEGORY_FIELDS
            ).json()
        )

    def get_category_by_slug(self, slug):
        sanitized_slug = self._sanitize_slug_decode(slug)
        if not sanitized_slug:
            return {}
        try:
            return self._get_named_item(
                "categories",
                {"slug": sanitized_slug},
                embed=False,
                fields=CATEGORY_FIELDS,
            )
        except NotFoundError:
            return {}

    def get_category_by_id(self, id):
        return unescape_name(
            self.request(
                f"categories/{str(id)}", embed=False, fields=CATEGORY_FIELDS
            ).json()
        )

    def get_media(self, id):
        return self.request(f"media/{str(id)}", embed=False).json()

    def get_user_by_username(self, username):
        sanitized_slug = self._sanitize_slug_decode(username)
        if not sanitized_slug:
            return {}
        try:
            return self._get_named_item(
                "users",
                {"slug": sanitized_slug},
                embed=False,
                fields=USER_FIELDS,
            )
        except NotFoundError:
            return {}

    def get_user_by_id(self, id):
        return unescape_name(
            self.request(
                (f"users/{str(id)}"), embed=False, fields=USER_FIELDS
            ).json()
        )

    def _sanitize_slug_decode(self, slug):
        """
        Sanitize a slug for use with WordPress API queries,
        decoding up to 3 times.

        - Trims surrounding whitespace
        - Converts to lowercase
        - Decodes URL-encoded characters up to 3 times
        - Validates against a strict allowlist of characters `[a-z0-9-_]`

        Returns a cleaned slug string, or an empty string if invalid.
        """
        if not isinstance(slug, str):
            return ""

        # Decode up to 3 times
        for _ in range(3):
            decoded = unquote(slug)
            if decoded == slug:
                break
            slug = decoded

        ascii_lower = str.maketrans(ascii_uppercase, ascii_lowercase)

        slug = slug.translate(ascii_lower)

        # Only keep letters, numbers, hyphens, and underscores
        # Allow the symbols, like copyright, trademark, and registered
        cleaned_slug = re.sub(r"[^a-z0-9-_\u2460-\u24ff]", "", slug)

        # Cleanup any repeated hyphens or leading/trailing hyphens
        cleaned_slug = re.sub(r"-+", "-", cleaned_slug).strip("-")

        return quote(cleaned_slug)
