"""
Website style scraper for Facebook Page Manager dashboard.
Extracts brand colours, fonts, and style from client websites.
"""

import re
import json
import urllib.request
import urllib.error
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup


def fetch_html(url, timeout=10):
    """Fetch HTML from a URL with safety limits."""
    if not url:
        return None

    if not url.startswith("http"):
        url = "https://" + url

    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (compatible; PDHStyleBot/1.0)"
        })
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            # Limit to 200KB to avoid memory issues
            data = resp.read(200 * 1024)
            return data.decode("utf-8", errors="ignore")
    except Exception:
        return None


def extract_colours_from_css(css_text):
    """Extract hex and rgb colours from CSS text."""
    colours = {}

    # Find all hex colours
    hex_matches = re.findall(r'#(?:[0-9a-fA-F]{3}){1,2}\b', css_text)
    for c in hex_matches:
        c_lower = c.lower()
        if c_lower not in ('#fff', '#ffffff', '#000', '#000000', '#ccc', '#333'):
            colours[c_lower] = colours.get(c_lower, 0) + 1

    # Find rgb/rgba colours
    rgb_matches = re.findall(r'rgb[a]?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)', css_text)
    for r, g, b in rgb_matches:
        hex_val = f"#{int(r):02x}{int(g):02x}{int(b):02x}"
        if hex_val not in ('#fff', '#ffffff', '#000', '#000000'):
            colours[hex_val] = colours.get(hex_val, 0) + 1

    return colours


def extract_fonts_from_css(css_text):
    """Extract font-family values from CSS."""
    fonts = set()
    matches = re.findall(r'font-family\s*:\s*([^;]+)', css_text)
    for m in matches:
        # Clean up — take the first font in the stack
        font = m.strip().split(",")[0].strip().strip("'\"").lower()
        # Skip generic/system fonts and CSS variable garbage
        skip = {
            'sans-serif', 'serif', 'monospace', 'cursive', 'fantasy',
            'system-ui', 'arial', 'helvetica', 'times', 'georgia',
            'verdana', 'tahoma', 'trebuchet', 'inherit', 'initial',
            'unset', 'revert', 'ui-sans-serif', 'ui-monospace',
            'ui-rounded', 'ui-serif', '-apple-system', 'blinkmacsystemfont',
            'segoe ui', 'roboto', 'oxygen', 'ubuntu', 'cantarell',
        }
        if font and font not in skip and not font.startswith('__') and not font.startswith('var(') and len(font) > 2 and not font.startswith('.'):
            fonts.add(font)
    return list(fonts)


def score_colours(colours):
    """Score and rank colours to find the brand palette.

    Returns dict with primary, secondary, accent, background, text colours.
    """
    if not colours:
        return None

    # Sort by frequency
    sorted_colours = sorted(colours.items(), key=lambda x: x[1], reverse=True)

    def is_dark(hex_colour):
        """Check if a colour is dark."""
        h = hex_colour.lstrip('#')
        if len(h) == 3:
            h = h[0]*2 + h[1]*2 + h[2]*2
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
        return luminance < 0.4

    def is_light(hex_colour):
        """Check if a colour is light."""
        h = hex_colour.lstrip('#')
        if len(h) == 3:
            h = h[0]*2 + h[1]*2 + h[2]*2
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
        return luminance > 0.7

    def is_neutral(hex_colour):
        """Check if a colour is grey/neutral."""
        h = hex_colour.lstrip('#')
        if len(h) == 3:
            h = h[0]*2 + h[1]*2 + h[2]*2
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return abs(r - g) < 30 and abs(g - b) < 30

    # Categorise colours
    dark_colours = [c for c, _ in sorted_colours if is_dark(c) and not is_neutral(c)]
    light_colours = [c for c, _ in sorted_colours if is_light(c) and not is_neutral(c)]
    accent_colours = [c for c, _ in sorted_colours if not is_dark(c) and not is_light(c) and not is_neutral(c)]
    dark_neutrals = [c for c, _ in sorted_colours if is_dark(c) and is_neutral(c)]
    light_neutrals = [c for c, _ in sorted_colours if is_light(c) and is_neutral(c)]

    result = {}

    # Primary: most frequent non-neutral colour (prefer darker for text, or accent)
    if accent_colours:
        result["primary"] = accent_colours[0]
    elif dark_colours:
        result["primary"] = dark_colours[0]
    elif sorted_colours:
        result["primary"] = sorted_colours[0][0]
    else:
        result["primary"] = "#1a1a2e"

    # Secondary: second most frequent different colour
    remaining = [c for c, _ in sorted_colours if c != result["primary"]]
    if remaining:
        result["secondary"] = remaining[0]
    else:
        result["secondary"] = result["primary"]

    # Accent: a bright/vibrant colour for CTAs and highlights
    if len(accent_colours) > 1:
        result["accent"] = accent_colours[1] if accent_colours[0] == result["primary"] else accent_colours[0]
    elif light_colours:
        result["accent"] = light_colours[0]
    else:
        result["accent"] = result["secondary"]

    # Background: prefer light neutral or white
    if light_neutrals:
        result["background"] = light_neutrals[0]
    elif light_colours:
        result["background"] = light_colours[0]
    else:
        result["background"] = "#ffffff"

    # Text: prefer dark
    if dark_neutrals:
        result["text"] = dark_neutrals[0]
    elif dark_colours:
        result["text"] = dark_colours[0] if dark_colours[0] != result["primary"] else (dark_colours[1] if len(dark_colours) > 1 else "#1a1a2e")
    else:
        result["text"] = "#1a1a2e"

    return result


def extract_style_from_website(url):
    """Main function: extract brand style from a website URL.

    Returns a dict with:
    - colours: {primary, secondary, accent, background, text}
    - fonts: [list of detected fonts]
    - logo_url: URL of the logo image if found
    - site_name: name from meta/title
    - style_vibe: detected style (minimal, corporate, playful, elegant, bold)
    """
    html = fetch_html(url)
    if not html:
        return None

    soup = BeautifulSoup(html, "html.parser")

    result = {
        "colours": {},
        "fonts": [],
        "logo_url": None,
        "site_name": "",
        "style_vibe": "clean",
        "source_url": url,
    }

    # Extract site name
    og_site = soup.find("meta", property="og:site_name")
    if og_site:
        result["site_name"] = og_site.get("content", "")
    if not result["site_name"]:
        title = soup.find("title")
        if title:
            result["site_name"] = title.get_text().split("|")[0].split("-")[0].strip()

    # Find logo
    # Common logo patterns
    for img in soup.find_all("img"):
        src = (img.get("src") or img.get("data-src") or "").lower()
        alt = (img.get("alt") or "").lower()
        cls = " ".join(img.get("class", [])).lower()
        img_id = (img.get("id") or "").lower()

        if any(term in src + alt + cls + img_id for term in ["logo", "brand", "site-logo", "navbar-logo"]):
            result["logo_url"] = urljoin(url, img.get("src") or img.get("data-src", ""))
            break

    # Also check for logo in link rel
    if not result["logo_url"]:
        icon_link = soup.find("link", rel=re.compile(r"icon|apple-touch-icon", re.I))
        if icon_link:
            result["logo_url"] = urljoin(url, icon_link.get("href", ""))

    # Collect all CSS — inline styles, style tags, and linked stylesheets
    all_css = ""

    # Inline styles
    for tag in soup.find_all(style=True):
        all_css += tag["style"] + " "

    # Style tags
    for style_tag in soup.find_all("style"):
        all_css += style_tag.get_text() + " "

    # Try to fetch a few linked stylesheets (limit to 3 for speed)
    css_links = []
    for link in soup.find_all("link", rel="stylesheet"):
        href = link.get("href")
        if href:
            css_links.append(urljoin(url, href))

    for css_url in css_links[:3]:
        try:
            req = urllib.request.Request(css_url, headers={
                "User-Agent": "Mozilla/5.0 (compatible; PDHStyleBot/1.0)"
            })
            with urllib.request.urlopen(req, timeout=5) as resp:
                css_data = resp.read(50 * 1024).decode("utf-8", errors="ignore")
                all_css += css_data + " "
        except Exception:
            pass

    # Also check meta theme-color
    theme_color = soup.find("meta", attrs={"name": "theme-color"})
    if theme_color:
        tc = theme_color.get("content", "")
        if tc:
            all_css += f" color: {tc} "

    # Extract colours and fonts
    colours = extract_colours_from_css(all_css)
    result["colours"] = score_colours(colours) or {
        "primary": "#1a1a2e",
        "secondary": "#16213e",
        "accent": "#00d4aa",
        "background": "#ffffff",
        "text": "#1a1a2e",
    }
    result["fonts"] = extract_fonts_from_css(all_css)

    # Detect style vibe from CSS patterns
    css_lower = all_css.lower()
    if any(w in css_lower for w in ["border-radius: 0", "sharp", "angular"]):
        result["style_vibe"] = "bold"
    elif any(w in css_lower for w in ["gradient", "shadow", "blur", "glow"]):
        result["style_vibe"] = "modern"
    elif any(w in css_lower for w in ["serif", "elegant", "luxury", "premium"]):
        result["style_vibe"] = "elegant"
    elif any(w in css_lower for w in ["rounded", "soft", "friendly", "warm"]):
        result["style_vibe"] = "friendly"
    else:
        result["style_vibe"] = "clean"

    # If colours look wrong (too many neutrals, missing accent), flag for manual review
    if not result["colours"].get("accent") or result["colours"]["accent"] == result["colours"]["primary"]:
        result["needs_review"] = True

    return result


def get_default_style():
    """Return a default style for clients without a website."""
    return {
        "colours": {
            "primary": "#1a1a2e",
            "secondary": "#16213e",
            "accent": "#00d4aa",
            "background": "#ffffff",
            "text": "#1a1a2e",
        },
        "fonts": [],
        "logo_url": None,
        "site_name": "",
        "style_vibe": "clean",
        "source_url": "",
    }


if __name__ == "__main__":
    # Test with PDH website
    import sys
    test_url = sys.argv[1] if len(sys.argv) > 1 else "https://pdhwebdevelopment.com"
    print(f"Scraping style from: {test_url}")
    style = extract_style_from_website(test_url)
    if style:
        print(json.dumps(style, indent=2))
    else:
        print("Failed to fetch website")
