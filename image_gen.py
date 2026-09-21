"""
Tron/Matrix style image generator for Facebook Page Manager.
Dark backgrounds with neon green, circuit board patterns, scanlines.
Text remains highly readable — neon on dark, not the other way round.
"""

import os
import math
import random
import hashlib
import urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

# Image dimensions for Facebook
FB_SQUARE = (1080, 1080)

# Cache directory
CACHE_DIR = Path(os.path.join(os.path.dirname(__file__), "static", "generated_images"))
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Logo cache directory
LOGO_DIR = Path(os.path.join(os.path.dirname(__file__), "static", "logos"))
LOGO_DIR.mkdir(parents=True, exist_ok=True)


def _download_logo(client_name, website_url, page_id=None, page_token=None):
    """Try to download client logo from Facebook page profile pic, then website.
    Returns path to cached logo or None."""
    if not website_url:
        return None
    cache_path = LOGO_DIR / f"{client_name.lower().replace(' ', '_')}.png"
    if cache_path.exists():
        return str(cache_path)
    
    # Try Facebook page profile picture first (most reliable)
    if page_id and page_token:
        fb_url = f"https://graph.facebook.com/{page_id}/picture?type=large&access_token={page_token}"
        try:
            req = urllib.request.Request(fb_url, headers={
                "User-Agent": "Mozilla/5.0",
            })
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = resp.read()
                if len(data) > 500:
                    with open(cache_path, "wb") as f:
                        f.write(data)
                    try:
                        from PIL import Image
                        Image.open(cache_path).verify()
                        print(f"  Downloaded logo from Facebook page profile pic")
                        return str(cache_path)
                    except Exception:
                        cache_path.unlink(missing_ok=True)
        except Exception:
            pass
    
    base_domain = urllib.request.urlparse(website_url).netloc
    candidates = [
        f"https://{base_domain}/images/logo.png",
        f"https://{base_domain}/logo.png",
        f"https://{base_domain}/logo.jpg",
        f"https://{base_domain}/opengraph-image.png",
        f"https://{base_domain}/og-image.png",
        f"https://{base_domain}/og.jpg",
        f"https://{base_domain}/images/logo.jpg",
        f"https://{base_domain}/img/logo.png",
        f"https://{base_domain}/img/logo.jpg",
        f"https://{base_domain}/assets/logo.png",
        f"https://{base_domain}/favicon.ico",
    ]
    for url in candidates:
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            })
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = resp.read()
                if len(data) < 100:
                    continue
                # Quick validation: check content-type header
                ct = resp.headers.get("Content-Type", "")
                if "image" not in ct and "icon" not in ct:
                    continue
                # Save and validate with PIL
                with open(cache_path, "wb") as f:
                    f.write(data)
                try:
                    from PIL import Image
                    Image.open(cache_path).verify()
                    print(f"  Downloaded logo from {url}")
                    return str(cache_path)
                except Exception:
                    cache_path.unlink(missing_ok=True)
                    continue
        except Exception:
            continue
    return None


def _overlay_logo_on_image(img, logo_path):
    """Overlay a faded logo watermark centered on the background.
    Returns the modified image (in-place)."""
    if not logo_path or not os.path.exists(logo_path):
        return img
    try:
        logo = Image.open(logo_path).convert("RGBA")
        # Resize to ~70% of canvas width
        target_w = int(img.width * 0.7) if img.width < img.height else int(img.height * 0.7)
        ratio = target_w / logo.width
        target_h = int(logo.height * ratio)
        if target_h > img.height * 0.7:
            ratio = (img.height * 0.7) / logo.height
            target_w = int(logo.width * ratio)
            target_h = int(logo.height * ratio)
        logo = logo.resize((target_w, target_h), Image.LANCZOS)
        
        # Create a faded version — ~70% transparent
        faded = Image.new("RGBA", logo.size, (0, 0, 0, 0))
        for y in range(logo.height):
            for x in range(logo.width):
                r, g, b, a = logo.getpixel((x, y))
                # Only process non-transparent pixels
                if a > 0:
                    faded.putpixel((x, y), (r, g, b, int(a * 0.15)))
        
        # Center on canvas
        x = (img.width - target_w) // 2
        y = (img.height - target_h) // 2
        
        if faded.mode == "RGBA":
            img.paste(faded, (x, y), faded)
        else:
            img.paste(faded, (x, y))
    except Exception as e:
        print(f"  Logo watermark failed: {e}")
    return img


def hex_to_rgb(hex_colour):
    h = hex_colour.lstrip('#')
    if len(h) == 3:
        h = h[0]*2 + h[1]*2 + h[2]*2
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))


def draw_circuit_background(draw, img, colours, width, height):
    """Draw a faint circuit board / motherboard pattern as background."""
    bg = hex_to_rgb(colours.get("background", "#1b1b1b"))
    accent = hex_to_rgb(colours.get("accent", "#00ff00"))
    secondary = hex_to_rgb(colours.get("secondary", "#737373"))

    # Fill background
    draw.rectangle([0, 0, width, height], fill=bg)

    # Draw faint grid lines (like a PCB)
    grid_colour = (accent[0] // 12, accent[1] // 12, accent[2] // 12)  # Very faint
    grid_spacing = 60
    for x in range(0, width, grid_spacing):
        draw.line([(x, 0), (x, height)], fill=grid_colour, width=1)
    for y in range(0, height, grid_spacing):
        draw.line([(0, y), (width, y)], fill=grid_colour, width=1)

    # Draw circuit traces — horizontal and vertical lines with right angles
    trace_colour = (accent[0] // 8, accent[1] // 8, accent[2] // 8)
    random.seed(42)  # Consistent pattern

    for _ in range(25):
        x = random.randint(50, width - 50)
        y = random.randint(50, height - 50)
        # Draw an L-shaped trace or straight line
        direction = random.choice(["h", "v", "l"])
        length = random.randint(40, 150)
        if direction == "h":
            draw.line([(x, y), (min(x + length, width - 20), y)], fill=trace_colour, width=2)
        elif direction == "v":
            draw.line([(x, y), (x, min(y + length, height - 20))], fill=trace_colour, width=2)
        else:  # L-shape
            mid_x = min(x + length // 2, width - 20)
            draw.line([(x, y), (mid_x, y)], fill=trace_colour, width=2)
            draw.line([(mid_x, y), (mid_x, min(y + length // 2, height - 20))], fill=trace_colour, width=2)

    # Draw small solder pads (dots at intersections)
    pad_colour = (accent[0] // 6, accent[1] // 6, accent[2] // 6)
    for _ in range(40):
        cx = random.randint(30, width - 30)
        cy = random.randint(30, height - 30)
        r = random.randint(2, 4)
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=pad_colour)

    # Draw a few IC chip outlines
    chip_colour = (secondary[0] // 4, secondary[1] // 4, secondary[2] // 4)
    for _ in range(4):
        cx = random.randint(100, width - 100)
        cy = random.randint(100, height - 100)
        w = random.randint(30, 60)
        h = random.randint(20, 40)
        draw.rectangle([cx - w//2, cy - h//2, cx + w//2, cy + h//2],
                       outline=chip_colour, width=1)
        # Pins on the chip
        pin_colour = (accent[0] // 10, accent[1] // 10, accent[2] // 10)
        for pin_offset in range(-w//2 + 5, w//2, 5):
            draw.rectangle([cx + pin_offset, cy - h//2 - 3, cx + pin_offset + 2, cy - h//2],
                           fill=pin_colour)
            draw.rectangle([cx + pin_offset, cy + h//2, cx + pin_offset + 2, cy + h//2 + 3],
                           fill=pin_colour)


def draw_scanlines(img, colours, width, height, opacity=15):
    """Draw subtle horizontal scanlines across the image."""
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)
    for y in range(0, height, 3):
        overlay_draw.line([(0, y), (width, y)], fill=(0, 0, 0, opacity), width=1)
    img.paste(Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB"), (0, 0))


def draw_glow_text(draw, text, x, y, font, glow_colour, text_colour, glow_radius=3):
    """Draw text with a neon glow effect."""
    # Draw glow layers (offset in each direction)
    for offset in range(glow_radius, 0, -1):
        alpha = int(80 / offset)
        glow = (glow_colour[0], glow_colour[1], glow_colour[2])
        for dx in range(-offset, offset + 1):
            for dy in range(-offset, offset + 1):
                if abs(dx) + abs(dy) <= offset + 1:
                    draw.text((x + dx, y + dy), text, fill=glow, font=font)
    # Draw the actual text on top
    draw.text((x, y), text, fill=text_colour, font=font)


def draw_accent_line(draw, colours, x1, y1, x2, y2, width=2):
    """Draw a glowing accent line."""
    accent = hex_to_rgb(colours.get("accent", "#00ff00"))
    # Faint glow
    for i in range(3, 0, -1):
        glow = (accent[0] // (4 * i), accent[1] // (4 * i), accent[2] // (4 * i))
        draw.line([(x1, y1), (x2, y2)], fill=glow, width=width + i * 2)
    # Main line
    draw.line([(x1, y1), (x2, y2)], fill=accent, width=width)


def _wrap_text(text, font, max_width, draw):
    """Wrap text to fit within a given width."""
    words = text.split()
    lines = []
    current_line = ""
    for word in words:
        test_line = f"{current_line} {word}".strip()
        bbox = draw.textbbox((0, 0), test_line, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current_line = test_line
        else:
            if current_line:
                lines.append(current_line)
            current_line = word
    if current_line:
        lines.append(current_line)
    return lines


def _get_fonts():
    """Load fonts, falling back to defaults."""
    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ]
    font_bold = font_regular = None
    for fp in font_paths:
        if os.path.exists(fp):
            if "Bold" in fp or "bold" in fp:
                font_bold = fp
            else:
                font_regular = fp
            if font_bold and font_regular:
                break
    if not font_bold:
        font_bold = font_regular
    if not font_regular:
        font_regular = font_bold
    try:
        f_title = ImageFont.truetype(font_bold, 48) if font_bold else ImageFont.load_default()
        f_body = ImageFont.truetype(font_regular, 34) if font_regular else ImageFont.load_default()
        f_small = ImageFont.truetype(font_regular, 26) if font_regular else ImageFont.load_default()
        f_tag = ImageFont.truetype(font_bold, 22) if font_bold else ImageFont.load_default()
        f_huge = ImageFont.truetype(font_bold, 72) if font_bold else ImageFont.load_default()
    except Exception:
        f_title = f_body = f_small = f_tag = f_huge = ImageFont.load_default()
    return f_title, f_body, f_small, f_tag, f_huge


def _truncate_for_image(text, max_chars=350):
    """Truncate text to fit nicely on an image card.

    Caps at *max_chars*, ending at a sentence boundary (., ?, !)
    followed by space, newline, or end-of-string so the message never looks cut off.
    Returns the truncated text (or full text if short enough).
    """
    if len(text) <= max_chars:
        return text
    # Find best sentence boundary within limit
    trimmed = text[:max_chars]
    # Try to find last sentence-ending punctuation followed by space or newline
    for sep in (". ", ".\n", "? ", "?\n", "! ", "!\n", ".\r", "?\r", "!\r"):
        idx = trimmed.rfind(sep)
        if idx > len(trimmed) // 2:  # only use if past halfway point
            # Include the punctuation but not the trailing space/newline
            return trimmed[:idx + 1]
    # Also try period at end of trimmed text (no suffix)
    if trimmed.endswith(".") or trimmed.endswith("!") or trimmed.endswith("?"):
        return trimmed
    # If no sentence boundary, end at last space
    space = trimmed.rfind(" ")
    if space > len(trimmed) // 2:
        return trimmed[:space] + "..."
    # Last resort: hard cut
    return trimmed.rstrip() + "..."


def generate_post_image(client_name, message, brand_style, content_type="general",
                         output_path=None, template="auto", website=None,
                         page_id=None, page_token=None, product_image_url=None,
                         product_price=None):
    """Generate a branded Tron/Matrix style post image.
    Optionally overlays the client logo (from FB page pic or website)."""
    # Truncate long messages so the image always looks good.
    # The Facebook caption (passed separately in run_client.py) keeps the full text.
    message = _truncate_for_image(message)
    colours = brand_style.get("colours") or {
        "primary": "#00ff00", "secondary": "#737373", "accent": "#00ff00",
        "background": "#1b1b1b", "text": "#e1e1e1",
    }
    site_name = brand_style.get("site_name", client_name)
    vibe = brand_style.get("style_vibe", "clean")

    if template == "auto":
        template_map = {
            "tech_tip": "tip_card", "promo": "promo",
            "engagement": "poll", "story": "quote", "myth": "tip_card",
            "product": "product",
        }
        template = template_map.get(content_type, "minimal")

    width, height = FB_SQUARE

    # Special handling for product posts — use product image as background
    if template == "product" and product_image_url:
        img = _create_product_background(product_image_url, width, height,
                                          client_name, website, page_id, page_token)
        if not img:
            # Fallback to Tron style if product image fails
            img = Image.new("RGB", (width, height), hex_to_rgb(colours["background"]))
            draw = ImageDraw.Draw(img)
            draw_circuit_background(draw, img, colours, width, height)
        else:
            draw = ImageDraw.Draw(img)
        # Add scanlines for both product and fallback
        draw_scanlines(img, colours, width, height, opacity=10)
    else:
        img = Image.new("RGB", (width, height), hex_to_rgb(colours["background"]))
        draw = ImageDraw.Draw(img)

        # Draw circuit board background
        draw_circuit_background(draw, img, colours, width, height)

        # Add scanlines
        draw_scanlines(img, colours, width, height, opacity=12)

        # Overlay faded logo watermark (before text)
        if website:
            logo_path = _download_logo(client_name, website, page_id=page_id, page_token=page_token)
            if logo_path:
                _overlay_logo_on_image(img, logo_path)

    # Get fonts
    font_title, font_body, font_small, font_tag, font_huge = _get_fonts()

    # Colours for text
    neon = hex_to_rgb(colours["accent"])  # Bright neon for headings
    text_col = hex_to_rgb(colours["text"])  # Light text for body
    dim = hex_to_rgb(colours["secondary"])  # Dim for footer

    # Draw template-specific content
    if template == "tip_card":
        _draw_tron_tip_card(draw, img, width, height, colours, site_name, message,
                            font_title, font_body, font_small, font_tag, font_huge, neon, text_col, dim)
    elif template == "promo":
        _draw_tron_promo(draw, img, width, height, colours, site_name, message,
                         font_title, font_body, font_small, font_tag, font_huge, neon, text_col, dim)
    elif template == "quote":
        _draw_tron_quote(draw, img, width, height, colours, site_name, message,
                         font_title, font_body, font_small, font_tag, font_huge, neon, text_col, dim)
    elif template == "poll":
        _draw_tron_poll(draw, img, width, height, colours, site_name, message,
                        font_title, font_body, font_small, font_tag, font_huge, neon, text_col, dim)
    elif template == "product":
        _draw_tron_product(draw, img, width, height, colours, site_name, message,
                            font_title, font_body, font_small, font_tag, font_huge, neon, text_col, dim,
                            product_price=product_price, vibe=vibe)
    else:
        _draw_tron_minimal(draw, img, width, height, colours, site_name, message,
                           font_title, font_body, font_small, font_tag, font_huge, neon, text_col, dim)

    if not output_path:
        msg_hash = hashlib.md5(message.encode()).hexdigest()[:12]
        output_path = str(CACHE_DIR / f"{client_name.lower().replace(' ', '_')}_{msg_hash}.png")

    img.save(output_path, "PNG", quality=95)
    return output_path


def _create_product_background(product_image_url, width, height,
                                client_name, website, page_id, page_token):
    """Download product image, resize to fill canvas, darken, and overlay logo.
    Returns PIL Image or None on failure."""
    try:
        from PIL import Image, ImageFilter
        import urllib.request

        req = urllib.request.Request(product_image_url, headers={
            "User-Agent": "Mozilla/5.0 (compatible; PDHImageBot/1.0)"
        })
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = resp.read(500 * 1024)  # 500KB limit

        import io
        product_img = Image.open(io.BytesIO(data)).convert("RGBA")

        # Resize to cover the canvas (crop to fill)
        pw, ph = product_img.size
        scale = max(width / pw, height / ph)
        new_w = int(pw * scale)
        new_h = int(ph * scale)
        product_img = product_img.resize((new_w, new_h), Image.Resampling.LANCZOS)

        # Center crop to square
        left = (new_w - width) // 2
        top = (new_h - height) // 2
        product_img = product_img.crop((left, top, left + width, top + height))

        # Convert to RGB for darkening
        bg = Image.new("RGB", (width, height), (0, 0, 0))
        bg.paste(product_img, (0, 0), product_img)

        # Darken with semi-transparent black overlay
        dark = Image.new("RGB", (width, height), (0, 0, 0))
        bg = Image.blend(bg, dark, 0.45)  # 45% darkening

        # Overlay faded logo watermark
        if website:
            logo_path = _download_logo(client_name, website, page_id=page_id, page_token=page_token)
            if logo_path:
                _overlay_logo_on_image(bg, logo_path)

        return bg
    except Exception as e:
        print(f"  Product background error: {e}")
        return None


def _draw_tron_product(draw, img, width, height, colours, site_name, message,
                        font_title, font_body, font_small, font_tag, font_huge,
                        neon, text_col, dim, product_price=None, vibe="clean"):
    """Product card — Tron neon (default) or clean brand card (vibe='clean')."""
    lines = message.split("\n")
    product_name = lines[0].replace("Check out ", "") if lines else message
    accent = hex_to_rgb(colours.get("accent", "#00ffcc"))

    if vibe == "clean":
        # --- CLEAN BRAND CARD (Megaspa style) ---
        primary = hex_to_rgb(colours.get("primary", "#178087"))

        # Thin brand accent bar at top
        draw.rectangle([0, 0, width, 4], fill=primary)

        # Gradient overlay at bottom for text readability
        for i in range(280):
            alpha = int(200 * (1 - i / 280))
            draw.rectangle([0, height - 280 + i, width, height - 279 + i],
                           fill=(0, 0, 0, alpha))

        # Product name — fit within canvas, wrap if needed
        text = product_name[:80].strip()
        # Pick a font that fits (try huge, fall back to title, then body)
        name_font = font_huge
        bbox = draw.textbbox((0, 0), text, font=name_font)
        tw = bbox[2] - bbox[0]
        if tw > width - 80:
            name_font = font_title
            bbox = draw.textbbox((0, 0), text, font=name_font)
            tw = bbox[2] - bbox[0]
        # If still too wide, wrap to 2 lines
        if tw > width - 80:
            # Split at midpoint space
            mid = len(text) // 2
            space_idx = text.rfind(" ", 0, mid)
            if space_idx > 0:
                line1 = text[:space_idx]
                line2 = text[space_idx+1:]
            else:
                half = len(text) // 2
                line1 = text[:half]
                line2 = text[half:]
            lines_to_draw = [line1, line2]
        else:
            lines_to_draw = [text]

        y_start = height // 3
        y = y_start
        for i, line in enumerate(lines_to_draw):
            bbox = draw.textbbox((0, 0), line, font=name_font)
            tw = bbox[2] - bbox[0]
            # Safety truncation if still too wide
            while tw > width - 40 and len(line) > 5:
                line = line[:-1]
                bbox = draw.textbbox((0, 0), line, font=name_font)
                tw = bbox[2] - bbox[0]
            x = (width - tw) // 2
            y = y_start + i * (bbox[3] - bbox[1] + 10)
            # Shadow
            draw.text((x + 3, y + 3), line, font=name_font, fill=(0, 0, 0, 160))
            draw.text((x, y), line, font=name_font, fill=(255, 255, 255))

        # Price — smaller, in accent colour below name
        price = product_price or ""
        if price:
            price_text = price.strip()[:30]
            bbox = draw.textbbox((0, 0), price_text, font=font_title)
            tw = bbox[2] - bbox[0]
            px = (width - tw) // 2
            py = y + (bbox[3] - bbox[1]) + 30
            for ox, oy in [(2, 2), (0, 0)]:
                draw.text((px + ox, py + oy), price_text, font=font_title,
                          fill=(0, 0, 0, 160) if ox else tuple(accent))

        # Subtle CTA at bottom
        cta = "Visit our shop  →"
        bbox = draw.textbbox((0, 0), cta, font=font_body)
        tw = bbox[2] - bbox[0]
        cx = (width - tw) // 2
        cy = height - 55
        draw.text((cx + 1, cy + 1), cta, font=font_body, fill=(0, 0, 0, 120))
        draw.text((cx, cy), cta, font=font_body, fill=tuple(accent))
        return

    # --- TRON NEON PRODUCT CARD (default) ---
    # Top neon accent bar (glow)
    for i in range(6):
        fade = tuple(c // (i + 1) for c in accent)
        draw.rectangle([0, i, width, i + 1], fill=fade)

    # Semi-transparent gradient panel at bottom for readability
    for i in range(240):
        alpha = int(180 * (1 - i / 240))
        draw.rectangle([0, height - 240 + i, width, height - 239 + i],
                       fill=(0, 0, 0, alpha))

    # Small badge panel at top-left
    badge_h = 36
    draw.rectangle([30, 30, 180, 30 + badge_h], fill=(*accent, 200))
    bbox = draw.textbbox((0, 0), "  SHOP  ", font=font_tag)
    tw = bbox[2] - bbox[0]
    draw.text((30 + (150 - tw) // 2, 34), "  SHOP  ",
              font=font_tag, fill=(0, 0, 0))

    # Product name — fit within canvas
    text = product_name[:80].strip()
    name_font = font_huge
    bbox = draw.textbbox((0, 0), text, font=name_font)
    tw = bbox[2] - bbox[0]
    if tw > width - 80:
        name_font = font_title
        bbox = draw.textbbox((0, 0), text, font=name_font)
        tw = bbox[2] - bbox[0]
    # Wrap to 2 lines if still too wide
    if tw > width - 80:
        mid = len(text) // 2
        space_idx = text.rfind(" ", 0, mid)
        line1 = text[:space_idx] if space_idx > 0 else text[:len(text)//2]
        line2 = text[space_idx+1:] if space_idx > 0 else text[len(text)//2:]
        lines_to_draw = [line1, line2]
    else:
        lines_to_draw = [text]

    y_start = height // 3
    y = y_start
    for i, line in enumerate(lines_to_draw):
        bbox = draw.textbbox((0, 0), line, font=name_font)
        tw = bbox[2] - bbox[0]
        while tw > width - 40 and len(line) > 5:
            line = line[:-1]
            bbox = draw.textbbox((0, 0), line, font=name_font)
            tw = bbox[2] - bbox[0]
        x = (width - tw) // 2
        y = y_start + i * (bbox[3] - bbox[1] + 10)
        for ox, oy in [(3, 3), (-1, -1), (1, -1), (-1, 1)]:
            draw.text((x + ox, y + oy), line, font=name_font, fill=(0, 0, 0, 80))
        draw.text((x, y), line, font=name_font, fill=(255, 255, 255))

    # Price — neon, centred below name
    price = product_price or ""
    if price:
        price_text = price.strip()[:30]
        bbox = draw.textbbox((0, 0), price_text, font=font_title)
        tw = bbox[2] - bbox[0]
        px = (width - tw) // 2
        py = y + (bbox[3] - bbox[1]) + 40
        for ox, oy in [(2, 2), (-1, -1)]:
            draw.text((px + ox, py + oy), price_text, font=font_title,
                      fill=(0, 0, 0, 80) if ox else tuple(neon))
        draw.text((px, py), price_text, font=font_title, fill=tuple(neon))

    # CTA at bottom
    cta = "Visit our shop  →"
    bbox = draw.textbbox((0, 0), cta, font=font_body)
    tw = bbox[2] - bbox[0]
    cx = (width - tw) // 2
    cy = height - 60
    draw.text((cx + 1, cy + 1), cta, font=font_body, fill=(0, 0, 0, 80))
    draw.text((cx, cy), cta, font=font_body, fill=tuple(neon))


def _draw_tron_tip_card(draw, img, width, height, colours, site_name, message,
                         font_title, font_body, font_small, font_tag, font_huge,
                         neon, text_col, dim):
    """Tron style tip card — neon header, circuit background, readable text."""
    # Top accent bar — glowing
    accent = hex_to_rgb(colours["accent"])
    for i in range(6):
        fade = tuple(c // (i + 1) for c in accent)
        draw.rectangle([0, i, width, i + 1], fill=fade)

    # Header panel
    header_h = 160
    header_bg = hex_to_rgb(colours["primary"]) if colours.get("primary") != colours.get("accent") else (20, 20, 30)
    draw.rectangle([0, 6, width, 6 + header_h], fill=header_bg)

    # Neon accent line under header
    draw_accent_line(draw, colours, 40, 6 + header_h - 2, width - 40, 6 + header_h - 2, 2)

    # "TIP" tag — neon glow
    tag = "TIP"
    bbox = draw.textbbox((0, 0), tag, font=font_tag)
    tag_w = bbox[2] - bbox[0]
    draw_glow_text(draw, tag, (width - tag_w) // 2, 25, font_tag, neon, text_col, glow_radius=4)

    # Site name
    bbox = draw.textbbox((0, 0), site_name, font=font_small)
    name_w = bbox[2] - bbox[0]
    draw.text(((width - name_w) // 2, 65), site_name, fill=dim, font=font_small)

    # Corner accents
    corner_size = 30
    draw_accent_line(draw, colours, 20, 20, 20 + corner_size, 20, 2)
    draw_accent_line(draw, colours, 20, 20, 20, 20 + corner_size, 2)
    draw_accent_line(draw, colours, width - 20, 20, width - 20 - corner_size, 20, 2)
    draw_accent_line(draw, colours, width - 20, 20, width - 20, 20 + corner_size, 2)

    # Main message — wrapped, centred, readable
    margin = 100
    max_w = width - margin * 2
    lines = _wrap_text(message, font_body, max_w, draw)
    line_height = 48
    total_h = len(lines) * line_height
    start_y = header_h + 50 + ((height - header_h - 160 - total_h) // 2)

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font_body)
        lw = bbox[2] - bbox[0]
        x = (width - lw) // 2
        draw.text((x, start_y + i * line_height), line, fill=text_col, font=font_body)

    # Bottom accent bar
    for i in range(6):
        fade = tuple(c // (i + 1) for c in accent)
        draw.rectangle([0, height - 6 + i, width, height - 5 + i], fill=fade)

    # Footer
    bbox = draw.textbbox((0, 0), site_name, font=font_small)
    fw = bbox[2] - bbox[0]
    draw.text(((width - fw) // 2, height - 45), site_name, fill=dim, font=font_small)


def _draw_tron_promo(draw, img, width, height, colours, site_name, message,
                      font_title, font_body, font_small, font_tag, font_huge,
                      neon, text_col, dim):
    """Tron style promo — bold neon text on dark circuit background."""
    # Side accent bars
    bar_w = 8
    accent = hex_to_rgb(colours["accent"])
    for i in range(bar_w):
        fade = tuple(c // (i + 1) for c in accent)
        draw.rectangle([i, 0, i + 1, height], fill=fade)
        draw.rectangle([width - i - 1, 0, width - i, height], fill=fade)

    # Top and bottom neon lines
    draw_accent_line(draw, colours, 40, 40, width - 40, 40, 2)
    draw_accent_line(draw, colours, 40, height - 40, width - 40, height - 40, 2)

    # Site name — small, top
    bbox = draw.textbbox((0, 0), site_name.upper(), font=font_tag)
    sw = bbox[2] - bbox[0]
    draw_glow_text(draw, site_name.upper(), (width - sw) // 2, 60, font_tag, neon, text_col, 3)

    # Main message — pick font based on length
    margin = 100
    max_w = width - margin * 2
    # Choose font: body (34) for longer messages, title (48) for short punchy ones
    msg_font = font_body if len(message) > 100 else font_title
    line_height = msg_font.size + 10
    # Split on paragraph breaks, wrap each paragraph
    paragraphs = message.split("\n")
    all_lines = []
    for para in paragraphs:
        para = para.strip()
        if not para:
            all_lines.append("")  # blank line for paragraph gap
            continue
        wrapped = _wrap_text(para, msg_font, max_w, draw)
        all_lines.extend(wrapped)
    total_h = len(all_lines) * line_height
    start_y = (height - total_h) // 2

    for i, line in enumerate(all_lines):
        if not line:
            continue
        bbox = draw.textbbox((0, 0), line, font=msg_font)
        lw = bbox[2] - bbox[0]
        x = (width - lw) // 2
        # First line gets neon glow, rest is clean readable text
        if i == 0:
            draw_glow_text(draw, line, x, start_y + i * line_height, msg_font, neon, text_col, 3)
        else:
            draw.text((x, start_y + i * line_height), line, fill=text_col, font=msg_font)

    # CTA at bottom
    cta = "Get in touch"
    bbox = draw.textbbox((0, 0), cta, font=font_small)
    cw = bbox[2] - bbox[0]
    draw_glow_text(draw, cta, (width - cw) // 2, height - 90, font_small, neon, text_col, 2)

    # Corner brackets
    cs = 40
    # Top-left
    draw_accent_line(draw, colours, 20, 20, 20 + cs, 20, 2)
    draw_accent_line(draw, colours, 20, 20, 20, 20 + cs, 2)
    # Top-right
    draw_accent_line(draw, colours, width - 20, 20, width - 20 - cs, 20, 2)
    draw_accent_line(draw, colours, width - 20, 20, width - 20, 20 + cs, 2)
    # Bottom-left
    draw_accent_line(draw, colours, 20, height - 20, 20 + cs, height - 20, 2)
    draw_accent_line(draw, colours, 20, height - 20, 20, height - 20 - cs, 2)
    # Bottom-right
    draw_accent_line(draw, colours, width - 20, height - 20, width - 20 - cs, height - 20, 2)
    draw_accent_line(draw, colours, width - 20, height - 20, width - 20, height - 20 - cs, 2)


def _draw_tron_quote(draw, img, width, height, colours, site_name, message,
                      font_title, font_body, font_small, font_tag, font_huge,
                      neon, text_col, dim):
    """Tron style quote — large glowing quote mark, readable body text."""
    # Large quote mark — neon glow
    quote = '"'
    try:
        font_quote = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
            if os.path.exists("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
            else None, 180
        )
    except Exception:
        font_quote = ImageFont.load_default()

    # Faint quote in background
    faint_neon = (neon[0] // 5, neon[1] // 5, neon[2] // 5)
    draw.text((30, -30), quote, fill=faint_neon, font=font_quote)

    # Main message
    margin = 120
    max_w = width - margin * 2
    lines = _wrap_text(message, font_body, max_w, draw)
    line_height = 48
    total_h = len(lines) * line_height
    start_y = (height - total_h) // 2 - 20

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font_body)
        lw = bbox[2] - bbox[0]
        x = (width - lw) // 2
        draw.text((x, start_y + i * line_height), line, fill=text_col, font=font_body)

    # Attribution
    attr = f"— {site_name}"
    bbox = draw.textbbox((0, 0), attr, font=font_small)
    aw = bbox[2] - bbox[0]
    draw_glow_text(draw, attr, (width - aw) // 2, start_y + total_h + 30, font_small, neon, text_col, 2)

    # Top and bottom accent lines
    draw_accent_line(draw, colours, 60, 30, width - 60, 30, 2)
    draw_accent_line(draw, colours, 60, height - 30, width - 60, height - 30, 2)


def _draw_tron_poll(draw, img, width, height, colours, site_name, message,
                     font_title, font_body, font_small, font_tag, font_huge,
                     neon, text_col, dim):
    """Tron style poll/engagement — neon header, clean body."""
    # Header
    header_h = 140
    header_bg = (20, 20, 30)
    draw.rectangle([0, 0, width, header_h], fill=header_bg)
    draw_accent_line(draw, colours, 40, header_h - 2, width - 40, header_h - 2, 2)

    # Site name
    bbox = draw.textbbox((0, 0), site_name, font=font_small)
    sw = bbox[2] - bbox[0]
    draw.text(((width - sw) // 2, 20), site_name, fill=dim, font=font_small)

    # Engagement tag — neon
    tag = "HAVE YOUR SAY"
    bbox = draw.textbbox((0, 0), tag, font=font_tag)
    tw = bbox[2] - bbox[0]
    draw_glow_text(draw, tag, (width - tw) // 2, 60, font_tag, neon, text_col, 4)

    # Corner accents
    cs = 25
    draw_accent_line(draw, colours, 20, 20, 20 + cs, 20, 2)
    draw_accent_line(draw, colours, 20, 20, 20, 20 + cs, 2)
    draw_accent_line(draw, colours, width - 20, 20, width - 20 - cs, 20, 2)
    draw_accent_line(draw, colours, width - 20, 20, width - 20, 20 + cs, 2)

    # Main message
    margin = 100
    max_w = width - margin * 2
    lines = _wrap_text(message, font_title, max_w, draw)
    line_height = 56
    total_h = len(lines) * line_height
    start_y = header_h + 50 + ((height - header_h - 180 - total_h) // 2)

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font_title)
        lw = bbox[2] - bbox[0]
        x = (width - lw) // 2
        draw.text((x, start_y + i * line_height), line, fill=text_col, font=font_title)

    # Bottom CTA
    cta = "Drop your answer below"
    bbox = draw.textbbox((0, 0), cta, font=font_small)
    cw = bbox[2] - bbox[0]
    draw_glow_text(draw, cta, (width - cw) // 2, height - 80, font_small, neon, text_col, 2)

    # Bottom accent
    draw_accent_line(draw, colours, 40, height - 30, width - 40, height - 30, 2)


def _draw_tron_minimal(draw, img, width, height, colours, site_name, message,
                        font_title, font_body, font_small, font_tag, font_huge,
                        neon, text_col, dim):
    """Tron style minimal — clean text with subtle neon accents."""
    # Thin top accent
    accent = hex_to_rgb(colours["accent"])
    for i in range(4):
        fade = tuple(c // (i + 1) for c in accent)
        draw.rectangle([0, i, width, i + 1], fill=fade)

    # Main message — large, centred
    margin = 120
    max_w = width - margin * 2
    lines = _wrap_text(message, font_title, max_w, draw)
    line_height = 60
    total_h = len(lines) * line_height
    start_y = (height - total_h) // 2

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font_title)
        lw = bbox[2] - bbox[0]
        x = (width - lw) // 2
        draw.text((x, start_y + i * line_height), line, fill=text_col, font=font_title)

    # Footer
    bbox = draw.textbbox((0, 0), site_name, font=font_small)
    fw = bbox[2] - bbox[0]
    draw.text(((width - fw) // 2, height - 50), site_name, fill=dim, font=font_small)

    # Bottom accent
    for i in range(4):
        fade = tuple(c // (i + 1) for c in accent)
        draw.rectangle([0, height - 4 + i, width, height - 3 + i], fill=fade)


if __name__ == "__main__":
    test_style = {
        "colours": {
            "primary": "#00ff00",
            "secondary": "#737373",
            "accent": "#00ff00",
            "background": "#1b1b1b",
            "text": "#e1e1e1",
        },
        "fonts": ["inter"],
        "logo_url": None,
        "site_name": "PDH Web Development",
        "style_vibe": "modern",
    }

    tests = [
        ("tech_tip", "A 1-second delay in page load time can reduce conversions by 7%. Make sure your hosting is fast!"),
        ("promo", "Is your website costing you customers? Slow loading? Outdated design? Let's fix that."),
        ("story", "Your website is often the first impression customers get. Make it count."),
        ("engagement", "What's the biggest frustration with your current website? Let us know!"),
    ]

    for ct, msg in tests:
        path = generate_post_image("PDH Web Development", msg, test_style, content_type=ct,
                                    output_path=f"/tmp/tron_{ct}.png")
        print(f"Generated: {path}")
