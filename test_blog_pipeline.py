#!/usr/bin/env python3
"""Tests for the strict PDH WordPress/WooCommerce blog gate and budget."""
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main()
