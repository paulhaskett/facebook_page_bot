"""
WooCommerce product scraper for Facebook Page Manager.
Detects WooCommerce sites and scrapes product data.
"""

import re
import json
import urllib.request
import urllib.error
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup

USER_AGENT = "Mozilla/5.0 (compatible; PDHProductBot/1.0)"


def fetch_html(url, timeout=10):
    """Fetch HTML from a URL with safety limits."""
    if not url:
        return None
    if not url.startswith("http"):
        url = "https://" + url
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(200 * 1024)  # 200KB limit
            return data.decode("utf-8", errors="ignore")
    except Exception:
        return None


def detect_woocommerce(url):
    """Check if a website uses WooCommerce. Returns True/False."""
    html = fetch_html(url)
    if not html:
        return False

    soup = BeautifulSoup(html, "html.parser")

    # Check for WooCommerce-specific markers
    woocommerce_signals = [
        'woocommerce', 'wc-block-grid__product', 'add_to_cart_button',
        'product_type_simple', 'woocommerce-product-gallery',
        'wp-json/wc/v3/', '/wp-content/plugins/woocommerce/',
        'data-product_id', 'data-product_sku',
    ]
    text_lower = html.lower()
    for signal in woocommerce_signals:
        if signal in text_lower:
            return True

    # Check for /shop/ link
    for a in soup.find_all("a", href=True):
        href = a["href"].lower()
        if "/shop" in href or "/products" in href:
            return True

    # Try the shop page directly — some only show WooCommerce markers there
    shop_url = find_shop_page(url)
    if shop_url:
        shop_html = fetch_html(shop_url)
        if shop_html:
            shop_text = shop_html.lower()
            for signal in woocommerce_signals:
                if signal in shop_text:
                    return True

    return False


def find_shop_page(url):
    """Try to find the shop/products page URL."""
    html = fetch_html(url)
    if not html:
        return None

    soup = BeautifulSoup(html, "html.parser")
    base_domain = urlparse(url).netloc

    # Look for common shop page links
    shop_keywords = ["shop", "products", "store", "all-products"]
    for a in soup.find_all("a", href=True):
        href = a["href"]
        href_lower = href.lower()
        for kw in shop_keywords:
            if kw in href_lower:
                # Make sure it's on the same domain
                parsed = urlparse(href)
                if not parsed.netloc or parsed.netloc == base_domain:
                    return urljoin(url, href)

    # Try common paths
    for path in ["/shop/", "/products/", "/store/", "/product/"]:
        test_url = urljoin(url, path)
        html = fetch_html(test_url)
        if html and not html.startswith("<!DOCTYPE html>"):
            # Some servers return empty or redirect for non-existent paths
            pass
        if html and len(html) > 500:
            soup = BeautifulSoup(html, "html.parser")
            # Check it has product-like content, not just a 404 page
            title_tag = soup.find("title")
            if title_tag and any(kw in title_tag.get_text().lower() for kw in ["404", "page not found"]):
                continue
            return test_url

    return None


def scrape_products_from_shop(shop_url, max_products=10, depth=0):
    """Scrape product listing from a shop page. Returns list of product URLs.
    Follows category pages if no direct product links found."""
    if depth > 2:  # prevent infinite recursion
        return []

    html = fetch_html(shop_url)
    if not html:
        return []

    soup = BeautifulSoup(html, "html.parser")
    product_urls = []
    base_domain = urlparse(shop_url).netloc

    # Try various WooCommerce product link patterns
    for a in soup.find_all("a", href=True):
        href = a["href"]
        parsed = urlparse(href)

        # Must be same domain or relative
        if parsed.netloc and parsed.netloc != base_domain:
            continue

        # Check for product URL patterns
        path = parsed.path.lower()
        if any(p in path for p in ["/product/", "/products/"]) and not any(p in path for p in ["cart", "checkout", "my-account"]):
            full_url = urljoin(shop_url, href)
            # Skip the shop listing page itself
            if full_url.rstrip('/') == shop_url.rstrip('/'):
                continue
            if full_url not in product_urls:
                product_urls.append(full_url)

    # If no direct products found, follow category/subcategory links
    if not product_urls:
        category_urls = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            parsed = urlparse(href)
            if parsed.netloc and parsed.netloc != base_domain:
                continue
            path = parsed.path.lower()
            if any(p in path for p in ["/product-category/", "/product_cat/", "/category/product/"]) and \
               not any(p in path for p in ["cart", "checkout", "my-account"]):
                full_url = urljoin(shop_url, href)
                if full_url not in category_urls:
                    category_urls.append(full_url)

        # Also try finding categories in WooCommerce product grid
        if not category_urls:
            # Look for subcategory links in WooCommerce loop
            for li in soup.find_all("li", class_=lambda c: c and "product-category" in str(c)):
                a_tag = li.find("a")
                if a_tag and a_tag.get("href"):
                    full_url = urljoin(shop_url, a_tag["href"])
                    if full_url not in category_urls:
                        category_urls.append(full_url)

        # Recurse into each category, up to max_products
        for cat_url in category_urls:
            if len(product_urls) >= max_products:
                break
            remaining = max_products - len(product_urls)
            cat_products = scrape_products_from_shop(cat_url, remaining, depth + 1)
            for url in cat_products:
                if url not in product_urls:
                    product_urls.append(url)
                    if len(product_urls) >= max_products:
                        break

    return product_urls[:max_products]


def scrape_product_page(product_url):
    """Scrape a single WooCommerce product page for details.
    Returns dict with name, description, price, image_url, url."""
    html = fetch_html(product_url)
    if not html:
        return None

    soup = BeautifulSoup(html, "html.parser")
    product = {
        "url": product_url,
        "name": "",
        "description": "",
        "short_description": "",
        "price": "",
        "image_url": "",
    }

    # Product title
    title_el = soup.find("h1", class_=re.compile(r"product_title|entry-title"))
    if not title_el:
        title_el = soup.find("h1")
    if title_el:
        product["name"] = title_el.get_text(strip=True)

    # Price
    price_el = soup.find("span", class_=re.compile(r"price|woocommerce-Price-amount"))
    if price_el:
        raw = price_el.get_text(strip=True)
        # Clean up duplicate text
        parts = [p.strip() for p in raw.split() if p.strip()]
        product["price"] = " ".join(dict.fromkeys(parts))  # deduplicate preserving order
    # Also check .summary .price
    if not product["price"]:
        summary = soup.find("div", class_="summary")
        if summary:
            price_el = summary.find(class_=re.compile(r"price|amount"))
            if price_el:
                product["price"] = price_el.get_text(strip=True)

    # Description
    desc_div = soup.find("div", class_=re.compile(r"woocommerce-Tabs-panel--description|description_tab"))
    if desc_div:
        product["description"] = desc_div.get_text(strip=True)[:500]

    # Short description (often under the title on product pages)
    short_desc = soup.find("div", class_=re.compile(r"woocommerce-product-details__short-description"))
    if short_desc:
        product["short_description"] = short_desc.get_text(strip=True)[:300]

    # Product image
    # Try WooCommerce post thumbnail
    img = soup.find("img", class_=re.compile(r"wp-post-image|attachment-woocommerce_thumbnail|product-image"))
    if not img:
        # Try any large image in the product gallery
        img = soup.find("div", class_="woocommerce-product-gallery__wrapper")
        if img:
            img = img.find("img")
    if not img:
        img = soup.find("img", class_=re.compile(r"attachment-large|size-large"))
    if not img:
        # Fallback: first image with reasonable size
        for candidate in soup.find_all("img"):
            src = candidate.get("src", "")
            if "logo" not in src.lower() and "icon" not in src.lower() and "avatar" not in src.lower():
                img = candidate
                break
    if img:
        src = img.get("src") or img.get("data-src") or ""
        # Prefer larger images
        product["image_url"] = urljoin(product_url, src)

    # Fallback: if no name found, use page title
    if not product["name"]:
        title_tag = soup.find("title")
        if title_tag:
            product["name"] = title_tag.get_text(strip=True)

    return product


def generate_product_posts(website_url, max_products=6):
    """Main entry point. Detects WooCommerce, scrapes products,
    and returns list of dicts suitable for the content pool.
    Each dict: {name, message, content_type, product_data}"""
    products = []

    # Step 1: Find shop page (try regardless of homepage detection)
    print(f"  Checking {website_url} for shop...")
    shop_url = find_shop_page(website_url)
    is_woo = detect_woocommerce(website_url)

    if is_woo:
        print(f"  WooCommerce confirmed on homepage")
    elif shop_url:
        # Check if the shop page itself has WooCommerce markers
        print(f"  Not confirmed on homepage, checking shop page...")
        shop_html = fetch_html(shop_url)
        is_woo = shop_html and any(s in shop_html.lower() for s in
            ['woocommerce', 'add_to_cart', 'product_type', 'data-product_id',
             '/wp-content/plugins/woocommerce/'])
        if is_woo:
            print(f"  WooCommerce confirmed on shop page")

    if not is_woo:
        print(f"  No WooCommerce detected for this site")
        return []

    # Step 2: Ensure we have a shop page
    if not shop_url:
        print(f"  Could not find shop page")
        return []

    print(f"  Shop page: {shop_url}")

    # Step 3: Get product URLs
    product_urls = scrape_products_from_shop(shop_url, max_products)
    if not product_urls:
        print(f"  No products found on shop page")
        return []

    print(f"  Found {len(product_urls)} products, scraping details...")

    # Step 4: Scrape each product
    for i, url in enumerate(product_urls):
        print(f"    Product {i+1}/{len(product_urls)}: {url}")
        data = scrape_product_page(url)
        if data and data.get("name"):
            products.append(data)

    print(f"  Scraped {len(products)} products")
    return products
