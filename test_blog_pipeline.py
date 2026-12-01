#!/usr/bin/env python3
"""Tests for the strict PDH WordPress/WooCommerce blog gate and budget."""
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import call, patch

MODULE_PATH = Path(__file__).parent / "scripts" / "blog-to-fb.py"
spec = importlib.util.spec_from_file_location("blog_to_fb", MODULE_PATH)
assert spec and spec.loader
blog_to_fb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(blog_to_fb)


class BlogPipelineTests(unittest.TestCase):
    def test_wordpress_and_woocommerce_articles_are_allowed(self):
        self.assertTrue(blog_to_fb.is_pdh_wordpress_woocommerce_article({
            "title": "WordPress backup checklist for small business owners",
            "url": "https://example.test/post"
        }))
        self.assertTrue(blog_to_fb.is_pdh_wordpress_woocommerce_article({
            "title": "WooCommerce checkout tips to reduce abandoned orders",
            "url": "https://example.test/post"
        }))
        self.assertTrue(blog_to_fb.is_pdh_wordpress_woocommerce_article({
            "title": "Improving a WooCommerce shop with better product pages for customers",
            "blog": "WooCommerce Blog", "url": "https://example.test/post"
        }))

    def test_generic_topics_are_rejected(self):
        for title in (
            "How to choose web hosting", "AI tools for marketing teams",
            "Small business social media trends", "Website security checklist",
            "How to improve your CSS",
        ):
            with self.subTest(title=title):
                self.assertFalse(blog_to_fb.is_pdh_wordpress_woocommerce_article({
                    "title": title, "url": "https://example.test/post"
                }))

    def test_bare_ecommerce_needs_owner_context(self):
        self.assertFalse(blog_to_fb.is_pdh_wordpress_woocommerce_article({
            "title": "The future of ecommerce in 2026", "url": "https://example.test/post"
        }))
        self.assertFalse(blog_to_fb.is_pdh_wordpress_woocommerce_article({
            "title": "The future of ecommerce in 2026", "categories": ["WooCommerce"],
            "url": "https://example.test/post"
        }))
        self.assertTrue(blog_to_fb.is_pdh_wordpress_woocommerce_article({
            "title": "The future of ecommerce: reducing abandoned checkout for small shops",
            "categories": ["WooCommerce"], "url": "https://example.test/post"
        }))

    def test_owner_facing_articles_are_allowed(self):
        for article in (
            {"title": "How to make your small business website bring in more enquiries",
             "url": "https://example.test/website-enquiries"},
            {"title": "What a slow WooCommerce checkout costs an online shop",
             "url": "https://example.test/checkout"},
            {"title": "Website backup checklist for small business owners",
             "url": "https://example.test/backup"},
            {"title": "How to check whether your WordPress business website is accessible",
             "url": "https://example.test/accessibility"},
        ):
            with self.subTest(title=article["title"]):
                self.assertTrue(blog_to_fb.is_pdh_wordpress_woocommerce_article(article))

    def test_developer_and_plugin_content_is_rejected(self):
        for article in (
            {"title": "Best WordPress plugins for developers", "url": "https://example.test/plugins"},
            {"title": "WooCommerce developer API changes", "url": "https://example.test/api"},
            {"title": "Build a custom WordPress block with JavaScript", "url": "https://example.test/block"},
            {"title": "New WordPress theme framework release", "url": "https://example.test/theme"},
            {"title": "CSS performance techniques for frontend developers", "url": "https://example.test/css"},
        ):
            with self.subTest(title=article["title"]):
                self.assertFalse(blog_to_fb.is_pdh_wordpress_woocommerce_article(article))

    def test_wordpress_mention_alone_is_not_enough(self):
        self.assertFalse(blog_to_fb.is_pdh_wordpress_woocommerce_article({
            "title": "WordPress platform release notes", "url": "https://example.test/release"
        }))

    def test_competitor_theme_builder_content_is_rejected(self):
        for article in (
            {"title": "Divi 5 accessibility bundle", "url": "https://example.test/divi"},
            {"title": "Elegant Themes releases new Divi layouts", "url": "https://example.test/post"},
            {"title": "Elementor design toolkit for WordPress", "url": "https://example.test/post"},
        ):
            with self.subTest(title=article["title"]):
                self.assertFalse(
                    blog_to_fb.is_pdh_wordpress_woocommerce_article(article)
                )

    def test_budget_selects_at_most_three_articles(self):
        articles = [
            {"id": i, "title": "WordPress backup advice for small business owners %s" % i,
             "url": "https://example.test/%s" % i, "categories": ["WordPress"],
             "_priority": 5 - (i % 3)}
            for i in range(1, 5)
        ]
        selected = blog_to_fb.select_pdh_articles_with_budget(articles)
        self.assertEqual(len(selected), 3)
        self.assertEqual([a["id"] for a in selected], [3, 1, 4])

    def test_budget_has_no_eligible_articles_for_generic_content(self):
        selected = blog_to_fb.select_pdh_articles_with_budget([
            {"id": 1, "title": "Generic hosting advice", "url": "https://example.test/1"}
        ])
        self.assertEqual(selected, [])

    def test_owner_facing_monitoring_survives_developer_taxonomy(self):
        article = {
            "title": "SiteWon monitors WordPress sites and fixes site-health problems",
            "categories": ["Developers", "Website Management", "WordPress Plugins"],
            "url": "https://wpmayor.com/sitewon-wordpress-site-monitoring/",
            "_priority": 5,
        }
        self.assertTrue(blog_to_fb.is_pdh_wordpress_woocommerce_article(article))

    def test_pre_release_notice_is_not_an_owner_advice_candidate(self):
        article = {
            "title": "WordPress 7.2 Release Candidate 3",
            "categories": ["Development", "Releases"],
            "url": "https://wordpress.org/news/2026/11/wordpress-7-2-release-candidate-3/",
            "_priority": 5,
        }
        self.assertFalse(blog_to_fb.is_pdh_wordpress_woocommerce_article(article))

    def test_owner_actionable_topics_rank_ahead_of_release_news(self):
        articles = [
            {"id": "release", "title": "WordPress 7.2 Release Candidate 3",
             "categories": ["Development", "Releases"], "_priority": 5},
            {"id": "event", "title": "Join the WordPress 7.2 Release Celebration Livestream",
             "categories": ["Events"], "_priority": 5},
            {"id": "monitoring", "title": "SiteWon monitors WordPress sites and fixes site-health problems",
             "categories": ["Developers", "Website Management", "WordPress Plugins"], "_priority": 5},
            {"id": "personas", "title": "How to build ecommerce buyer personas that improve product pages",
             "url": "https://woocommerce.com/posts/example-buyer-personas-online-store/",
             "_priority": 5},
            {"id": "backup", "title": "WordPress backup checklist for small business owners",
             "_priority": 5},
        ]
        selected = blog_to_fb.select_pdh_articles_with_budget(articles)
        self.assertEqual([article["id"] for article in selected],
                         ["monitoring", "personas", "backup"])

    def test_llm_valid_empty_response_is_completed_review(self):
        class Response:
            status_code = 200

            @staticmethod
            def json():
                return {"choices": [{"message": {"content": '{"posts": []}'}}]}

        article = {
            "id": 2095,
            "title": "SiteWon monitors WordPress sites and fixes site-health problems",
            "categories": ["Developers", "WordPress Plugins"],
            "url": "https://wpmayor.com/sitewon-wordpress-site-monitoring/",
            "_priority": 5,
        }
        with patch.object(blog_to_fb.requests, "post", return_value=Response()) as request:
            result = blog_to_fb.llm_process_batch([article], "PDH Web Development", "test-key")
        self.assertTrue(result.ok)
        self.assertEqual(result.posts, [])
        prompt = request.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertIn("Feed categories (noisy metadata", prompt)
        self.assertIn("do not reject an otherwise relevant article solely", prompt)

    def test_llm_normalizes_string_article_ids(self):
        class Response:
            status_code = 200

            @staticmethod
            def json():
                return {"choices": [{"message": {"content":
                    '{"posts": [{"id": "2095", "post": "Check your WordPress site health regularly."}]}'
                }}]}

        article = {"id": 2095, "title": "WordPress site monitoring", "_priority": 5}
        with patch.object(blog_to_fb.requests, "post", return_value=Response()):
            result = blog_to_fb.llm_process_batch([article], "PDH Web Development", "test-key")
        self.assertTrue(result.ok)
        self.assertEqual(len(result.posts), 1)
        self.assertEqual(result.posts[0][0], 2095)

    def test_llm_http_error_is_retryable_failure(self):
        class Response:
            status_code = 503

            @staticmethod
            def json():
                return {"error": {"message": "temporary provider failure"}}

        article = {"id": 2095, "title": "WordPress site monitoring", "_priority": 5}
        with patch.object(blog_to_fb.requests, "post", return_value=Response()):
            result = blog_to_fb.llm_process_batch([article], "PDH Web Development", "test-key")
        self.assertFalse(result.ok)
        self.assertEqual(result.posts, [])
        self.assertIn("HTTP 503", result.reason)

    def test_valid_empty_editorial_result_marks_batch_read(self):
        result = blog_to_fb.BatchResult(ok=True, posts=[])
        articles = [{"id": 2095}, {"id": 2086}]
        with patch.object(blog_to_fb, "bw") as read_article:
            blog_to_fb.mark_reviewed_articles_read(articles, result)
        self.assertEqual(read_article.call_args_list, [
            call(["read", "2095"]),
            call(["read", "2086"]),
        ])

    def test_failed_editorial_request_leaves_batch_retryable(self):
        result = blog_to_fb.BatchResult(ok=False, posts=[], reason="temporary API error")
        with patch.object(blog_to_fb, "bw") as read_article:
            blog_to_fb.mark_reviewed_articles_read([{"id": 2095}], result)
        read_article.assert_not_called()


if __name__ == "__main__":
    unittest.main()
