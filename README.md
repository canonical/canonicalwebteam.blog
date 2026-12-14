# Canonical blog extension

This extension allows you to add a simple frontend section to your flask app. All the articles
are pulled from [Canonical's Wordpress back-end](https://admin.insights.ubuntu.com/wp-admin/) through the JSON API.

This extension provides a blueprint with 3 routes:

- "/": that returns the list of articles
- "/<slug>": the article page
- "/feed": provides a RSS feed for the page.

## Installation

To install this extension as a requirement in your project, you can use PIP;

```bash
pip3 install canonicalwebteam.blog
```

See also the documentation for [pip install](https://pip.pypa.io/en/stable/reference/pip_install/).

## Usage

### Local development

For local development, it's best to test this module with one of our website projects like [ubuntu.com](https://github.com/canonical-web-and-design/ubuntu.com/). For more information, follow [this guide (internal only)](https://discourse.canonical.com/t/how-to-run-our-python-modules-for-local-development/308).

#### How to run tests?
- Create a virtual environment 
- Install required python dependencies from test-requirements.txt
- Activate virtual environment and run `python3 -m unittest discover tests`

#### How to lint :
- To check python lint `python3 -m flake8 canonicalwebteam setup.py && python3 -m black --line-length 79 --check canonicalwebteam setup.py`
- To run python reformatting `python3 -m flake8 canonicalwebteam setup.py && python3 -m black --line-length 79 canonicalwebteam setup.py`

    
### Templates

The module expects HTML templates at `blog/index.html`, `blog/article.html`, `blog/blog-card.html`, `blog/archives.html`, `blog/upcoming.html` and `blog/author.html`.

An example of these templates can be found at https://github.com/canonical-websites/jp.ubuntu.com/tree/master/templates/blog.

### Usage

In your app you can then do the following:

```python3
import flask
import talisker.requests
from flask_reggie import Reggie
from canonicalwebteam.blog import BlogViews, build_blueprint, BlogAPI

app = flask.Flask(__name__)
Reggie().init_app(app)
session = talisker.requests.get_session()

blog = build_blueprint(
    BlogViews(
        api=BlogAPI(session=session),
    )
)
app.register_blueprint(blog, url_prefix="/blog")
```

You can customise the blog through the following optional arguments:

```python3
blog = build_blueprint(
    BlogViews(
        blog_title="Blog",
        blog_path="blog",
        tag_ids=[1, 12, 112],
        excluded_tags=[26, 34],
        category_ids=[4877],
        featured_category_ids=[4881],
        per_page=12,
        feed_description="The Ubuntu Blog Feed",
        api=BlogAPI(
            session=session,
            use_image_template=True,
            thumbnail_width=330,
            thumbnail_height=185,
        ),
    )
)
```

`category_ids` scopes the whole blog to one or more categories: it is ANDed into
every query, including article detail and related articles, so a post outside it
returns 404.

`featured_category_ids` is ORed into the featured articles query and the
single-article lookup. Use it
to surface pinned posts from a category the site does not otherwise carry — for
example `ubuntu.com/blog` featuring pinned announcements. Because the main article
list keeps the narrower `category_ids` scope, such a post leaves the page once a
newer pinned post displaces it from the featured panel, rather than descending
into the list. The single-article lookup honours it so the featured link does not
404; related articles stay scoped to `category_ids`.

### Reading posts from the sites CMS

Since 8.0.0 the blog can read its posts from the sites CMS (Wagtail)
instead of WordPress. Swap the two classes; the blueprint, routes and
template context stay the same:

```python3
from canonicalwebteam.blog import CmsBlogAPI, CmsBlogViews, build_blueprint

blog = build_blueprint(
    CmsBlogViews(
        api=CmsBlogAPI(
            session=session,
            api_url="https://cms.example.com/api/v3/blog",
        ),
        categories=["canonical-blog"],
        featured_categories=["announcements"],
        tags=[],
        excluded_tags=["not-ubuntu"],
        per_page=16,
    )
)
```

Every filter uses slugs, not WordPress IDs. In templates, `article.tags` is
a list of tag slugs (`{% if "maas" in article.tags %}`), and authors and
groups are told apart by `slug`. Each list filter matches any of its values.

`api_url` is required: there is no default CMS address, so a missing
setting fails at start-up instead of calling the wrong host. `CmsBlogAPI`
also takes `timeout` (default 10 seconds), `default_avatar_url`
(used for authors without a photo) and `private_hosts` (hosts whose images
skip Cloudinary; `localhost` and `127.0.0.1` by default). Feeds ask the CMS
for bodies with `include=body`; there is no separate feed endpoint.

Differences from the WordPress backend:

- Content-type categories (webinars, events, case studies) are not in the
  CMS: `?category=` filters are ignored and `/events-and-webinars` is empty.
- There is no page-status filter: the CMS only serves live, public posts.
- Tag and topic pages show posts with that tag. The CMS reads repeated `tag`
  values as "any of", so a site's own `tags` scope cannot be combined with
  them: the tag replaces it. Categories and excluded tags still apply.
- An HTTP error from the CMS other than 404 (or a WordPress pagination 400)
  is shown as a 502 rather than a 500. This applies to both backends.
- There is no `article.display_category`, so templates show their default
  label, and no `article.author.id`.
- Images are the CMS's original files. They still go through Cloudinary,
  except files on `private_hosts` (localhost by default), which Cloudinary
  cannot fetch.
- `get_sitemap_entries()` returns each post's slug and last change, for a
  sitemap of only the site's own posts. `CmsBlogViews` does not build the
  XML; each site keeps its own sitemap views.

The WordPress classes are unchanged, so a site can switch back.

## Testing

All tests can be run with `./setup.py test`.

### Regenerating Fixtures

All API calls are caught with [VCR](https://vcrpy.readthedocs.io/en/latest/) and saved as fixtures in the `fixtures` directory. If the API updates, all fixtures can easily be updated by just removing the `fixtures` directory and rerunning the tests.

To do this run `rm -rf fixtures && ./setup.py test`.
