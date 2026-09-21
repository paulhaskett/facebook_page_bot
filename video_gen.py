"""
Video Generator for Facebook Page Manager.
Uses Hyperframes skill to create cinematic video content from client websites.

Pipeline:
1. Scrape client website for content
2. Generate Hyperframes script via LLM
3. Render frames as PNG images
4. Assemble into MP4 with ffmpeg
5. Upload to Facebook as video post
"""

import os
import re
import json
import time
import shutil
import hashlib
import tempfile
import subprocess
import sqlite3
import urllib.request
import urllib.parse
import html as html_mod
from pathlib import Path
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "dashboard.db")
GRAPH_URL = "https://graph.facebook.com/v18.0"

# Video output directory
VIDEO_DIR = Path(os.path.join(BASE_DIR, "static", "generated_videos"))
VIDEO_DIR.mkdir(parents=True, exist_ok=True)

# Frame render directory (temp)
FRAME_DIR = Path(tempfile.mkdtemp(prefix="hf_frames_"))

# Logo cache directory
LOGO_DIR = Path(os.path.join(BASE_DIR, "static", "logos"))
LOGO_DIR.mkdir(parents=True, exist_ok=True)


def _download_logo(url, client_name, page_id=None, page_token=None):
    """
    Try to download the client's logo from their Facebook page profile pic first,
    then website. Returns path to the cached logo or None.
    """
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
    
    base_domain = urllib.request.urlparse(url).netloc
    
    # URLs to try, in priority order
    candidates = [
        f"https://{base_domain}/images/logo.png",
        f"https://{base_domain}/opengraph-image.png",
        f"https://{base_domain}/og-image.png",
        f"https://{base_domain}/og.jpg",
        f"https://{base_domain}/logo.png",
        f"https://{base_domain}/logo.jpg",
        f"https://{base_domain}/logo.svg",
        f"https://{base_domain}/images/logo.jpg",
        f"https://{base_domain}/img/logo.png",
        f"https://{base_domain}/img/logo.jpg",
        f"https://{base_domain}/assets/logo.png",
        f"https://{base_domain}/assets/logo.jpg",
        f"https://{base_domain}/favicon.ico",
    ]
    
    for candidate_url in candidates:
        try:
            req = urllib.request.Request(candidate_url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            })
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = resp.read()
                if len(data) < 100:
                    continue
                # Check content-type header
                ct = resp.headers.get("Content-Type", "")
                if "image" not in ct and "icon" not in ct:
                    continue
                # Validate with PIL before caching
                from PIL import Image
                with open(cache_path, "wb") as f:
                    f.write(data)
                try:
                    Image.open(cache_path).verify()
                    print(f"  Downloaded logo from {candidate_url}")
                    return str(cache_path)
                except Exception:
                    cache_path.unlink(missing_ok=True)
                    continue
        except Exception:
            continue
    
    return None

# ============================================================
# STEP 1: Website Scraper
# ============================================================

def scrape_website(url, max_pages=15):
    """
    Scrape a website for content relevant to video generation.
    Returns dict with: title, description, tagline, about, services, projects, pages_scraped
    """
    if not url.startswith("http"):
        url = f"https://{url}"
    
    base_domain = urllib.request.urlparse(url).netloc
    pages_to_scrape = [url]
    # Common pages to try — including WHMCS and hosting-specific paths
    for path in ["/", "/about", "/services", "/webhosting", "/web-hosting", "/hosting",
                 "/whmcs", "/whmcs/", "/whmcs/index.php",
                 "/projects", "/portfolio", "/blog", "/pricing"]:
        full = f"https://{base_domain}{path}"
        if full not in pages_to_scrape:
            pages_to_scrape.append(full)
    
    all_text = []
    pages_scraped = []
    title = ""
    description = ""
    
    for page_url in pages_to_scrape[:max_pages]:
        try:
            req = urllib.request.Request(page_url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-GB,en;q=0.5",
            })
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            
            # Extract meta
            if not title:
                title_match = re.search(r'<title[^>]*>(.*?)</title>', raw, re.DOTALL | re.IGNORECASE)
                if title_match:
                    title = re.sub(r'<[^>]+>', '', title_match.group(1)).strip()
            
            if not description:
                desc_match = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)["\']', raw, re.IGNORECASE)
                if not desc_match:
                    desc_match = re.search(r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']*)["\']', raw, re.IGNORECASE)
                if desc_match:
                    description = desc_match.group(1).strip()
            
            # Extract text content
            text = re.sub(r'<script[^>]*>.*?</script>', '', raw, flags=re.DOTALL | re.IGNORECASE)
            text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL | re.IGNORECASE)
            text = re.sub(r'<[^>]+>', ' ', text)
            text = html_mod.unescape(text)
            text = re.sub(r'\s+', ' ', text).strip()
            
            if len(text) > 50:  # Only count pages with real content
                all_text.append(text)
                pages_scraped.append(page_url)
        except Exception:
            continue
    
    combined = " ".join(all_text)
    
    # Extract key phrases (sentences with useful content)
    sentences = re.split(r'[.!?]+', combined)
    key_sentences = [s.strip() for s in sentences if len(s.strip()) > 20 and len(s.strip()) < 200][:20]
    
    # Try to identify services/projects (capitalised phrases, list items)
    services = []
    for text in all_text:
        # Look for project/service patterns
        items = re.findall(r'([A-Z][A-Za-z\s&]+)(?:\s*[-:–]\s*|\s{2,})', text)
        services.extend([i.strip() for i in items if len(i.strip()) > 3 and len(i.strip()) < 60][:10])
    services = list(dict.fromkeys(services))[:8]  # Dedupe and limit
    
    return {
        "title": title,
        "description": description,
        "tagline": description,  # Often the same
        "about": key_sentences[0] if key_sentences else "",
        "key_sentences": key_sentences[:10],
        "services": services,
        "pages_scraped": pages_scraped,
        "raw_text": combined[:6000],
    }


# ============================================================
# STEP 2: Hyperframes Script Generator
# ============================================================

def generate_hyperframes_script(website_data, client_name, brand_style=None, perspective="third_person"):
    """
    Generate a Hyperframes video script from website content.
    Uses the LLM to create frame-by-frame content following the skill format.
    Returns dict with frames list and metadata.
    """
    # Import OpenRouter key
    api_key = _get_openrouter_key()
    if not api_key:
        return None, "No AI API key configured"
    
    # Build the prompt
    brand_info = ""
    if brand_style:
        colours = brand_style.get("colours", {})
        vibe = brand_style.get("style_vibe", "")
        theme = brand_style.get("theme", "")
        brand_info = f"""
Brand style: {vibe} / {theme}
Brand colours: primary={colours.get('primary','')}, accent={colours.get('accent','')}, background={colours.get('background','')}
"""
    
    # Perspective instruction for the LLM
    perspective_rule = (
        "Use 'I'/'me'/'my' - this is a sole trader speaking (first person)."
        if perspective == "first_person"
        else "Use 'we'/'us'/'our' - written from a business perspective (third person)."
    )

    prompt = f"""You are creating a video script for a Facebook post.

Business: {client_name}
Website content:
- Title: {website_data.get('title', '')}
- Tagline: {website_data.get('tagline', '')}
- About: {website_data.get('about', '')}
- Key points: {', '.join(website_data.get('key_sentences', [])[:5])}
- Services/Projects: {', '.join(website_data.get('services', [])[:6])}
{brand_info}

Create a cinematic video script with 6-8 frames following these rules:
- Frame 1 = HOOK (one data point, counterintuitive fact, or question about their industry)
- Frames 2-6 = Showcase what they do, their expertise, their difference
- Final frame = CTA (visit website, get in touch, etc.)
|- Each frame: ONE complete sentence, 6-10 words. Text will display on mobile so keep it punchy.
|- CRITICAL: Each frame text MUST start with a capital letter and end with . or ! or ?. No exceptions.
|- CRITICAL: Never start a frame text with a lowercase word (like "of", "the", "that", "with") — that means the opening was cut off.
- Dark background + neon accent colour scheme (cinematic)
|- UK spelling, conversational tone, no engagement bait
|- CRITICAL RULE: Never open Frame 1 (the hook) with a negative statement about the business, its customers, or their problems. Never start with phrases like "slow websites", "bad hosting", "outdated design", "frustrating experience", "terrible performance" or any other negative framing. This makes it sound like the business sells or causes these problems.
|- CORRECT hook example: "I build modern, fast websites for UK businesses." (positive, benefit-focused)
|- INCORRECT hook example: "Slow websites? It's a common problem." (starts with the negative — forbidden)
|- If referencing a statistic, frame as opportunity not problem: "80% of UK businesses are going digital — be one of them." ✓ NOT "80% of UK sites are too slow." ✗
|- {perspective_rule}

Output EXACTLY in this JSON format (valid JSON only, no markdown):
{{
  "frames": [
    {{
      "number": 1,
      "text": "The hook text here",
      "subtext": "optional smaller text below",
      "duration_ms": 3000,
      "transition": "fade",
      "scene_type": "hook"
    }}
  ],
  "meta": {{
    "total_frames": 6,
    "total_duration_ms": 20000,
    "accent_colour": "#00ff00",
    "bg_colour": "#0a0a0a"
  }}
}}

Generate the JSON now:"""

    try:
        import requests
        resp = requests.post(
            OR_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": "openrouter/free",
                "messages": [
                    {"role": "system", "content": "You are a video script writer specialising in short-form cinematic social media content. Output valid JSON only."},
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": 5000,
                "temperature": 0.8,
            },
            timeout=30,
        )
        data = resp.json()
        if "choices" not in data:
            return None, f"LLM error: {json.dumps(data)[:300]}"
        
        content = data["choices"][0]["message"]["content"] or ""
        content = content.strip()
        
        # Check for empty content (thinking models can burn tokens on reasoning)
        if not content:
            return None, "LLM returned empty content — model may have consumed tokens on reasoning"

        # Extract JSON from response (handle markdown code blocks)
        json_match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', content, re.DOTALL)
        if json_match:
            content = json_match.group(1)
        else:
            # Try to find raw JSON
            json_match = re.search(r'\{.*\}', content, re.DOTALL)
            if json_match:
                content = json_match.group(0)
        
        script = json.loads(content)
        
        # Post-generation check: reject scripts where Frame 1 leads with a negative
        frame1_text = ""
        frames_list = script.get("frames", [])
        if frames_list:
            frame1_text = frames_list[0].get("text", "").strip().lower()
        
        # Check for negative/problem-focused lead-ins on Frame 1
        negative_leads = ["slow websites", "slow site", "bad hosting", "outdated design",
                          "frustrating", "terrible", "awful", "horrible",
                          "slow speed", "poor performance", "struggling with",
                          "your website is", "your site is"]
        needs_regenerate = False
        if any(nl in frame1_text for nl in negative_leads):
            print(f"[VideoGen] Frame 1 has negative lead-in: '{frames_list[0].get('text','')}' — regenerating with strict positive rule")
            needs_regenerate = True
        
        if needs_regenerate:
            # Make a second attempt with even stricter instruction
            strict_prompt = prompt + "\n\n!!! LAST ATTEMPT — Frame 1 MUST be a positive, benefit-focused statement. DO NOT start with 'slow', 'bad', 'frustrating', or any problem-focused language. Start with what the business does right. Example: 'I build modern, fast websites for UK businesses.' Now generate again:"
            resp2 = requests.post(OR_URL, headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }, json={
                "model": "openrouter/free",
                "messages": [
                    {"role": "system", "content": "You are a video script writer. Output valid JSON only. Frame 1 MUST be positive and benefit-focused."},
                    {"role": "user", "content": strict_prompt},
                ],
                "max_tokens": 5000,
                "temperature": 0.8,
            }, timeout=30)
            data2 = resp2.json()
            if "choices" in data2:
                content2 = data2["choices"][0]["message"]["content"] or ""
                content2 = content2.strip()
                json_match2 = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', content2, re.DOTALL)
                if json_match2:
                    content2 = json_match2.group(1)
                else:
                    json_match2 = re.search(r'\{.*\}', content2, re.DOTALL)
                    if json_match2:
                        content2 = json_match2.group(0)
                script = json.loads(content2)
                frames_list = script.get("frames", [])
        
        # Validate and fix frame text - ensure complete sentences
        for f in script.get("frames", []):
            if "text" in f:
                t = f["text"].strip()
                # Remove trailing fragments - if it starts lowercase mid-phrase
                # or ends without punctuation, try to clean it
                if t and not t[0].isupper() and t[0].isalpha():
                    # Likely a fragment - prefix wasn't included
                    pass  # Flag for logging but let it render
                # Ensure ends with punctuation for readability
                if t and not t[-1] in ".!?":
                    f["text"] = t + "."
        
        # Post-generation fix: if any frame text starts with lowercase, 
        # regenerate that frame with a reasonable fallback
        fixed_frames = []
        for f in script.get("frames", []):
            t = f.get("text", "").strip()
            if t and not t[0].isupper() and t[0].isalpha():
                # Fragment detected - replace with sensible fallback
                scene = f.get("scene_type", "")
                fallbacks = {
                    "hook": "We build digital experiences that drive results.",
                    "showcase": "Expert design and development for your business.",
                    "cta": "Get in touch to start your project today.",
                }
                f["text"] = fallbacks.get(scene, "Professional web development services.")
                print(f"[VideoGen] Fixed fragment in frame {f.get('number', '?')}: '{t}' -> '{f['text']}'")
            fixed_frames.append(f)
        script["frames"] = fixed_frames
        
        # Log generated script for debugging
        print(f"[VideoGen] Generated script: {json.dumps(script, indent=2)}")
        return script, None
        
    except json.JSONDecodeError as e:
        return None, f"JSON parse error: {e}. Raw: {content[:500]}"
    except Exception as e:
        return None, f"Script generation error: {e}"


# ============================================================
# STEP 3: Frame Renderer (HTML -> PNG)
# ============================================================

def _overlay_logo_on_frame(frame_path, logo_path):
    """Overlay a logo image onto the bottom-right of a rendered frame."""
    if not logo_path or not os.path.exists(logo_path):
        return
    try:
        from PIL import Image
        frame = Image.open(frame_path).convert("RGBA")
        logo = Image.open(logo_path).convert("RGBA")
        logo_w = 150
        ratio = logo_w / logo.width
        logo_h = int(logo.height * ratio)
        logo = logo.resize((logo_w, logo_h), Image.LANCZOS)
        pad = 30
        x = frame.width - logo_w - pad
        y = frame.height - logo_h - pad
        frame.paste(logo, (x, y), logo)
        frame.convert("RGB").save(frame_path)
    except Exception as e:
        print(f"  Logo overlay skipped: {e}")


def render_frames(script, brand_style=None, output_dir=None, logo_path=None):
    """
    Render each frame of the Hyperframes script as a PNG image.
    Uses ffmpeg with drawtext/drawbox filters — no browser needed.
    Renders at 1080x1920 (9:16 portrait) for mobile-friendly Facebook feed.
    Returns list of (frame_path, duration_ms) tuples.
    """
    if output_dir is None:
        output_dir = FRAME_DIR
    else:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
    
    frames = script.get("frames", [])
    meta = script.get("meta", {})
    accent = meta.get("accent_colour", "#00ff00")
    bg = meta.get("bg_colour", "#0a0a0a")
    
    # Override with brand colours if available
    if brand_style and brand_style.get("colours"):
        c = brand_style["colours"]
        accent = c.get("accent", c.get("primary", accent))
        bg = c.get("background", bg)
    
    # Square resolution for Facebook feed
    W = 1080
    H = 1080
    
    frame_paths = []
    
    # Generate faded logo background once
    faded_bg_path = None
    faded_logo_center = None
    if logo_path and os.path.exists(logo_path):
        try:
            from PIL import Image as PILImage
            logo = PILImage.open(logo_path).convert("RGBA")
            target_w = int(min(W, H) * 0.7)
            ratio = target_w / logo.width
            target_h = int(logo.height * ratio)
            if target_h > H * 0.7:
                ratio = (H * 0.7) / logo.height
                target_w = int(logo.width * ratio)
                target_h = int(logo.height * ratio)
            logo_resized = logo.resize((target_w, target_h), PILImage.LANCZOS)
            
            # Reduce opacity to ~15% (faded watermark)
            faded = PILImage.new("RGBA", logo_resized.size, (0, 0, 0, 0))
            pixels = logo_resized.load()
            faded_pixels = faded.load()
            for y in range(logo_resized.height):
                for x in range(logo_resized.width):
                    r, g, b, a = pixels[x, y]
                    if a > 0:
                        faded_pixels[x, y] = (r, g, b, max(1, int(a * 0.15)))
            
            faded_logo_center = faded
            faded_bg_path = str(output_dir / "_faded_logo_bg.png")
            # We'll render each color-specific bg when we know the colour
        except Exception as e:
            print(f"  Failed to create faded logo: {e}")
    
    for i, frame in enumerate(frames):
        frame_num = frame.get("number", i + 1)
        text = frame.get("text", "")
        subtext = frame.get("subtext", "")
        duration_ms = frame.get("duration_ms", 3000)
        
        output_path = str(output_dir / f"frame_{frame_num:02d}.png")
        
        # Convert hex to ffmpeg format (0xRRGGBB)
        accent_ff = accent.replace("#", "0x")
        bg_ff = bg.replace("#", "0x")
        
        # Find font
        font_path = _get_font_path()
        
        # Word-wrap text for mobile portrait
        wrapped = _wrap_text(text, max_chars=28)  # returns text with \x00NL\x00 sentinels
        lines = wrapped.split("\x00NL\x00")
        safe_sub = _escape_ffmpeg_text(subtext) if subtext else ""
        scene = frame.get("scene_type", "")
        safe_scene = _escape_ffmpeg_text(scene).upper() if scene else ""
        
        # Build filter chain
        filter_parts = []
        
        # Main title — render each wrapped line as a separate drawtext filter
        # This avoids ffmpeg's unreliable \n handling in filter args
        title_y = int(H * 0.38)  # center vertically for square
        line_height = 66  # spacing between lines at fontsize 54
        drawn_lines = 0
        for li, line in enumerate(lines):
            if not line.strip():
                continue
            safe_line = _escape_ffmpeg_text(line)
            line_y = title_y + drawn_lines * line_height
            drawn_lines += 1
            if font_path:
                safe_font = font_path.replace("\\", "\\\\").replace(":", "\\:")
                filter_parts.append(
                    f"drawtext=fontfile='{safe_font}':text={safe_line}:fontsize=54:fontcolor=white@0.95:x=(w-text_w)/2:y={line_y}:shadowcolor=black@0.8:shadowx=3:shadowy=3"
                )
            else:
                filter_parts.append(
                    f"drawtext=text={safe_line}:fontsize=54:fontcolor=white@0.95:x=(w-text_w)/2:y={line_y}:shadowcolor=black@0.8:shadowx=3:shadowy=3"
                )
        
        # Accent line — below all text lines
        last_text_y = title_y + (drawn_lines - 1) * line_height if drawn_lines > 0 else title_y
        accent_line_y = last_text_y + line_height + 30
        filter_parts.append(f"drawbox=x=(w/2-80):y={accent_line_y}:w=160:h=4:color={accent_ff}@0.8:t=fill")
        
        # Subtext
        if safe_sub:
            sub_y = accent_line_y + 60
            if font_path:
                filter_parts.append(
                    f"drawtext=fontfile={font_path}:text={safe_sub}:fontsize=26:fontcolor={accent_ff}@0.9:x=(w-text_w)/2:y={sub_y}:text_align=M"
                )
            else:
                filter_parts.append(
                    f"drawtext=text={safe_sub}:fontsize=26:fontcolor={accent_ff}@0.9:x=(w-text_w)/2:y={sub_y}:text_align=M"
                )
        
        # Frame counter — bottom-right
        filter_parts.append(f"drawtext=text='{frame_num}/{len(frames)}':fontsize=18:fontcolor=white@0.25:x=w-tw-30:y=h-th-25")
        
        # Scene label — top-left
        if safe_scene:
            filter_parts.append(f"drawtext=text='{safe_scene.upper()}':fontsize=14:fontcolor={accent_ff}@0.5:x=30:y=30:box=1:boxcolor=black@0.5:boxborderw=6")
        
        # Brand watermark — bottom-center
        filter_parts.append(f"drawtext=text='PDH Web Development':fontsize=16:fontcolor={accent_ff}@0.4:x=(w-text_w)/2:y=h-60:text_align=M")
        
        filter_str = ",".join(filter_parts)
        
        # Use faded logo background if available, else solid colour
        if faded_logo_center is not None and faded_bg_path:
            # Generate background with faded logo for this colour
            from PIL import Image as PILImage
            rgb_colour = tuple(int(bg_ff[i:i+2], 16) for i in (2, 4, 6))  # 0xRRGGBB -> (R,G,B)
            bg_img = PILImage.new("RGB", (W, H), rgb_colour)
            logo_x = (W - faded_logo_center.width) // 2
            logo_y = (H - faded_logo_center.height) // 2
            bg_img.paste(faded_logo_center, (logo_x, logo_y), faded_logo_center)
            bg_img.save(faded_bg_path)
            
            cmd = [
                "ffmpeg", "-y",
                "-i", faded_bg_path,
                "-vf", filter_str,
                "-frames:v", "1",
                "-update", "1",
                output_path
            ]
        else:
            cmd = [
                "ffmpeg", "-y",
                "-f", "lavfi",
                "-i", f"color=c={bg_ff}:s={W}x{H}:d=1",
                "-vf", filter_str,
                "-frames:v", "1",
                "-update", "1",
                output_path
            ]
        
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if result.returncode == 0 and os.path.exists(output_path):
                frame_paths.append((output_path, duration_ms))
                print(f"  Frame {frame_num} OK")
            else:
                print(f"  Frame {frame_num} failed: {result.stderr[:150]}")
                # Fallback: solid colour frame
                subprocess.run([
                    "ffmpeg", "-y", "-f", "lavfi",
                    "-i", f"color=c={bg_ff}:s={W}x{H}:d=1",
                    "-frames:v", "1", "-update", "1", output_path
                ], capture_output=True, timeout=15)
                if os.path.exists(output_path):
                    if logo_path and os.path.exists(logo_path):
                        _overlay_logo_on_frame(output_path, logo_path)
                    frame_paths.append((output_path, duration_ms))
        except Exception as e:
            print(f"  Frame {frame_num} error: {e}")
    
    return frame_paths


def _get_font_path():
    """Find a usable TTF font on the system."""
    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    ]
    for fp in font_paths:
        if os.path.exists(fp):
            return fp
    return None


def _escape_ffmpeg_text(text):
    """Escape text for ffmpeg drawtext filter."""
    if not text:
        return ""
    # Order matters: backslash first, then others
    text = text.replace("\\", "\\\\")
    text = text.replace(":", "\\:")
    text = text.replace("'", "\\'")
    text = text.replace("%", "\\%")
    text = text.replace(",", "\\,")
    text = text.replace("[", "\\[")
    text = text.replace("]", "\\]")
    text = text.replace("=", "\\=")
    text = text.replace(";", "\\;")
    text = text.replace("@", "\\@")
    text = text.replace("#", "\\#")
    return text


def _wrap_text(text, max_chars=28):
    """Word-wrap text to keep lines within max_chars for mobile portrait.
    Inserts a sentinel marker between lines, then _escape_ffmpeg_text preserves
    it; it's converted to \\n (ffmpeg newline) afterwards."""
    if not text:
        return ""
    words = text.split()
    lines = []
    current = []
    current_len = 0
    for word in words:
        word_len = len(word)
        if current_len + word_len + len(current) > max_chars and current:
            lines.append(" ".join(current))
            current = [word]
            current_len = word_len
        else:
            current.append(word)
            current_len += word_len
    if current:
        lines.append(" ".join(current))
    return "\x00NL\x00".join(lines)  # sentinel — not touched by _escape_ffmpeg_text


# ============================================================
# STEP 4: Video Assembler (frames -> MP4)
# ============================================================

def assemble_video(frame_paths, output_path, transition_duration=0.6):
    """
    Assemble rendered frames into an MP4 video with fade transitions.
    frame_paths: list of (path, duration_ms) tuples
    """
    if not frame_paths:
        return False, "No frames to assemble"
    
    # Create a concat file for ffmpeg
    concat_dir = Path(os.path.dirname(frame_paths[0][0]))
    concat_file = concat_dir / "concat.txt"
    
    # For simple assembly: use the concat demuxer with image2 pipe
    # Each frame needs to be repeated for its duration at 30fps
    fps = 30
    
    with open(concat_file, "w") as f:
        for frame_path, duration_ms in frame_paths:
            duration_s = duration_ms / 1000.0
            f.write(f"file '{frame_path}'\n")
            f.write(f"duration {duration_s}\n")
        # Last frame needs to be listed again (ffmpeg quirk)
        f.write(f"file '{frame_paths[-1][0]}'\n")
    
    cmd = [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_file),
        "-vf", f"fps={fps},format=yuv420p",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-movflags", "+faststart",
        "-pix_fmt", "yuv420p",
        str(output_path),
    ]
    
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode == 0 and os.path.exists(output_path):
            size_mb = os.path.getsize(output_path) / (1024 * 1024)
            return True, f"Video created: {size_mb:.1f}MB"
        else:
            return False, f"ffmpeg error: {result.stderr[:500]}"
    except subprocess.TimeoutExpired:
        return False, "Video assembly timed out"
    except Exception as e:
        return False, f"Assembly error: {e}"


# ============================================================
# STEP 5: Facebook Video Upload
# ============================================================

def upload_facebook_video(page_id, token, video_path, title="", description=""):
    """
    Upload a video to Facebook using the Graph API.
    Uses the /videos endpoint for page video uploads.
    """
    import requests
    
    file_size = os.path.getsize(video_path)
    
    # Step 1: Start upload session (Resumable Upload Protocol)
    start_url = f"{GRAPH_URL}/{page_id}/videos"
    start_params = {
        "access_token": token,
        "upload_phase": "start",
        "file_size": file_size,
    }
    
    try:
        resp = requests.post(start_url, data=start_params, timeout=30)
        start_data = resp.json()
        
        if "upload_session_id" not in start_data:
            return None, f"Upload start failed: {json.dumps(start_data)[:300]}"
        
        upload_session_id = start_data["upload_session_id"]
        video_id = start_data.get("video_id")
        
        # Step 2: Transfer the file in chunks
        chunk_size = 4 * 1024 * 1024  # 4MB chunks
        start_offset = 0
        
        with open(video_path, "rb") as f:
            while start_offset < file_size:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                
                transfer_params = {
                    "access_token": token,
                    "upload_phase": "transfer",
                    "upload_session_id": upload_session_id,
                    "start_offset": start_offset,
                }
                
                files = {"video_file_chunk": ("video.mp4", chunk, "video/mp4")}
                transfer_resp = requests.post(
                    start_url,
                    data=transfer_params,
                    files=files,
                    timeout=60,
                )
                transfer_data = transfer_resp.json()
                
                start_offset = int(transfer_data.get("start_offset", start_offset + len(chunk)))
        
        # Step 3: Finish the upload
        finish_params = {
            "access_token": token,
            "upload_phase": "finish",
            "upload_session_id": upload_session_id,
            "title": title,
            "description": description,
        }
        
        finish_resp = requests.post(start_url, data=finish_params, timeout=30)
        finish_data = finish_resp.json()
        
        if finish_data.get("success") or video_id:
            return video_id, None
        else:
            return video_id, f"Finish response: {json.dumps(finish_data)[:300]}"
            
    except Exception as e:
        return None, f"Upload error: {e}"


# ============================================================
# MAIN PIPELINE
# ============================================================

def generate_video_for_client(client_id, dry_run=False):
    """
    Full pipeline: scrape website -> generate script -> render frames -> assemble video -> upload to FB.
    Returns (video_path, fb_video_id, error) tuple.
    """
    from database import get_client
    
    client = get_client(client_id)
    if not client:
        return None, None, f"Client {client_id} not found"
    
    client_name = client["name"]
    website = client.get("website", "")
    page_id = client["page_id"]
    token = client["page_token"]
    brand_style = client.get("brand_style") or {}
    post_settings = client.get("post_settings") or {}
    personality_id = client.get("personality_id")
    perspective = post_settings.get("perspective", "third_person")
    
    if not website:
        return None, None, f"No website configured for {client_name}"
    
    print(f"[VideoGen] Starting video generation for {client_name} ({website})")
    
    # Step 1: Scrape website
    print(f"[VideoGen] Scraping {website}...")
    website_data = scrape_website(website)
    if not website_data.get("raw_text"):
        return None, None, "Could not scrape website content"
    print(f"[VideoGen] Scraped {len(website_data['pages_scraped'])} pages, {len(website_data['raw_text'])} chars")
    
    # Step 2: Generate Hyperframes script
    print(f"[VideoGen] Generating video script via LLM...")
    script, err = generate_hyperframes_script(website_data, client_name, brand_style, perspective=perspective)
    if err:
        return None, None, f"Script generation failed: {err}"
    print(f"[VideoGen] Generated {len(script.get('frames', []))} frames")
    
    # Step 3: Render frames
    print(f"[VideoGen] Rendering frames...")
    video_hash = hashlib.md5(f"{client_name}{time.time()}".encode()).hexdigest()[:8]
    frame_dir = VIDEO_DIR / f"frames_{video_hash}"
    frame_dir.mkdir(parents=True, exist_ok=True)
    
    # Try to download logo for overlay
    logo_path = _download_logo(website, client_name, page_id=page_id, page_token=token)
    if logo_path:
        print(f"[VideoGen] Using logo: {logo_path}")
    
    frame_paths = render_frames(script, brand_style, output_dir=frame_dir, logo_path=logo_path)
    if not frame_paths:
        return None, None, "Frame rendering failed"
    print(f"[VideoGen] Rendered {len(frame_paths)} frames")
    
    # Step 4: Assemble video
    video_filename = f"video_{client_id}_{video_hash}.mp4"
    video_path = str(VIDEO_DIR / video_filename)
    print(f"[VideoGen] Assembling video...")
    success, msg = assemble_video(frame_paths, video_path)
    if not success:
        return None, None, f"Video assembly failed: {msg}"
    print(f"[VideoGen] {msg}")
    
    if dry_run:
        return video_path, None, None  # Don't upload
    
    # Step 5: Upload to Facebook
    print(f"[VideoGen] Uploading to Facebook...")
    video_id, err = upload_facebook_video(
        page_id, token, video_path,
        title=f"{client_name} - Check this out!",
        description=website_data.get("description", f"Video content for {client_name}"),
    )
    if err:
        return video_path, None, f"Video created but upload failed: {err}"
    
    print(f"[VideoGen] Posted video: {video_id}")
    
    # Log the video post
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.execute("""
            INSERT INTO posts (client_id, post_id, message, content_type, posted_at)
            VALUES (?, ?, ?, ?, ?)
        """, (client_id, video_id, f"[Video] {client_name}", "video", datetime.now().isoformat()))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"[VideoGen] Warning: could not log post: {e}")
    
    # Cleanup frames
    try:
        shutil.rmtree(frame_dir)
    except Exception:
        pass
    
    return video_path, video_id, None


OR_URL = "https://openrouter.ai/api/v1/chat/completions"

def _get_openrouter_key():
    """Read OpenRouter API key from .env file."""
    search_paths = [
        os.path.join(BASE_DIR, ".env"),
        "/opt/data/.env",
        os.path.expanduser("~/.env"),
    ]
    for env_path in search_paths:
        if os.path.exists(env_path):
            with open(env_path) as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("#"):
                        continue
                    # Match any var with OPENROUTER and API in the name
                    if "OPENROUTER" in s and "API" in s and "=" in s:
                        parts = s.split("=", 1)
                        if len(parts) == 2:
                            v = parts[1].strip()
                            if len(v) > 20:
                                return v
    return os.environ.get("OPENROUTER_API_KEY", "")
