"""BlogViews for the sites CMS: same methods and template context.

Pass it to ``build_blueprint`` as before. Sites choose posts by slug:
``categories=["canonical-blog"]`` instead of ``category_ids=[4878]``.
"""

# Standard library
import html
from datetime import date

# Packages
import flask
from feedgen.entry import FeedEntry
from feedgen.feed import FeedGenerator

# Local
from canonicalwebteam.blog.views import convert_pull_quotes

FEED_LENGTH = 12


class CmsBlogViews:
    def __init__(
        self,
        api,
        categories=None,
        featured_categories=None,
        tags=None,
        excluded_tags=None,
        blog_title="Blog",
        blog_path="blog",
        feed_description=None,
        per_page=12,
    ):
        self.api = api
        self.categories = categories or []
        self.featured_categories = featured_categories or []
        self.tags = tags or []
        self.excluded_tags = excluded_tags or []
        self.blog_title = blog_title
        self.blog_path = blog_path.strip("/")
        self.feed_description = feed_description or f"{blog_title} feed"
        self.per_page = per_page

    @property
    def scope(self):
        """The posts this site shows."""
        return {
            "category": self.categories,
            "tag": self.tags,
            "tag_exclude": self.excluded_tags,
        }

    def get_index(self, page=1, category_slug=""):
        # Content-type categories (webinars, case studies...) are not in
        # the CMS. As WordPress did for unknown slugs, the list is
        # unfiltered.
        featured_articles = []
        if page == 1:
            # Featured-only categories (announcements) appear in the panel
            # but never in the main list.
            featured_articles, _ = self.api.get_articles(
                **{
                    **self.scope,
                    "category": self.categories + self.featured_categories,
                },
                featured=True,
                per_page=3,
            )

        articles, metadata = self._get_page(
            page,
            exclude=[article["id"] for article in featured_articles],
        )

        return {
            "current_page": page,
            "total_pages": metadata["total_pages"],
            "articles": articles,
            "featured_articles": featured_articles,
            "events_and_webinars": [],
            "title": self.blog_title,
            "category": {"slug": category_slug},
        }

    def get_index_feed(self, uri, path):
        return self._feed(self.blog_title)

    def get_article(self, slug):
        # Featured-only categories are readable too: the panel links here.
        article = self.api.get_article(
            slug,
            **{
                **self.scope,
                "category": self.categories + self.featured_categories,
            },
        )
        if not article:
            return {}

        return self._get_article_context(article)

    def get_latest_article(self):
        articles, _ = self.api.get_articles(**self.scope, per_page=1)
        if not articles:
            return {}

        return self._get_article_context(articles[0])

    def get_group(self, group_slug, page=1, category_slug=None):
        group = self.api.get_group(group_slug)
        if not group:
            return None

        articles, metadata = self._get_page(page, group=[group_slug])

        return {
            "current_page": page,
            "total_pages": metadata["total_pages"],
            "articles": articles,
            "group": group,
            "title": self.blog_title,
            "category": {"slug": category_slug},
        }

    def get_group_feed(self, group_slug, uri, path):
        group = self.api.get_group(group_slug)
        if not group:
            return None

        return self._feed(
            f"{group['name']} - {self.blog_title}", group=[group_slug]
        )

    def get_topic(self, topic_slug, page=1):
        # Topic pages are tag pages under another name. The CMS reads
        # repeated tag values as "any of", so the site's own tags cannot be
        # combined with the topic: the topic replaces them. The site's
        # categories and excluded tags still apply.
        articles, metadata = self._get_page(page, tag=[topic_slug])

        return {
            "current_page": page,
            "total_pages": metadata["total_pages"],
            "articles": articles,
            "title": self.blog_title,
        }

    def get_topic_feed(self, topic_slug, uri, path):
        tag = self.api.get_tag(topic_slug)
        if not tag:
            return None

        return self._feed(
            f"{tag['name']} - {self.blog_title}", tag=[topic_slug]
        )

    def get_events_and_webinars(self, page=1):
        # The CMS has no events or webinars categories.
        return {
            "current_page": page,
            "total_pages": 0,
            "articles": [],
            "title": self.blog_title,
        }

    def get_author(self, username, page=1):
        author = self.api.get_author(username)
        if not author:
            return None

        articles, metadata = self._get_page(page, author=username)

        return {
            "current_page": page,
            "total_pages": metadata["total_pages"],
            "articles": articles,
            "title": self.blog_title,
            "total_posts": metadata["total_posts"],
            "author": author,
        }

    def get_author_feed(self, username, uri, path):
        author = self.api.get_author(username)
        if not author:
            return None

        return self._feed(
            f"{author['name']} - {self.blog_title}", author=username
        )

    def get_latest_news(
        self, limit=3, tag_ids=None, group_ids=None, all_articles=False
    ):
        """JSON for the latest-news widgets. tag_ids and group_ids are
        slugs now; the names stay so callers keep working."""
        try:
            limit = int(limit)
            if limit < 1 or limit > 20:
                limit = 3
        except (TypeError, ValueError):
            limit = 3

        filters = {
            **self.scope,
            "tag": tag_ids or self.tags,
            "group": group_ids,
        }

        pinned = []
        if not all_articles:
            pinned, _ = self.api.get_articles(
                **filters, featured=True, per_page=1
            )
            filters["featured"] = False
            filters["exclude"] = [article["id"] for article in pinned]

        latest, _ = self.api.get_articles(**filters, per_page=limit)

        return {
            "latest_articles": [_with_embedded(a) for a in latest],
            "latest_pinned_articles": [_with_embedded(a) for a in pinned],
        }

    def get_archives(self, page=1, group="", month="", year="", category=""):
        filters = {}
        group_term = None
        if group:
            group_term = self.api.get_group(group)
            if not group_term:
                return None
            filters["group"] = [group]

        # Content-type categories are not in the CMS; see get_index.

        if year:
            try:
                year = int(year)
            except (TypeError, ValueError):
                flask.abort(400)
            if year < 2000 or year > 2100:
                flask.abort(400)
            if month:
                try:
                    month_num = int(month)
                except (TypeError, ValueError):
                    flask.abort(400)
                if month_num < 1 or month_num > 12:
                    flask.abort(404)
                filters["after"] = date(year, month_num, 1)
                filters["before"] = (
                    date(year + 1, 1, 1)
                    if month_num == 12
                    else date(year, month_num + 1, 1)
                )
            else:
                filters["after"] = date(year, 1, 1)
                filters["before"] = date(year + 1, 1, 1)

        articles, metadata = self._get_page(page, **filters)

        context = {
            "current_page": page,
            "total_pages": metadata["total_pages"],
            "articles": articles,
            "title": self.blog_title,
            "total_posts": metadata["total_posts"],
        }
        if group_term:
            context["group"] = group_term

        return context

    def get_tag(self, slug, page=1):
        tag = self.api.get_tag(slug)
        if not tag:
            return None

        # As on WordPress, a tag page ignores the site's own tag filter.
        # The site's categories and excluded tags still apply.
        articles, metadata = self._get_page(page, tag=[slug])

        return {
            "current_page": page,
            "total_pages": metadata["total_pages"],
            "total_posts": metadata["total_posts"],
            "articles": articles,
            "title": self.blog_title,
            "tag": tag,
        }

    def get_sitemap_entries(self):
        """Slug and last change of every post the site shows."""
        return self.api.get_sitemap_entries(**self.scope)

    def _get_page(self, page, **filters):
        """A page of the site's posts; 404 past the last page."""
        articles, metadata = self.api.get_articles(
            **{**self.scope, **filters}, page=page, per_page=self.per_page
        )
        if page > 1 and page > metadata["total_pages"]:
            flask.abort(404)

        return articles, metadata

    def _get_article_context(self, article):
        # A post from a featured-only category (e.g. announcements) is
        # readable but may not be in the site's scope, so related posts
        # must also include featured categories.
        related = self.api.get_related_articles(
            article["slug"],
            limit=4,
            **{
                **self.scope,
                "category": self.categories + self.featured_categories,
            },
        )

        content = article.get("content", {})
        if content.get("rendered"):
            content["rendered"] = convert_pull_quotes(content["rendered"])

        tags = article["tag_terms"]
        return {
            "article": article,
            "related_articles": related,
            "tags": tags,
            "is_in_series": any(
                tag["name"].startswith("sc:series") for tag in tags
            ),
        }

    def _feed(self, title, **filters):
        articles, _ = self.api.get_articles(
            **{**self.scope, **filters},
            per_page=FEED_LENGTH,
            with_body=True,
        )
        url_root = flask.request.url_root.rstrip("/")

        feed = FeedGenerator()
        feed.load_extension("dc")
        feed.generator("Python Feedgen")
        feed.title(title)
        feed.description(self.feed_description)
        feed.link(
            href=f"{url_root}/{flask.request.path.strip('/')}", rel="self"
        )

        for article in articles:
            entry = FeedEntry()
            entry.load_extension("dc")
            # feedgen XML-escapes its input. _to_article HTML-escapes the
            # title and excerpt for the templates, so undo that here or the
            # feed is escaped twice. The body is HTML from the CMS that is
            # never escaped, so it is passed through untouched.
            entry.title(html.unescape(article["title"]["rendered"]))
            entry.description(html.unescape(article["excerpt"]["rendered"]))
            entry.content(article["content"]["rendered"])
            if article["author"]:
                entry.dc.dc_creator(article["author"]["name"])
            entry.link(href=f"{url_root}/{self.blog_path}/{article['slug']}")
            entry.category(
                [
                    {"term": tag["slug"], "label": tag["name"]}
                    for tag in article["tag_terms"]
                ]
            )
            entry.published(f"{article['date_gmt']} GMT")
            entry.updated(f"{article['modified_gmt']} GMT")
            feed.add_entry(entry, order="append")

        return feed.rss_str()


def _with_embedded(article):
    """The latest-news script reads the image the WordPress way."""
    image = article["image"]
    return {
        **article,
        "_embedded": {"wp:featuredmedia": [image] if image else []},
    }
