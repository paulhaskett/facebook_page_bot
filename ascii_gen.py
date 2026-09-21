"""
ASCII Art generator for FB Page Manager.
Wraps pyfiglet to produce Tron/Matrix-themed ASCII art banners.
Integrates with the dashboard for brand content creation.
Also renders ASCII art as terminal-style images for Facebook posting.
"""

import os
import hashlib
import random
import html as html_mod
from pathlib import Path
from io import StringIO

import pyfiglet
from PIL import Image, ImageDraw, ImageFont

# Tron-themed font recommendations — these look best for the aesthetic
TRON_FONTS = [
    "doom",        # Bold blocky, classic
    "cyberlarge",  # Cyberpunk feel
    "slant",       # Clean italic
    "big",         # Big and readable
    "banner3",     # Wide display
    "block",       # Blocky
    "cosmic",      # Spacey
    "epic",        # Cool epic style
    "chunky",      # Thick letters
    "o8",          # Octagonal
]

# Fun Tron-style decorations
TRON_HEADERS = [
    "// SYSTEM BOOT //",
    ">> INITIALIZING >>",
    "// ACCESS GRANTED //",
    "-- ENTER THE GRID --",
    ">> USER DETECTED >>",
    "// PROCESSING //",
    "=> LOADING =>",
    "** GRID ONLINE **",
]

TRON_FOOTERS = [
    "// END TRANSMISSION //",
    ">> SYSTEM READY >>",
    "-- END OF LINE --",
    "** SHUTDOWN SEQUENCE **",
    "// LOGGING OFF //",
]

# Box drawing decorators (unicode, no external deps)
BOX_STYLES = {
    "minimal": {
        "tl": "+", "tr": "+", "bl": "+", "br": "+",
        "h": "-", "v": "|",
    },
    "tron": {
        "tl": "\u2554", "tr": "\u2557", "bl": "\u255a", "br": "\u255d",
        "h": "\u2550", "v": "\u2551",
    },
    "double": {
        "tl": "\u2554", "tr": "\u2557", "bl": "\u255a", "br": "\u255d",
        "h": "\u2550", "v": "\u2551",
    },
    "single": {
        "tl": "\u250c", "tr": "\u2510", "bl": "\u2514", "br": "\u2518",
        "h": "\u2500", "v": "\u2502",
    },
    "rounded": {
        "tl": "\u256d", "tr": "\u256e", "bl": "\u2570", "br": "\u256f",
        "h": "\u2500", "v": "\u2502",
    },
    "thick": {
        "tl": "\u2501", "tr": "\u2501", "bl": "\u2501", "br": "\u2501",
        "h": "\u2501", "v": "\u2503",
    },
}


def list_fonts():
    """Return list of available pyfiglet fonts."""
    return sorted(pyfiglet.FigletFont.getFonts())


def list_tron_fonts():
    """Return recommended Tron-themed fonts (that actually exist)."""
    available = set(list_fonts())
    return [f for f in TRON_FONTS if f in available] + ["slant", "big"][:2]


def render_text(text, font="doom", width=80):
    """Render text as ASCII art using pyfiglet.

    Args:
        text: The text to render
        font: pyfiglet font name
        width: Max output width

    Returns:
        The ASCII art string, or error message if font not found.
    """
    if not text or not text.strip():
        return "(no text provided)"

    try:
        fig = pyfiglet.Figlet(font=font, width=width)
        result = fig.renderText(text)
        if not result or result.strip() == "":
            fig = pyfiglet.Figlet(font="slant", width=width)
            result = fig.renderText(text)
        return result.rstrip("\n")
    except Exception:
        try:
            fig = pyfiglet.Figlet(font="slant", width=width)
            return fig.renderText(text).rstrip("\n")
        except Exception as e:
            return f"ERROR: {e}"


def wrap_in_box(text, style="tron"):
    """Wrap ASCII art in a decorative box.

    Args:
        text: The ASCII art string (can be multi-line)
        style: Box style key from BOX_STYLES

    Returns:
        Text wrapped in a box with the chosen style.
    """
    lines = text.split("\n")
    if not lines:
        return text

    while lines and lines[-1].strip() == "":
        lines = lines[:-1]

    box = BOX_STYLES.get(style, BOX_STYLES["tron"])
    content_width = max(len(l) for l in lines) if lines else 0

    result = []
    result.append(f"{box['tl']}{box['h'] * (content_width + 2)}{box['tr']}")
    for line in lines:
        padding = content_width - len(line)
        result.append(f"{box['v']} {line}{' ' * padding} {box['v']}")
    result.append(f"{box['bl']}{box['h'] * (content_width + 2)}{box['br']}")

    return "\n".join(result)


def generate_tron_banner(text, font="doom", width=80, box_style="tron",
                         include_header=False, include_footer=False):
    """Generate a full Tron-themed ASCII art banner.

    Args:
        text: The text to render
        font: pyfiglet font
        width: Output width
        box_style: Border style key
        include_header: Add a Tron-style header line
        include_footer: Add a Tron-style footer line

    Returns:
        dict with:
          - raw: The rendered ASCII art (no box)
          - boxed: The rendered ASCII art in a box
          - banner: Full banner with optional header/footer + box
          - font: The font used
          - lines: Line count
          - width: Output width
    """
    raw = render_text(text, font=font, width=width)
    boxed = wrap_in_box(raw, style=box_style)

    banner_parts = []
    if include_header:
        header = random.choice(TRON_HEADERS)
        banner_parts.append(f"  {header}")
        banner_parts.append("")

    banner_parts.append(boxed)

    if include_footer:
        footer = random.choice(TRON_FOOTERS)
        banner_parts.append("")
        banner_parts.append(f"  {footer}")

    banner = "\n".join(banner_parts)

    return {
        "raw": raw,
        "boxed": boxed,
        "banner": banner,
        "font": font,
        "lines": len(raw.split("\n")),
        "content_width": max(len(l) for l in raw.split("\n")) if raw else 0,
    }


def _find_mono_font(size=28):
    """Find the first available monospace font on the system."""
    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for fp in font_paths:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def render_ascii_to_image(banner_text, output_path=None, width=1080, height=1080, subtext=""):
    """Render ASCII art banner as a terminal-style image for Facebook posting.

    Dark background, green monospace text, CRT scanline effect.
    Saves as square 1080x1080 PNG suitable for Facebook feed posts.

    Args:
        banner_text: The ASCII art string (with box, headers, etc.)
        output_path: Where to save the image. Auto-generated if None.
        width, height: Image dimensions (default: 1080x1080 square)
        subtext: Optional message rendered below the banner in readable mono text.

    Returns:
        Path to the saved image.
    """
    # Terminal colours
    BG_COLOR = (10, 12, 18)
    TEXT_COLOR = (0, 255, 0)
    DIM_TEXT = (0, 180, 0)
    BORDER_COLOR = (0, 80, 0)

    img = Image.new("RGB", (width, height), BG_COLOR)
    draw = ImageDraw.Draw(img)

    # Terminal bezel
    margin = 20
    draw.rectangle([margin, margin, width - margin, height - margin],
                   outline=BORDER_COLOR, width=2)

    pad_x, pad_y = 60, 60
    inner_w = width - pad_x * 2
    inner_h = height - pad_y * 2

    font = _find_mono_font(28)

    # Split into lines and clean up
    lines = [l for l in banner_text.split("\n")]
    while lines and lines[0].strip() == "":
        lines.pop(0)
    while lines and lines[-1].strip() == "":
        lines.pop()
    if not lines:
        lines = ["PDH WEB DEVELOPMENT"]

    # Measure character dimensions
    bbox = draw.textbbox((0, 0), "W", font=font)
    char_w = bbox[2] - bbox[0]
    line_h = bbox[3] - bbox[1] + 4

    # Shrink font if too many lines
    max_visible = inner_h // line_h
    if len(lines) > max_visible:
        for size in [24, 22, 20, 18, 16, 14, 12]:
            font = _find_mono_font(size)
            bbox = draw.textbbox((0, 0), "W", font=font)
            char_w = bbox[2] - bbox[0]
            line_h = bbox[3] - bbox[1] + 4
            max_visible = inner_h // line_h
            if len(lines) <= max_visible:
                break

    # Prepare subtext (wrapped)
    sub_lines = []
    sub_font = font
    sub_line_h = line_h
    if subtext:
        sub_font = _find_mono_font(max(12, int(line_h * 0.7)))
        sub_bbox = draw.textbbox((0, 0), "W", font=sub_font)
        sub_line_h = sub_bbox[3] - sub_bbox[1] + 4
        sub_max_chars = max(10, inner_w // max(1, sub_bbox[2] - sub_bbox[0]))
        sub_lines = _wrap_text(subtext, int(sub_max_chars))

    # Recalculate vertical layout with subtext
    banner_height = len(lines) * line_h
    sub_height = len(sub_lines) * sub_line_h
    gap = 30 if sub_lines else 0
    total_text_height = banner_height + gap + sub_height

    y_start = pad_y + (inner_h - total_text_height) // 2

    # Draw banner text with CRT alternating brightness
    for i, line in enumerate(lines):
        y = y_start + i * line_h
        bbox = draw.textbbox((0, 0), line, font=font)
        line_width = bbox[2] - bbox[0]
        x = pad_x + (inner_w - line_width) // 2
        colour = TEXT_COLOR if i % 2 == 0 else DIM_TEXT
        draw.text((x, y), line, fill=colour, font=font)

    # Draw subtext below banner
    sub_y = y_start + banner_height + gap
    for i, line in enumerate(sub_lines):
        y = sub_y + i * sub_line_h
        bbox = draw.textbbox((0, 0), line, font=sub_font)
        line_width = bbox[2] - bbox[0]
        x = pad_x + (inner_w - line_width) // 2
        draw.text((x, y), line, fill=(180, 255, 180), font=sub_font)

    # Scanlines
    scan_overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    scan_draw = ImageDraw.Draw(scan_overlay)
    for y in range(margin, height - margin, 4):
        scan_draw.line([(margin, y), (width - margin, y)], fill=(0, 0, 0, 20), width=1)
    img = Image.alpha_composite(img.convert("RGBA"), scan_overlay).convert("RGB")

    # Vignette
    vig = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    vd = ImageDraw.Draw(vig)
    for i in range(80):
        alpha = int(60 * (1 - i / 80))
        vd.ellipse([i, i, width - i, height - i], outline=(0, 0, 0, alpha), width=1)
    img = Image.alpha_composite(img.convert("RGBA"), vig).convert("RGB")

    # Save
    if not output_path:
        msg_hash = hashlib.md5((banner_text + subtext).encode()).hexdigest()[:12]
        output_dir = Path(os.path.dirname(os.path.abspath(__file__))) / "static" / "generated_images"
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = str(output_dir / f"ascii_art_{msg_hash}.png")

    img.save(output_path, "PNG", quality=95)
    return output_path


def _wrap_text(text, max_chars=30):
    """Wrap text into lines no longer than max_chars."""
    words = text.split()
    lines = []
    current = ""
    for word in words:
        if len(current) + len(word) + 1 <= max_chars:
            current = f"{current} {word}".strip()
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [text[:max_chars]]


def render_ascii_art_for_html(text, font="doom", box_style="tron"):
    """Generate ASCII art wrapped in an HTML <pre> tag with Tron styling.

    Returns HTML string for embedding in the dashboard.
    """
    result = generate_tron_banner(text, font=font, box_style=box_style,
                                  include_header=True, include_footer=True)
    escaped = html_mod.escape(result["banner"])
    return f'<pre class="ascii-art">{escaped}</pre>', result
