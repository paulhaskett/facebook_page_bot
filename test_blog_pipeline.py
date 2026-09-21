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
            "title": "WooCommerce checkout update", "url": "https://example.test/post"
        }))
        self.assertTrue(blog_to_fb.is_pdh_wordpress_woocommerce_article({
            "title": "WordPress backup plugin guide", "url": "https://example.test/post"
        }))
        self.assertTrue(blog_to_fb.is_pdh_wordpress_woocommerce_article({
            "title": "Improving a Woo shop with better product pages",
            "blog": "WooCommerce Blog", "url": "https://example.test/post"
        }))

    def test_generic_topics_are_rejected(self):
        for title in (
            "How to choose web hosting", "Local SEO tips for small businesses",
            "AI tools for marketing teams", "Small business social media trends",
            "Website security checklist", "How to improve your CSS",
        ):
            with self.subTest(title=title):
                self.assertFalse(blog_to_fb.is_pdh_wordpress_woocommerce_article({
                    "title": title, "url": "https://example.test/post"
                }))

    def test_bare_ecommerce_needs_wordpress_context(self):
        self.assertFalse(blog_to_fb.is_pdh_wordpress_woocommerce_article({
            "title": "The future of ecommerce in 2026", "url": "https://example.test/post"
        }))
        self.assertTrue(blog_to_fb.is_pdh_wordpress_woocommerce_article({
            "title": "The future of ecommerce in 2026", "categories": ["WooCommerce"],
            "url": "https://example.test/post"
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
            {"id": i, "title": "WordPress update %s" % i,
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
