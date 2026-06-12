"""
Tron/Matrix style image generator for Facebook Page Manager.
Dark backgrounds with neon green, circuit board patterns, scanlines.
Text remains highly readable — neon on dark, not the other way round.
"""

import os
import math
import random
import hashlib
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

# Image dimensions for Facebook
FB_SQUARE = (1080, 1080)

# Cache directory
CACHE_DIR = Path(os.path.join(os.path.dirname(__file__), "static", "generated_images"))
CACHE_DIR.mkdir(parents=True, exist_ok=True)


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


def generate_post_image(client_name, message, brand_style, content_type="general",
                         output_path=None, template="auto"):
    """Generate a branded Tron/Matrix style post image."""
    colours = brand_style.get("colours") or {
        "primary": "#00ff00", "secondary": "#737373", "accent": "#00ff00",
        "background": "#1b1b1b", "text": "#e1e1e1",
    }
    site_name = brand_style.get("site_name", client_name)
    vibe = brand_style.get("style_vibe", "modern")

    if template == "auto":
        template_map = {
            "tech_tip": "tip_card", "promo": "promo",
            "engagement": "poll", "story": "quote", "myth": "tip_card",
        }
        template = template_map.get(content_type, "minimal")

    width, height = FB_SQUARE
    img = Image.new("RGB", (width, height), hex_to_rgb(colours["background"]))
    draw = ImageDraw.Draw(img)

    # Draw circuit board background
    draw_circuit_background(draw, img, colours, width, height)

    # Add scanlines
    draw_scanlines(img, colours, width, height, opacity=12)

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
    else:
        _draw_tron_minimal(draw, img, width, height, colours, site_name, message,
                           font_title, font_body, font_small, font_tag, font_huge, neon, text_col, dim)

    if not output_path:
        msg_hash = hashlib.md5(message.encode()).hexdigest()[:12]
        output_path = str(CACHE_DIR / f"{client_name.lower().replace(' ', '_')}_{msg_hash}.png")

    img.save(output_path, "PNG", quality=95)
    return output_path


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

    # Main message — large, neon glow for key words, readable body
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
        # First line gets neon glow, rest is clean readable text
        if i == 0:
            draw_glow_text(draw, line, x, start_y + i * line_height, font_title, neon, text_col, 3)
        else:
            draw.text((x, start_y + i * line_height), line, fill=text_col, font=font_title)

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
