"""
Tron/Matrix style branded image generator.
Dark backgrounds, neon glows, scanlines, retro-digital aesthetic.
"""

import os
import math
import hashlib
import random
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

# Image dimensions for Facebook
FB_SQUARE = (1080, 1080)

# Tron/Matrix palette defaults (overridden by brand colours)
TRON_COLS = {
    "bg":        (10, 10, 15),        # near black with blue tint
    "primary":   (0, 255, 136),        # neon green (Matrix)
    "secondary": (0, 180, 255),        # neon cyan (Tron)
    "accent":    (255, 0, 128),        # neon pink for contrast
    "text":      (200, 255, 220),      # green-tinted white
    "dim":       (30, 60, 45),         # dark green for panels
    "grid":      (0, 40, 25),          # very dark green for grid lines
    "glow_warm": (0, 255, 136),        # warm glow = primary
    "glow_cool": (0, 180, 255),        # cool glow = secondary
}

CACHE_DIR = Path(os.path.join(os.path.dirname(__file__), "static", "generated_images"))
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def hex_to_rgb(hex_colour):
    h = hex_colour.lstrip('#')
    if len(h) == 3:
        h = h[0]*2 + h[1]*2 + h[2]*2
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))


def make_glow(img, colour, radius=20, intensity=0.4):
    """Add a neon glow effect to the image."""
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    return overlay


def draw_scanlines(draw, width, height, spacing=4, alpha=15):
    """Draw subtle horizontal scanlines."""
    for y in range(0, height, spacing):
        draw.line([(0, y), (width, y)], fill=(0, 0, 0), width=1)


def draw_grid(draw, width, height, spacing=60, colour=(0, 40, 25)):
    """Draw a Tron-style perspective grid."""
    # Horizontal lines with perspective fade
    for y in range(0, height, spacing):
        fade = int(255 * (y / height) * 0.3)
        c = (colour[0], colour[1], min(255, colour[2] + fade // 4))
        draw.line([(0, y), (width, y)], fill=c, width=1)

    # Vertical lines
    for x in range(0, width, spacing):
        draw.line([(x, 0), (x, height)], fill=colour, width=1)


def draw_glow_text(draw, text, x, y, font, fill, glow_colour, glow_radius=3):
    """Draw text with a neon glow effect."""
    # Draw glow layers (offset in each direction)
    alpha_steps = [
        (glow_radius, 30),
        (glow_radius - 1, 60),
        (glow_radius - 2, 100),
    ]
    for offset, alpha_val in alpha_steps:
        for dx in range(-offset, offset + 1, offset if offset > 0 else 1):
            for dy in range(-offset, offset + 1, offset if offset > 0 else 1):
                if dx == 0 and dy == 0:
                    continue
                draw.text((x + dx, y + dy), text, font=font, fill=glow_colour)

    # Draw the main text on top
    draw.text((x, y), text, font=font, fill=fill)


def draw_neon_box(draw, xy, colour, width=2, glow=True):
    """Draw a neon-bordered rectangle."""
    x1, y1, x2, y2 = xy
    if glow:
        # Outer glow
        for i in range(4, 0, -1):
            fade = tuple(min(255, c // (5 - i)) for c in colour)
            draw.rectangle([x1 - i, y1 - i, x2 + i, y2 + i], outline=fade, width=1)
    # Main border
    draw.rectangle([x1, y1, x2, y2], outline=colour, width=width)


def draw_neon_line(draw, x1, y1, x2, y2, colour, width=2, glow=True):
    """Draw a glowing neon line."""
    if glow:
        for i in range(3, 0, -1):
            fade = tuple(min(255, c // (4 - i)) for c in colour)
            draw.line([(x1, y1), (x2, y2)], fill=fade, width=width + i)
    draw.line([(x1, y1), (x2, y2)], fill=colour, width=width)


def draw_hex_pattern(draw, width, height, spacing=80, colour=(0, 25, 15)):
    """Draw a subtle hexagonal dot pattern."""
    for row in range(-1, height // spacing + 2):
        for col in range(-1, width // spacing + 2):
            cx = col * spacing + (row % 2) * (spacing // 2)
            cy = row * spacing * 0.866
            # Draw small hexagon
            r = 3
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=colour)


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


def _load_fonts():
    """Load fonts, preferring monospace for the Tron aesthetic."""
    font_paths = [
        # Monospace fonts (Matrix/Tron feel)
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", "mono_bold"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "mono"),
        ("/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf", "mono_bold"),
        ("/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf", "mono"),
        # Fallback to sans
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "bold"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "regular"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", "bold"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "regular"),
    ]

    loaded = {}
    for fp, key in font_paths:
        if os.path.exists(fp) and key not in loaded:
            loaded[key] = fp

    return loaded


def _get_font(loaded_fonts, key, size):
    """Get a font at a specific size."""
    path = loaded_fonts.get(key)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default()


def generate_tron_image(site_name, message, brand_style, content_type="general",
                         output_path=None, template="auto"):
    """Generate a Tron/Matrix style branded post image.

    Args:
        site_name: Business name
        message: Post text
        brand_style: Dict with colours, fonts, etc.
        content_type: Type of content
        output_path: Save path
        template: Layout template

    Returns:
        Path to generated PNG
    """
    cols = TRON_COLS.copy()

    # Override with brand colours if available
    bc = brand_style.get("colours", {})
    if bc:
        brand_primary = hex_to_rgb(bc.get("primary", "#00ff00"))
        brand_secondary = hex_to_rgb(bc.get("secondary", "#00b4ff"))
        brand_text = hex_to_rgb(bc.get("text", "#e1e1e1"))
        brand_bg = hex_to_rgb(bc.get("background", "#0a0a0f"))

        cols["primary"] = brand_primary
        cols["secondary"] = brand_secondary
        cols["text"] = brand_text
        cols["bg"] = brand_bg if sum(brand_bg) < 128 else (10, 10, 15)
        cols["glow_warm"] = brand_primary
        cols["glow_cool"] = brand_secondary

    width, height = FB_SQUARE

    # Base image
    img = Image.new("RGB", (width, height), cols["bg"])
    draw = ImageDraw.Draw(img)

    # Load fonts
    f = _load_fonts()
    font_title = _get_font(f, "mono_bold", 48) or _get_font(f, "bold", 48)
    font_body = _get_font(f, "mono", 34) or _get_font(f, "regular", 34)
    font_small = _get_font(f, "mono", 24) or _get_font(f, "regular", 24)
    font_tag = _get_font(f, "mono_bold", 28) or _get_font(f, "bold", 28)
    font_massive = _get_font(f, "mono_bold", 80) or _get_font(f, "bold", 80)

    # Auto-select template
    if template == "auto":
        template_map = {
            "tech_tip": "matrix_tip",
            "promo": "tron_promo",
            "engagement": "matrix_poll",
            "story": "tron_quote",
            "myth": "matrix_tip",
        }
        template = template_map.get(content_type, "tron_minimal")

    # Draw background effects
    draw_grid(draw, width, height, spacing=50, colour=cols["grid"])
    draw_hex_pattern(draw, width, height, colour=(cols["grid"][0], cols["grid"][1], cols["grid"][2]))

    # Template-specific drawing
    if template == "matrix_tip":
        _matrix_tip(draw, img, width, height, cols, site_name, message,
                     font_title, font_body, font_small, font_tag, font_massive)
    elif template == "tron_promo":
        _tron_promo(draw, img, width, height, cols, site_name, message,
                     font_title, font_body, font_small, font_tag)
    elif template == "matrix_poll":
        _matrix_poll(draw, img, width, height, cols, site_name, message,
                      font_title, font_body, font_small, font_tag)
    elif template == "tron_quote":
        _tron_quote(draw, img, width, height, cols, site_name, message,
                     font_title, font_body, font_small, font_tag)
    else:
        _tron_minimal(draw, img, width, height, cols, site_name, message,
                       font_title, font_body, font_small, font_tag)

    # Scanline overlay
    draw_scanlines(draw, width, height, spacing=3, alpha=10)

    # Save
    if not output_path:
        msg_hash = hashlib.md5(message.encode()).hexdigest()[:12]
        safe_name = site_name.lower().replace(" ", "_")
        output_path = str(CACHE_DIR / f"{safe_name}_{msg_hash}.png")

    img.save(output_path, "PNG", quality=95)
    return output_path


def _matrix_tip(draw, img, w, h, cols, site_name, message, font_title, font_body, font_small, font_tag, font_massive):
    """Matrix-style tip card with falling code aesthetic."""
    # Top neon line
    draw_neon_line(draw, 40, 60, w - 40, 60, cols["primary"], width=2)

    # "TIP" tag in a neon box
    tag = "// TIP"
    bbox = draw.textbbox((0, 0), tag, font=font_tag)
    tag_w = bbox[2] - bbox[0]
    tag_x = (w - tag_w) // 2

    # Tag background panel
    panel_margin = 30
    draw.rectangle([panel_margin, 90, w - panel_margin, 155], fill=cols["dim"])
    draw_neon_box(draw, [panel_margin, 90, w - panel_margin, 155], cols["primary"], width=2)

    draw_glow_text(draw, tag, tag_x, 100, font_tag, cols["text"], cols["glow_warm"], glow_radius=2)

    # Site name below tag
    bbox = draw.textbbox((0, 0), site_name.upper(), font=font_small)
    name_w = bbox[2] - bbox[0]
    draw_glow_text(draw, site_name.upper(), (w - name_w) // 2, 165, font_small,
                   cols["secondary"], cols["glow_cool"], glow_radius=2)

    # Main message — wrapped and centred
    margin = 100
    max_w = w - margin * 2
    lines = _wrap_text(message, font_body, max_w, draw)

    line_h = 48
    total_h = len(lines) * line_h
    start_y = 220 + (h - 400 - total_h) // 2

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font_body)
        lw = bbox[2] - bbox[0]
        x = (w - lw) // 2
        # Alternate between primary and text colour for Matrix feel
        colour = cols["primary"] if i == 0 else cols["text"]
        glow = cols["glow_warm"] if i == 0 else (cols["text"][0] // 4, cols["text"][1] // 4, cols["text"][2] // 4)
        draw_glow_text(draw, line, x, start_y + i * line_h, font_body, colour, glow, glow_radius=2)

    # Bottom section — code-style decoration
    code_y = h - 120
    draw_neon_line(draw, 40, code_y, w - 40, code_y, cols["secondary"], width=1)

    # Fake code decoration
    code_text = "01001000 01100101 01101100 01110000"
    bbox = draw.textbbox((0, 0), code_text, font=font_small)
    code_w = bbox[2] - bbox[0]
    draw.text(((w - code_w) // 2, code_y + 15), code_text,
              fill=(cols["grid"][0] + 10, cols["grid"][1] + 20, cols["grid"][2] + 10),
              font=font_small)

    # Bottom neon line
    draw_neon_line(draw, 40, h - 50, w - 40, h - 50, cols["primary"], width=2)


def _tron_promo(draw, img, w, h, cols, site_name, message, font_title, font_body, font_small, font_tag):
    """Tron-style promotional image with bold neon panels."""
    # Diagonal accent lines
    for i in range(0, w + h, 120):
        draw.line([(i, 0), (i - h, h)], fill=cols["grid"], width=1)

    # Central content panel
    panel_x1, panel_y1 = 60, 100
    panel_x2, panel_y2 = w - 60, h - 100

    # Panel background
    draw.rectangle([panel_x1, panel_y1, panel_x2, panel_y2], fill=(cols["bg"][0] + 5, cols["bg"][1] + 5, cols["bg"][2] + 8))

    # Neon border
    draw_neon_box(draw, [panel_x1, panel_y1, panel_x2, panel_y2], cols["secondary"], width=3)

    # Corner accents
    corner_size = 30
    # Top-left
    draw_neon_line(draw, panel_x1, panel_y1, panel_x1 + corner_size, panel_y1, cols["primary"], width=3)
    draw_neon_line(draw, panel_x1, panel_y1, panel_x1, panel_y1 + corner_size, cols["primary"], width=3)
    # Top-right
    draw_neon_line(draw, panel_x2, panel_y1, panel_x2 - corner_size, panel_y1, cols["primary"], width=3)
    draw_neon_line(draw, panel_x2, panel_y1, panel_x2, panel_y1 + corner_size, cols["primary"], width=3)
    # Bottom-left
    draw_neon_line(draw, panel_x1, panel_y2, panel_x1 + corner_size, panel_y2, cols["primary"], width=3)
    draw_neon_line(draw, panel_x1, panel_y2, panel_x1, panel_y2 - corner_size, cols["primary"], width=3)
    # Bottom-right
    draw_neon_line(draw, panel_x2, panel_y2, panel_x2 - corner_size, panel_y2, cols["primary"], width=3)
    draw_neon_line(draw, panel_x2, panel_y2, panel_x2, panel_y2 - corner_size, cols["primary"], width=3)

    # Site name at top
    bbox = draw.textbbox((0, 0), site_name.upper(), font=font_tag)
    name_w = bbox[2] - bbox[0]
    draw_glow_text(draw, site_name.upper(), (w - name_w) // 2, panel_y1 + 25, font_tag,
                   cols["secondary"], cols["glow_cool"], glow_radius=2)

    # Main message
    margin = panel_x1 + 50
    max_w = panel_x2 - panel_x1 - 100
    lines = _wrap_text(message, font_title, max_w, draw)

    line_h = 60
    total_h = len(lines) * line_h
    content_h = panel_y2 - panel_y1 - 160
    start_y = panel_y1 + 80 + (content_h - total_h) // 2

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font_title)
        lw = bbox[2] - bbox[0]
        x = (w - lw) // 2
        draw_glow_text(draw, line, x, start_y + i * line_h, font_title, cols["text"],
                       cols["glow_warm"], glow_radius=2)

    # CTA at bottom
    cta = "[ CLICK TO LEARN MORE ]"
    bbox = draw.textbbox((0, 0), cta, font=font_small)
    cta_w = bbox[2] - bbox[0]
    cta_y = panel_y2 - 55

    # CTA background
    cta_pad = 15
    draw.rectangle([ (w - cta_w) // 2 - cta_pad, cta_y - cta_pad,
                      (w + cta_w) // 2 + cta_pad, cta_y + 30 + cta_pad],
                   fill=cols["dim"])
    draw_neon_box(draw, [(w - cta_w) // 2 - cta_pad, cta_y - cta_pad,
                          (w + cta_w) // 2 + cta_pad, cta_y + 30 + cta_pad],
                  cols["primary"], width=2)

    draw_glow_text(draw, cta, (w - cta_w) // 2, cta_y, font_small, cols["primary"],
                   cols["glow_warm"], glow_radius=2)


def _matrix_poll(draw, img, w, h, cols, site_name, message, font_title, font_body, font_small, font_tag):
    """Matrix-style engagement/poll card."""
    # Top border
    draw_neon_line(draw, 0, 40, w, 40, cols["primary"], width=3)

    # Header panel
    draw.rectangle([40, 60, w - 40, 160], fill=cols["dim"])
    draw_neon_box(draw, [40, 60, w - 40, 160], cols["secondary"], width=2)

    # Site name
    bbox = draw.textbbox((0, 0), site_name.upper(), font=font_small)
    name_w = bbox[2] - bbox[0]
    draw_glow_text(draw, site_name.upper(), (w - name_w) // 2, 70, font_small,
                   cols["secondary"], cols["glow_cool"], glow_radius=2)

    # Engagement tag
    tag = ">> HAVE YOUR SAY"
    bbox = draw.textbbox((0, 0), tag, font=font_tag)
    tag_w = bbox[2] - bbox[0]
    draw_glow_text(draw, tag, (w - tag_w) // 2, 108, font_tag, cols["primary"],
                   cols["glow_warm"], glow_radius=2)

    # Main message
    margin = 80
    max_w = w - margin * 2
    lines = _wrap_text(message, font_title, max_w, draw)

    line_h = 56
    total_h = len(lines) * line_h
    start_y = 190 + (h - 380 - total_h) // 2

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font_title)
        lw = bbox[2] - bbox[0]
        x = (w - lw) // 2
        draw_glow_text(draw, line, x, start_y + i * line_h, font_title, cols["text"],
                       cols["glow_warm"], glow_radius=2)

    # Binary decoration
    binary = "01000011 01001111 01001101 01001101 01000101 01001110 01010100 01010011"
    bbox = draw.textbbox((0, 0), binary, font=font_small)
    bin_w = bbox[2] - bbox[0]
    draw.text(((w - bin_w) // 2, h - 130), binary,
              fill=(cols["grid"][0] + 15, cols["grid"][1] + 25, cols["grid"][2] + 15),
              font=font_small)

    # CTA
    cta = "[ DROP YOUR ANSWER BELOW ]"
    bbox = draw.textbbox((0, 0), cta, font=font_small)
    cta_w = bbox[2] - bbox[0]
    draw_glow_text(draw, cta, (w - cta_w) // 2, h - 85, font_small, cols["primary"],
                   cols["glow_warm"], glow_radius=2)

    # Bottom border
    draw_neon_line(draw, 0, h - 40, w, h - 40, cols["primary"], width=3)


def _tron_quote(draw, img, w, h, cols, site_name, message, font_title, font_body, font_small, font_tag):
    """Tron-style quote/story card."""
    # Large glowing quote mark
    try:
        font_quote = ImageFont.truetype(list(_load_fonts().values())[0], 220)
    except Exception:
        font_quote = ImageFont.load_default()

    # Quote glow
    quote_colour = (cols["primary"][0] // 6, cols["primary"][1] // 6, cols["primary"][2] // 6)
    draw.text((30, -30), "\"", fill=quote_colour, font=font_quote)

    # Thin top/bottom lines
    draw_neon_line(draw, 60, 80, w - 60, 80, cols["secondary"], width=1)
    draw_neon_line(draw, 60, h - 80, w - 60, h - 80, cols["secondary"], width=1)

    # Main message
    margin = 100
    max_w = w - margin * 2
    lines = _wrap_text(message, font_body, max_w, draw)

    line_h = 50
    total_h = len(lines) * line_h
    start_y = (h - total_h) // 2

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font_body)
        lw = bbox[2] - bbox[0]
        x = (w - lw) // 2
        draw_glow_text(draw, line, x, start_y + i * line_h, font_body, cols["text"],
                       cols["glow_warm"], glow_radius=2)

    # Attribution
    attr = f"// {site_name.upper()}"
    bbox = draw.textbbox((0, 0), attr, font=font_tag)
    attr_w = bbox[2] - bbox[0]
    attr_y = start_y + total_h + 50
    draw_glow_text(draw, attr, (w - attr_w) // 2, attr_y, font_tag, cols["secondary"],
                   cols["glow_cool"], glow_radius=2)


def _tron_minimal(draw, img, w, h, cols, site_name, message, font_title, font_body, font_small, font_tag):
    """Minimal Tron-style image."""
    # Top accent
    draw_neon_line(draw, 0, 30, w, 30, cols["primary"], width=2)

    # Main message
    margin = 80
    max_w = w - margin * 2
    lines = _wrap_text(message, font_title, max_w, draw)

    line_h = 58
    total_h = len(lines) * line_h
    start_y = (h - total_h) // 2

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font_title)
        lw = bbox[2] - bbox[0]
        x = (w - lw) // 2
        draw_glow_text(draw, line, x, start_y + i * line_h, font_title, cols["text"],
                       cols["glow_warm"], glow_radius=2)

    # Site name footer
    bbox = draw.textbbox((0, 0), site_name.upper(), font=font_small)
    name_w = bbox[2] - bbox[0]
    draw_glow_text(draw, site_name.upper(), (w - name_w) // 2, h - 70, font_small,
                   cols["secondary"], cols["glow_cool"], glow_radius=2)

    # Bottom accent
    draw_neon_line(draw, 0, h - 30, w, h - 30, cols["primary"], width=2)


if __name__ == "__main__":
    pdh_style = {
        "colours": {
            "primary": "#00ff00",
            "secondary": "#00b4ff",
            "accent": "#ff0080",
            "background": "#0a0a0f",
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
        ("story", "We just finished a complete redesign for a local bakery. Their online orders went up 40% in the first month."),
        ("engagement", "What's the biggest frustration with your current website? Let us know in the comments!"),
    ]

    for content_type, msg in tests:
        path = generate_tron_image("PDH Web Development", msg, pdh_style, content_type=content_type,
                                    output_path=f"/tmp/tron_{content_type}.png")
        print(f"Generated: {path}")
