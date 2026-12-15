# Standard library
import xml.etree.ElementTree as ET
from unittest import TestCase
from unittest.mock import MagicMock

# Packages
import flask
import requests

# Local
from canonicalwebteam.blog import CmsBlogAPI, CmsBlogViews

API_URL = "https://cms.example.com/api/v3/blog"
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"


def make_post(slug="maas", **fields):
    return {
        "id": 7,
        "slug": slug,
        "title": "MAAS & <friends>",
        "excerpt": "Bare metal.",
        "publish_date": "2026-01-02T10:00:00Z",
        "updated_at": "2026-01-03T11:00:00Z",
        "featured": False,
        "author": {
            "slug": "jane",
            "name": "Jane",
            "job_title": "PM",
            "bio": "Hi",
            "photo": None,
        },
        "featured_image": {
            "url": "http://localhost:8000/media/a.png",
            "width": 1280,
            "height": 720,
            "alt": "A",
        },
        "categories": [{"slug": "canonical-blog", "name": "Canonical"}],
        "groups": [{"slug": "cloud", "name": "Cloud"}],
        "tags": [{"slug": "maas", "name": "MAAS"}],
        **fields,
    }


def response(body, status=200):
    result = MagicMock()
    result.json.return_value = body
    result.status_code = status
    if status >= 400:
        error = requests.exceptions.HTTPError(response=result)
        result.raise_for_status.side_effect = error
    return result


class TestCmsBlogAPI(TestCase):
    def setUp(self):
        self.session = MagicMock()
        self.api = CmsBlogAPI(session=self.session, api_url=API_URL)

    def test_api_url_is_required(self):
        with self.assertRaises(TypeError):
            CmsBlogAPI(session=self.session)

        for api_url in ["", "   ", None]:
            with self.subTest(api_url=api_url):
                with self.assertRaises(ValueError):
                    CmsBlogAPI(session=self.session, api_url=api_url)

    def test_api_url_trailing_slash_is_ignored(self):
        api = CmsBlogAPI(session=self.session, api_url=f"{API_URL}/ ")
        self.session.get.return_value = response({"count": 0, "items": []})

        api.get_articles()

        self.assertEqual(
            self.session.get.call_args.args[0], f"{API_URL}/posts/"
        )

    def test_get_articles_pages_and_filters(self):
        self.session.get.return_value = response(
            {"count": 25, "items": [make_post()]}
        )

        articles, metadata = self.api.get_articles(
            page=2,
            per_page=12,
            category=["canonical-blog"],
            tag=[],
            featured=False,
            author=None,
        )

        self.session.get.assert_called_once_with(
            f"{API_URL}/posts/",
            params={
                "category": ["canonical-blog"],
                "featured": "false",
                "limit": 12,
                "offset": 12,
            },
            timeout=10,
        )
        self.assertEqual(metadata, {"total_posts": 25, "total_pages": 3})
        self.assertEqual(articles[0]["slug"], "maas")

    def test_page_size_is_capped_at_the_api_maximum(self):
        self.session.get.return_value = response({"count": 0, "items": []})

        self.api.get_articles(per_page=50)

        params = self.session.get.call_args.kwargs["params"]
        self.assertEqual(params["limit"], 20)

    def test_articles_with_body_ask_for_include_body(self):
        self.session.get.return_value = response(
            {
                "count": 1,
                "items": [make_post(body_html="<p>Hi</p>")],
            }
        )

        articles, _ = self.api.get_articles(with_body=True)

        self.session.get.assert_called_once_with(
            f"{API_URL}/posts/",
            params={"limit": 12, "offset": 0, "include": "body"},
            timeout=10,
        )
        self.assertEqual(articles[0]["content"]["rendered"], "<p>Hi</p>")

    def test_article_keeps_the_template_shape(self):
        self.session.get.return_value = response(
            make_post(body_html="<p>Hi</p>", search_description="")
        )

        article = self.api.get_article("maas")

        self.assertEqual(
            article["title"]["rendered"], "MAAS &amp; &lt;friends&gt;"
        )
        self.assertEqual(article["excerpt"]["raw"], "Bare metal. […]")
        self.assertEqual(article["date"], "2 January 2026")
        self.assertEqual(article["date_gmt"], "2026-01-02T10:00:00")
        self.assertEqual(article["modified_gmt"], "2026-01-03T11:00:00")
        self.assertEqual(article["tags"], ["maas"])
        self.assertEqual(article["group"]["slug"], "cloud")
        self.assertEqual(article["author"]["slug"], "jane")
        self.assertIn("96", article["author"]["avatar_urls"])
        self.assertEqual(article["content"]["rendered"], "<p>Hi</p>")
        self.assertEqual(article["meta_description"], "Bare metal. […]")

    def test_search_description_is_the_meta_description(self):
        self.session.get.return_value = response(
            make_post(search_description="Find out about MAAS")
        )

        article = self.api.get_article("maas")

        self.assertEqual(article["meta_description"], "Find out about MAAS")

    def test_article_is_scoped_by_filters(self):
        self.session.get.return_value = response(make_post())

        self.api.get_article("maas", category=["canonical-blog"])

        self.session.get.assert_called_once_with(
            f"{API_URL}/posts/maas/",
            params={"category": ["canonical-blog"]},
            timeout=10,
        )

    def test_related_articles_use_the_related_endpoint(self):
        self.session.get.return_value = response([make_post(slug="juju")])

        related = self.api.get_related_articles(
            "maas", limit=4, category=["canonical-blog"]
        )

        self.session.get.assert_called_once_with(
            f"{API_URL}/posts/maas/related/",
            params={"category": ["canonical-blog"], "limit": 4},
            timeout=10,
        )
        self.assertEqual([article["slug"] for article in related], ["juju"])

    def test_sitemap_entries_are_scoped(self):
        entries = [{"slug": "maas", "updated_at": "2026-01-02T10:00:00Z"}]
        self.session.get.return_value = response(entries)

        self.assertEqual(
            self.api.get_sitemap_entries(category=["canonical-blog"]),
            entries,
        )
        self.session.get.assert_called_once_with(
            f"{API_URL}/sitemap/",
            params={"category": ["canonical-blog"]},
            timeout=10,
        )

    def test_author_without_a_photo_gets_the_default_avatar(self):
        self.session.get.return_value = response(
            {
                "slug": "jane",
                "name": "Jane",
                "job_title": "PM",
                "bio": "Hi",
                "photo": None,
            }
        )

        author = self.api.get_author("jane")

        self.assertEqual(
            author["avatar_urls"]["96"],
            "https://secure.gravatar.com/avatar/?s=96&d=mm",
        )

    def test_the_default_avatar_is_configurable(self):
        api = CmsBlogAPI(
            session=self.session,
            api_url=API_URL,
            default_avatar_url="https://example.com/avatar.png",
        )
        self.session.get.return_value = response(
            {
                "slug": "jane",
                "name": "Jane",
                "job_title": "",
                "bio": "",
                "photo": None,
            }
        )

        author = api.get_author("jane")

        self.assertEqual(
            author["avatar_urls"]["24"], "https://example.com/avatar.png"
        )

    def test_local_images_skip_cloudinary(self):
        self.session.get.return_value = response(make_post(body_html=""))

        image = self.api.get_article("maas")["image"]

        self.assertNotIn("cloudinary", image["rendered"])
        self.assertIn("http://localhost:8000/media/a.png", image["rendered"])

    def test_private_hosts_are_configurable(self):
        api = CmsBlogAPI(
            session=self.session,
            api_url=API_URL,
            private_hosts={"cms.internal"},
        )
        post = make_post(body_html="")
        post["featured_image"]["url"] = "https://cms.internal/media/a.png"
        self.session.get.return_value = response(post)

        image = api.get_article("maas")["image"]

        self.assertNotIn("cloudinary", image["rendered"])
        self.assertIn("https://cms.internal/media/a.png", image["rendered"])

    def test_public_images_use_cloudinary(self):
        post = make_post(body_html='<img src="https://cdn.example/b.png">')
        post["featured_image"]["url"] = "https://cdn.example/a.png"
        self.session.get.return_value = response(post)

        article = self.api.get_article("maas")

        self.assertIn("res.cloudinary.com", article["image"]["rendered"])
        self.assertIn("res.cloudinary.com", article["content"]["rendered"])

    def test_missing_article_is_empty(self):
        self.session.get.return_value = response({}, status=404)

        self.assertEqual(self.api.get_article("nope"), {})

    def test_missing_term_is_empty(self):
        self.session.get.return_value = response({}, status=404)

        self.assertEqual(self.api.get_tag("nope"), {})
        self.assertEqual(self.api.get_group("nope"), {})
        self.assertEqual(self.api.get_author("nope"), {})

    def test_empty_excerpt_stays_empty(self):
        self.session.get.return_value = response(
            make_post(excerpt="", search_description="")
        )

        article = self.api.get_article("maas")

        self.assertEqual(article["excerpt"]["raw"], "")
        self.assertEqual(article["meta_description"], "")

    def test_empty_excerpt_uses_the_search_description(self):
        self.session.get.return_value = response(
            make_post(excerpt="", search_description="About MAAS")
        )

        self.assertEqual(
            self.api.get_article("maas")["meta_description"], "About MAAS"
        )

    def test_slugs_cannot_change_the_path_or_query(self):
        self.session.get.return_value = response({}, status=404)

        self.api.get_article("a/b?c=d#e")
        self.api.get_tag("a/../b")

        urls = [call.args[0] for call in self.session.get.call_args_list]
        self.assertEqual(
            urls,
            [
                f"{API_URL}/posts/a%2Fb%3Fc%3Dd%23e/",
                f"{API_URL}/tags/a%2F..%2Fb/",
            ],
        )

    def test_validation_errors_are_not_treated_as_missing(self):
        self.session.get.return_value = response({}, status=422)

        with self.assertRaises(requests.exceptions.HTTPError):
            self.api.get_article("maas")

    def test_server_errors_reach_the_blueprint(self):
        self.session.get.return_value = response({}, status=500)

        with self.assertRaises(requests.exceptions.HTTPError):
            self.api.get_article("maas")


class TestCmsBlogViews(TestCase):
    def setUp(self):
        self.app = flask.Flask(__name__)
        self.api = MagicMock()
        self.api.get_articles.return_value = (
            [{"id": 1, "image": None}],
            {"total_pages": 2, "total_posts": 13},
        )
        self.views = CmsBlogViews(
            api=self.api,
            categories=["canonical-blog"],
            featured_categories=["announcements"],
            excluded_tags=["not-ubuntu"],
            per_page=12,
        )

    def test_index_features_from_featured_categories(self):
        with self.app.test_request_context():
            context = self.views.get_index()

        featured_call, list_call = self.api.get_articles.call_args_list
        self.assertEqual(
            featured_call.kwargs["category"],
            ["canonical-blog", "announcements"],
        )
        self.assertTrue(featured_call.kwargs["featured"])
        self.assertEqual(list_call.kwargs["category"], ["canonical-blog"])
        self.assertEqual(list_call.kwargs["exclude"], [1])
        self.assertEqual(list_call.kwargs["tag_exclude"], ["not-ubuntu"])
        self.assertEqual(context["total_pages"], 2)

    def test_later_pages_do_not_query_the_featured_panel(self):
        with self.app.test_request_context():
            self.views.get_index(page=2)

        _, kwargs = self.api.get_articles.call_args
        self.assertNotIn("featured", kwargs)

    def test_index_scope_is_passed_to_every_page(self):
        with self.app.test_request_context():
            self.views.get_index(page=2)

        _, kwargs = self.api.get_articles.call_args
        self.assertEqual(kwargs["tag_exclude"], ["not-ubuntu"])
        self.assertEqual(kwargs["page"], 2)

    def test_page_past_the_end_is_not_found(self):
        with self.app.test_request_context():
            with self.assertRaises(Exception) as raised:
                self.views.get_tag("maas", page=3)

        self.assertEqual(raised.exception.code, 404)

    def test_unknown_tag_is_none(self):
        self.api.get_tag.return_value = {}

        self.assertIsNone(self.views.get_tag("nope"))

    def test_tag_page_filters_by_the_tag_and_keeps_the_site_scope(self):
        self.api.get_tag.return_value = {"slug": "maas", "name": "MAAS"}

        with self.app.test_request_context():
            self.views.get_tag("maas")

        kwargs = self.api.get_articles.call_args.kwargs
        self.assertEqual(kwargs["tag"], ["maas"])
        self.assertEqual(kwargs["category"], ["canonical-blog"])
        self.assertEqual(kwargs["tag_exclude"], ["not-ubuntu"])

    def test_topic_page_filters_by_the_topic(self):
        with self.app.test_request_context():
            CmsBlogViews(api=self.api, tags=["snapcraft-io"]).get_topic("maas")

        self.assertEqual(
            self.api.get_articles.call_args.kwargs["tag"], ["maas"]
        )

    def test_bad_archive_dates_are_client_errors(self):
        for kwargs, code in [
            ({"year": "abc"}, 400),
            ({"year": "1"}, 400),
            ({"year": "2025", "month": "99"}, 404),
            ({"year": "2025", "month": "x"}, 400),
        ]:
            with self.subTest(kwargs=kwargs):
                with self.app.test_request_context():
                    with self.assertRaises(Exception) as raised:
                        self.views.get_archives(**kwargs)
                self.assertEqual(raised.exception.code, code)

    def test_bad_latest_news_limit_falls_back_to_the_default(self):
        for limit in ["abc", "0", "-3", "500", None]:
            with self.subTest(limit=limit):
                self.api.get_articles.reset_mock()

                self.views.get_latest_news(limit=limit, all_articles=True)

                kwargs = self.api.get_articles.call_args.kwargs
                self.assertEqual(kwargs["per_page"], 3)

    def test_archives_month_range(self):
        with self.app.test_request_context():
            self.views.get_archives(year="2025", month="12")

        kwargs = self.api.get_articles.call_args.kwargs
        self.assertEqual(str(kwargs["after"]), "2025-12-01")
        self.assertEqual(str(kwargs["before"]), "2026-01-01")

    def test_archives_whole_year_range(self):
        with self.app.test_request_context():
            self.views.get_archives(year="2025")

        kwargs = self.api.get_articles.call_args.kwargs
        self.assertEqual(str(kwargs["after"]), "2025-01-01")
        self.assertEqual(str(kwargs["before"]), "2026-01-01")

    def test_latest_news_takes_slugs_and_keeps_wordpress_image_shape(self):
        result = self.views.get_latest_news(
            tag_ids=["maas"], group_ids=["cloud"], limit="3"
        )

        pinned_call, latest_call = self.api.get_articles.call_args_list
        self.assertEqual(pinned_call.kwargs["tag"], ["maas"])
        self.assertEqual(latest_call.kwargs["group"], ["cloud"])
        self.assertEqual(latest_call.kwargs["exclude"], [1])
        self.assertFalse(latest_call.kwargs["featured"])
        self.assertEqual(
            result["latest_articles"][0]["_embedded"],
            {"wp:featuredmedia": []},
        )

    def test_latest_news_all_articles_returns_one_list(self):
        result = self.views.get_latest_news(limit=3, all_articles=True)

        self.api.get_articles.assert_called_once()
        _, kwargs = self.api.get_articles.call_args
        self.assertNotIn("featured", kwargs)
        self.assertEqual(result["latest_pinned_articles"], [])
        self.assertEqual(len(result["latest_articles"]), 1)

    def test_sitemap_entries_use_the_site_scope(self):
        self.api.get_sitemap_entries.return_value = [{"slug": "maas"}]

        self.assertEqual(self.views.get_sitemap_entries(), [{"slug": "maas"}])
        self.api.get_sitemap_entries.assert_called_once_with(
            category=["canonical-blog"],
            tag=[],
            tag_exclude=["not-ubuntu"],
        )

    def test_article_reads_featured_only_categories(self):
        self.api.get_article.return_value = {}

        with self.app.test_request_context():
            self.views.get_article("pinned")

        self.api.get_article.assert_called_once_with(
            "pinned",
            category=["canonical-blog", "announcements"],
            tag=[],
            tag_exclude=["not-ubuntu"],
        )

    def test_related_articles_include_featured_only_categories(self):
        article = {"slug": "pinned", "content": {}, "tag_terms": []}
        self.api.get_related_articles.return_value = []

        with self.app.test_request_context():
            self.views._get_article_context(article)

        kwargs = self.api.get_related_articles.call_args.kwargs
        self.assertEqual(
            kwargs["category"], ["canonical-blog", "announcements"]
        )

    def test_related_articles_stay_in_scope(self):
        article = {
            "slug": "maas",
            "content": {},
            "tag_terms": [{"slug": "maas", "name": "MAAS"}],
        }
        self.api.get_article.return_value = {}
        self.api.get_articles.return_value = (
            [article],
            {"total_pages": 1, "total_posts": 1},
        )
        self.api.get_related_articles.return_value = []

        with self.app.test_request_context():
            context = CmsBlogViews(
                api=self.api, tags=["snapcraft-io"]
            )._get_article_context(article)

        self.api.get_related_articles.assert_called_once_with(
            "maas",
            limit=4,
            category=[],
            tag=["snapcraft-io"],
            tag_exclude=[],
        )
        self.assertEqual(context["article"], article)


class TestFeeds(TestCase):
    def setUp(self):
        self.app = flask.Flask(__name__)
        self.session = MagicMock()
        self.api = CmsBlogAPI(session=self.session, api_url=API_URL)
        self.views = CmsBlogViews(
            api=self.api,
            categories=["canonical-blog"],
            blog_title="Canonical blog",
        )

    def cms_post(self, **fields):
        return make_post(**{"body_html": "<p>Hi</p>", **fields})

    def test_index_feed_renders_the_cms_articles(self):
        self.session.get.return_value = response(
            {"count": 1, "items": [self.cms_post()]}
        )

        with self.app.test_request_context("/blog/feed"):
            rss = self.views.get_index_feed(uri="", path="/blog/feed")

        rss = rss.decode()
        # Feeds XML-escape once, not twice.
        self.assertIn("<title>MAAS &amp; &lt;friends&gt;</title>", rss)
        self.assertIn("<dc:creator>Jane</dc:creator>", rss)
        self.assertIn("<category>MAAS</category>", rss)
        self.assertIn("/blog/maas", rss)

    def test_feed_text_round_trips_through_the_xml(self):
        """What a feed reader decodes equals what the CMS sent."""
        body = "<p>Use <code>&lt;div&gt;</code> and Fish &amp; Chips</p>"
        self.session.get.return_value = response(
            {
                "count": 1,
                "items": [
                    self.cms_post(
                        title="Fish & Chips <b>",
                        excerpt="A & B",
                        body_html=body,
                    )
                ],
            }
        )

        with self.app.test_request_context("/blog/feed"):
            rss = self.views.get_index_feed(uri="", path="/blog/feed")

        item = ET.fromstring(rss).find("./channel/item")
        content = item.find(f"{{{CONTENT_NS}}}encoded").text
        self.assertEqual(item.find("title").text, "Fish & Chips <b>")
        self.assertEqual(item.find("description").text, "A & B")
        # Not unescaped: &lt;div&gt; must stay a code sample, not a tag.
        self.assertEqual(content, body)

    def test_index_feed_asks_for_bodies(self):
        self.session.get.return_value = response({"count": 0, "items": []})

        with self.app.test_request_context("/blog/feed"):
            self.views.get_index_feed(uri="", path="/blog/feed")

        params = self.session.get.call_args.kwargs["params"]
        self.assertEqual(params["include"], "body")

    def test_group_feed_is_none_for_an_unknown_group(self):
        self.api.session.get.return_value = response({}, status=404)

        self.assertIsNone(self.views.get_group_feed("nope", uri="", path=""))

    def test_topic_feed_names_the_tag(self):
        responses = [
            response({"slug": "maas", "name": "MAAS", "description": ""}),
            response({"count": 1, "items": [self.cms_post()]}),
        ]
        self.api.session.get.side_effect = responses

        with self.app.test_request_context("/blog/topic/maas/feed"):
            rss = self.views.get_topic_feed("maas", uri="", path="")

        self.assertIn("<title>MAAS - Canonical blog</title>", rss.decode())
