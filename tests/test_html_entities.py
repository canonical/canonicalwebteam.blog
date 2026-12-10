# Standard library
import unittest
from unittest.mock import MagicMock, patch

# Packages
import requests

# Local
from canonicalwebteam.blog import Wordpress
from canonicalwebteam.blog.blog_api import BlogAPI
from canonicalwebteam.blog.wordpress import unescape_name


def _response(data):
    response = MagicMock()
    response.json.return_value = data
    return response


class TestUnescapeName(unittest.TestCase):
    def test_decodes_entities_in_name(self):
        item = {"name": "Cloud &amp; server &#8211; news"}

        self.assertEqual(unescape_name(item)["name"], "Cloud & server – news")

    def test_leaves_other_values_alone(self):
        self.assertIsNone(unescape_name(None))
        self.assertEqual(unescape_name({}), {})
        self.assertEqual(unescape_name({"name": None}), {"name": None})


class TestWordpressNames(unittest.TestCase):
    def setUp(self):
        self.api = Wordpress(session=requests.Session())

    def test_get_tag_by_slug_decodes_name(self):
        with patch.object(
            self.api,
            "request",
            return_value=_response([{"name": "AI &amp; ML"}]),
        ):
            tag = self.api.get_tag_by_slug("ai-ml")

        self.assertEqual(tag["name"], "AI & ML")

    def test_get_tag_by_slug_decodes_tag_page_name(self):
        # canonical/canonical.com#3183: /blog/tag/security-compliance
        with patch.object(
            self.api,
            "request",
            return_value=_response([{"name": "security &amp; compliance"}]),
        ):
            tag = self.api.get_tag_by_slug("security-compliance")

        self.assertEqual(tag["name"], "security & compliance")

    def test_get_categories_decodes_names(self):
        with patch.object(
            self.api,
            "request",
            return_value=_response(
                [{"name": "Cloud &amp; server"}, {"name": "Desktop"}]
            ),
        ):
            categories = self.api.get_categories()

        self.assertEqual(
            [c["name"] for c in categories], ["Cloud & server", "Desktop"]
        )

    def test_get_user_by_id_decodes_name(self):
        with patch.object(
            self.api,
            "request",
            return_value=_response({"name": "Se&#769;bastien"}),
        ):
            user = self.api.get_user_by_id(1)

        self.assertEqual(user["name"], "Sébastien")


class TestArticleNames(unittest.TestCase):
    def setUp(self):
        self.api = BlogAPI(
            session=requests.Session(), use_image_template=False
        )

    def test_transform_article_decodes_embedded_names(self):
        article = {
            "excerpt": {"rendered": "<p>Hello</p>"},
            "yoast_head_json": {"description": "What&#8217;s new"},
            "_embedded": {
                "author": [{"name": "O&#8217;Brien"}],
                "wp:term": [
                    [{"name": "Cloud &amp; server"}],
                    [
                        {"name": "AI &amp; ML"},
                        {"name": "security &amp; compliance"},
                    ],
                    [],
                    [{"name": "Kernel &amp; drivers"}],
                ],
            },
        }

        article = self.api._transform_article(article)

        self.assertEqual(article["author"]["name"], "O’Brien")
        self.assertEqual(article["display_category"]["name"], "Cloud & server")
        self.assertEqual(article["group"]["name"], "Kernel & drivers")
        # The tag chips on the article page come from wp:term[1]
        self.assertEqual(
            [t["name"] for t in article["_embedded"]["wp:term"][1]],
            ["AI & ML", "security & compliance"],
        )
        self.assertEqual(article["meta_description"], "What’s new")


if __name__ == "__main__":
    unittest.main()
