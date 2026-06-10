"""
Personality Engine for Facebook Page Manager.

Rule-based system that:
1. Suggests a personality based on business category/website signals
2. Generates content matched to that personality
3. Enforces Facebook Community Standards compliance
4. Provides per-client content pools that override personality defaults
"""

import random
import re
from datetime import datetime

# ============================================================
# FACEBOOK COMMUNITY STANDARDS SAFETY FILTER
# ============================================================
# Blocks content that could violate FB policies.
# This is a last line of defence — not exhaustive but catches
# the most common violation patterns.
# ============================================================

FB_PROHIBITED_PATTERNS = [
    # Hate speech / discrimination
    r'\b(nigger|nigga|faggot|retard|chink|wetback|gook|kike|spic)\b',
    # Sexual content
    r'\b(sex\s*porn|xxx\s*video|onlyfans\s*free|nude\s*pic|dick\s*pic)\b',
    # Violence / threats
    r'\b(kill\s*(yourself|him|her|them)|shoot\s*up|bomb\s*making)\b',
    # Scams / misleading
    r'\b(make\s*\$\d+k\s*(daily|weekly|from\s*home)|get\s*rich\s*quick|guaranteed\s*returns|double\s*your\s*money)\b',
    # Drugs
    r'\b(buy\s*(cocaine|heroin|weed|marijuana|pills)|drug\s*dealer)\b',
    # Dangerous misinformation
    r'\b(vaccine\s*(poison|microchip|5g)|cure\s*cancer|miracle\s*cure)\b',
    # Harassment patterns
    r'\b(doxx?ing?|swatting?)\b',
]

FB_PROHIBITED_REGEX = re.compile('|'.join(FB_PROHIBITED_PATTERNS), re.IGNORECASE)

# Words that are fine individually but suspicious in combination
FB_SUSPICIOUS_COMBOS = [
    (r'\bfree\b.*\b(click|link|giveaway|prize|win)\b', 'potential scam pattern'),
    (r'\b(urgent|act now|limited time|expires? today)\b.*\b(buy|order|purchase)\b', 'aggressive sales pressure'),
    (r'\b(weight loss\b.*\b(magic|miracle|secret|doctors hate))\b', 'health misinformation'),
]


def check_content_safety(message):
    """
    Check if content is safe to post per Facebook Community Standards.
    Returns (is_safe, reason) tuple.
    """
    if not message:
        return False, "Empty message"

    # Check prohibited patterns
    match = FB_PROHIBITED_REGEX.search(message)
    if match:
        return False, f"Prohibited content detected: '{match.group()}'"

    # Check suspicious combinations
    for pattern, reason in FB_SUSPICIOUS_COMBOS:
        if re.search(pattern, message, re.IGNORECASE):
            return False, f"Suspicious pattern: {reason}"

    # Check for ALL CAPS shouting (more than 70% caps in words)
    words = message.split()
    if len(words) > 3:
        caps_words = sum(1 for w in words if w.isupper() and len(w) > 1)
        if caps_words / len(words) > 0.7:
            return False, "Excessive capitalisation — looks like spam"

    # Check for excessive emoji (more than 5 emojis per line)
    emoji_pattern = re.compile(r'[\U0001F600-\U0001F64F\U0001F300-\U0001F5FF\U0001F680-\U0001F6FF\U0001F1E0-\U0001F1FF\U00002702-\U000027B0\U0001F900-\U0001F9FF\U0001FA00-\U0001FA6F\U0001FA70-\U0001FAFF]')
    for line in message.split('\n'):
        emojis = emoji_pattern.findall(line)
        if len(emojis) > 5:
            return False, "Excessive emoji use — looks spammy"

    # Check for excessive repetition
    if len(words) > 5:
        unique_ratio = len(set(w.lower() for w in words)) / len(words)
        if unique_ratio < 0.4:
            return False, "Excessive word repetition — looks like spam"

    return True, "OK"


# ============================================================
# PERSONALITY CONTENT TEMPLATES
# ============================================================
# Each personality has content pools that are used when no
# client-specific pool exists. These are starting points —
# clients can override with their own pools.
# ============================================================

PERSONALITY_CONTENT = {
    # 1: Professional & Helpful
    1: {
        "tech_tip": [
            {"message": "Quick one for anyone running a website.\n\nIf you've got plugins or extensions installed that you're not actually using, get rid of them. Not deactivate — delete.\n\nOutdated plugins are one of the most common ways small business sites get compromised. If you're not using it, it's just a risk.\n\nWhen did you last audit what's running on your site?", "type": "tech_tip"},
            {"message": "Something we see a lot: businesses paying for hosting that's genuinely holding them back.\n\nIf your site takes more than 3 seconds to load on mobile, you're losing visitors. Google also uses speed as a ranking factor, so a slow site means fewer people find you in the first place.\n\nThe fix is often straightforward — better hosting, compressed images, proper caching.\n\nHow fast does your site load? Most people have no idea.", "type": "tech_tip"},
            {"message": "Right, this one's important.\n\nWhen was the last time you backed up your website? And we mean properly — automated daily backups, stored somewhere separate from your hosting.\n\nIf the answer is 'I'm not sure' or 'my hosting does it', go check right now. We've seen too many businesses lose everything because they assumed backups were running and they weren't.\n\nIt takes five minutes to set up and could save your business.", "type": "tech_tip"},
        ],
        "engagement": [
            {"message": "Genuine question for business owners: when was the last time you actually looked at your own website?\n\nNot thought about it. Actually visited it, clicked around, filled in your contact form.\n\nYou might be surprised what you find.\n\nWhen did you last check yours?", "type": "engagement"},
            {"message": "Quick poll for anyone who's got a website:\n\nHow did you end up with your current one?\n\nA) Built it myself\nB) Paid someone to build it\nC) Inherited it from a previous owner\nD) Still don't have one\n\nNo wrong answers. Genuinely curious what the split looks like.", "type": "engagement"},
        ],
        "story": [
            {"message": "Had a client come to us last month who'd been running their website on the same hosting for about 7 years.\n\nThey'd never thought to question it. It was working, sort of.\n\nWe moved them to better hosting, sorted out a few things that had been broken for ages, and their site went from taking 8 seconds to load to under 2.\n\nThey rang us last week saying they'd already noticed more enquiries coming through.\n\nSometimes the fix is simpler than you think.", "type": "story"},
        ],
        "promo": [
            {"message": "If you're a small business and your website isn't bringing in enquiries, it's probably not doing its job.\n\nWe work with UK businesses to get their websites actually working for them — not just looking nice, but genuinely bringing in customers.\n\nNo big agency prices. No jargon. Just a website that does what it's supposed to.\n\nDrop us a message if you want an honest opinion on what you've got.", "type": "promo"},
        ],
        "myth": [
            {"message": "Myth: 'My business is too small to need a proper website.'\n\nReality: It's exactly the opposite. Small businesses need a good website more than anyone because you don't have the brand recognition to fall back on.\n\nWhen someone hears about you and GoogLES you — what do they find?\n\nThat first impression is everything when you're small.", "type": "myth"},
        ],
    },

    # 2: Friendly & Casual
    2: {
        "story": [
            {"message": "Right, quick story.\n\nWe took on a new client last week. Nice people, been running their business for about 6 years.\n\nThey told us: 'We've got a website but I don't think anyone ever sees it.'\n\nSo we had a look. It was actually alright looking — clean design, nice photos. But it was taking about 9 seconds to load on mobile. And their contact details were buried on a page that Google wasn't even indexing.\n\nWe sorted the hosting, moved their phone number and a contact form right to the front page, and made sure Google could actually find them.\n\nTwo weeks later they'd already had three new enquiries through the website.\n\nSix years in business and their website had never brought them a single customer.\n\nIf you're not sure whether your website's actually working for you, drop us a message. We'll have a proper look and tell you honestly what's going on.", "type": "story"},
            {"message": "Had a really good conversation with a client yesterday.\n\nThey'd been meaning to sort their website out for about two years. Two years of it slowly getting more outdated while they were too busy running the business to think about it.\n\nWe get it. You're focused on doing the work, not on whether your website looks right.\n\nBut here's the thing — your customers aren't as busy as you. They're the ones looking at your website. And if it doesn't look right, they'll go elsewhere.\n\nWe built them a new one in about a week. Nothing fancy, just clean and professional and actually working.\n\nDon't wait two years. If yours needs sorting, just give us a shout.", "type": "story"},
        ],
        "engagement": [
            {"message": "Be honest — when was the last time you actually looked at your own website?\n\nNot 'I think it's fine.' Actually went on it, clicked around, pretended you were a customer.\n\nIf it's been a while, you might be surprised what you find.\n\nWhen did you last check yours?", "type": "engagement"},
            {"message": "Quick one for the business owners here.\n\nWhat's the ONE thing you'd change about your website if you could?\n\nJust one thing. Type it in the comments.\n\nGo on, we're curious.", "type": "engagement"},
        ],
        "tech_tip": [
            {"message": "Right, this one's simple but important.\n\nIf your website doesn't have the little padlock in the browser bar, Chrome is telling every visitor your site is 'Not Secure'.\n\nThat's not a great look for any business.\n\nThe fix is an SSL certificate, and most decent hosting includes it free now. If yours doesn't, that's probably a sign you need better hosting.\n\nDoes your site have the padlock? Check now.", "type": "tech_tip"},
        ],
        "promo": [
            {"message": "Look, we know — getting your website sorted always feels like it's at the bottom of the to-do list.\n\nYou're busy running your business. The website can wait.\n\nBut here's the thing: every day it's not quite right, you're probably losing customers without even knowing it.\n\nWe help local businesses get their websites actually working. No big agency prices, no jargon, no hard sell.\n\nJust drop us a message if you want a chat about what you need.", "type": "promo"},
        ],
        "myth": [
            {"message": "Myth: 'I'll get a website when the business is bigger.'\n\nHere's the thing though — your website is literally what makes your business look bigger.\n\nA one-person operation with a proper website looks more established than a 10-person company with nothing online.\n\nYou don't need to wait. You just need to get started.", "type": "myth"},
        ],
    },

    # 3: Fun & Energetic
    3: {
        "engagement": [
            {"message": "OK let's settle this once and for all.\n\nWhat's the WORST experience you've had with a local business?\n\nWe're talking terrible service, awful communication, the lot.\n\nDrop your stories below 👇\n\n(We promise not to judge... much 😄)", "type": "engagement"},
            {"message": "Quick fire round! 🔥\n\nWhat's the first thing you do when you hear about a new business?\n\nA) Google them\nB) Check their social media\nC) Ask around\nD) Just turn up\n\nDrop your answer 👇", "type": "engagement"},
            {"message": "Who else is having one of THOSE weeks?\n\nYou know the ones. Everything that can go wrong does go wrong.\n\nDrop a 🙋 if this week has been a bit much.\n\n(We've all been there)", "type": "engagement"},
        ],
        "story": [
            {"message": "This right here is why we love what we do.\n\nGot a message from a client last week saying they'd just had their best month ever. And a big part of that was down to finally having their online presence sorted properly.\n\nThere's nothing better than seeing a local business thrive.\n\nIf you're sitting there thinking 'I really should sort my stuff out' — that's your sign. Get in touch and let's make it happen 💪", "type": "story"},
            {"message": "Behind the scenes of a typical day for us:\n\n☕ Coffee\n📞 Chat with a client who's been putting this off for months\n🎉 Get them sorted\n😊 Watch their face when they see the result\n☕ More coffee\n🔁 Repeat\n\nHonestly wouldn't have it any other way.", "type": "story"},
        ],
        "promo": [
            {"message": "Right, we're going to say it.\n\nIf your online presence isn't working for you, it's working against you.\n\nWe help local businesses get properly set up — websites, social media, the lot.\n\nNo big agency nonsense. Just good work at fair prices.\n\nTag a business owner who needs to hear this 👇", "type": "promo"},
        ],
        "tech_tip": [
            {"message": "Hot take: if your website takes more than 3 seconds to load, you've already lost half your visitors.\n\nNot exaggerating. That's what the data says.\n\nThe fix is usually dead simple though. Better hosting, compressed images, clear out the clutter.\n\nWant us to have a look? Drop us a message 👍", "type": "tech_tip"},
        ],
        "myth": [
            {"message": "Myth busted: 'Social media doesn't work for local businesses.'\n\nActually it's the opposite. When someone in your area searches for what you do, your social media often shows up before your website.\n\nIf you're not on there properly, your competitor is taking those customers.\n\nJust saying 😉", "type": "myth"},
        ],
    },

    # 4: Bold & Direct
    4: {
        "myth": [
            {"message": "Let's be honest about something.\n\nMost businesses are wasting money on things that don't work. Ads that don't convert. Websites that don't get visitors. Social media that doesn't reach anyone.\n\nThe problem isn't effort. It's strategy.\n\nIf you're putting in the work and not seeing results, something needs to change.\n\nWe help businesses cut through the noise and actually get results.\n\nDM us if you're ready to stop wasting time.", "type": "myth"},
            {"message": "Stop doing this right now.\n\nIgnoring your online presence and hoping customers will just 'find you'.\n\nThey won't.\n\nYour competitors are out there right now, showing up in search results, posting on social media, running ads.\n\nEvery day you're not visible is a day you're losing business.\n\nThe fix isn't complicated. But it starts with deciding to actually do something about it.", "type": "myth"},
        ],
        "engagement": [
            {"message": "Real talk: what's holding you back from getting your business properly online?\n\nMoney? Time? Don't know where to start?\n\nDrop it in the comments. No judgement.\n\n(And if you want actual solutions, we're here.)", "type": "engagement"},
            {"message": "Quick question.\n\nWhat would an extra 10 customers a month mean for your business?\n\nThink about that for a second.\n\nNow think about what it would take to make that happen.\n\nWe can help with that. Link in comments.", "type": "engagement"},
        ],
        "story": [
            {"message": "We took on a client 3 months ago who was spending £500 a month on ads.\n\nZero results. Not one conversion.\n\nWe rebuilt their landing page, fixed their targeting, and changed their offer.\n\nFirst month after the changes: 22 new customers.\n\nSame budget. Completely different result.\n\nIt's not about spending more. It's about spending smart.", "type": "story"},
        ],
        "promo": [
            {"message": "Here's the truth most agencies won't tell you:\n\nYou don't need to spend thousands to get results.\n\nYou need the right strategy, executed properly.\n\nWe help businesses get more customers without the big agency price tag.\n\nIf you're tired of wasting money on things that don't work, drop us a message.\n\nLet's fix it.", "type": "promo"},
        ],
        "tech_tip": [
            {"message": "Your website is either working for you or against you.\n\nThere's no in between.\n\nIf it's slow, outdated, or hard to find on Google, it's costing you customers every single day.\n\nThe fix is usually faster and cheaper than you think.\n\nDrop us a message and we'll tell you exactly what needs sorting.", "type": "tech_tip"},
        ],
    },

    # 5: Creative & Quirky
    5: {
        "story": [
            {"message": "Been working on something we're proper excited about.\n\nNot going to give too much away yet, but let's just say it's been a labour of love and we can't wait to share it.\n\nWatch this space 👀", "type": "story"},
            {"message": "Behind the scenes of what we've been up to this week.\n\nIt's been one of those weeks where everything just clicks. The kind of work that reminds you why you started doing this in the first place.\n\nCan't share all the details yet, but trust us — it's going to be worth the wait.\n\nWhat have you been working on this week?", "type": "story"},
            {"message": "Not your usual post but felt like sharing.\n\nThere's something special about creating something from nothing. Taking an idea and turning it into something real.\n\nThat's what gets us out of bed in the morning.\n\nWhat's the thing that keeps you going?", "type": "story"},
        ],
        "engagement": [
            {"message": "OK here's a weird one.\n\nIf your business was a song, what would it be?\n\nDrop it in the comments. No wrong answers.\n\n(We'll go first in the replies 👇)", "type": "engagement"},
            {"message": "Quick one for the creative types.\n\nWhat's the best piece of advice you've ever received about your work?\n\nThe kind of thing that actually changed how you do things.\n\nDrop it below 👇", "type": "engagement"},
        ],
        "promo": [
            {"message": "We do things a bit differently.\n\nNo templates. No cookie-cutter approaches. No 'that's how it's always been done.'\n\nJust proper creative work that actually stands out.\n\nIf you're tired of looking like everyone else, drop us a message.\n\nLet's make something proper good.", "type": "promo"},
        ],
        "tech_tip": [
            {"message": "Random thought:\n\nThe best creative work usually comes from the simplest ideas.\n\nNot the most complicated. Not the most expensive. Just the clearest.\n\nSometimes the bravest thing you can do is keep it simple.\n\nWhat do you think?", "type": "tech_tip"},
        ],
        "myth": [
            {"message": "Myth: 'Creative work is just making things look pretty.'\n\nReality: Good creative work solves problems. It communicates. It makes people feel something.\n\nLooking nice is just a side effect.\n\nThe best design you've ever seen probably didn't look 'designed' at all. It just worked.\n\nThat's the goal.", "type": "myth"},
        ],
    },

    # 6: Luxury & Aspirational
    6: {
        "story": [
            {"message": "There's something special about creating an experience rather than just providing a service.\n\nWhen every detail is considered. When the atmosphere is right. When people walk away feeling like they've had something genuinely memorable.\n\nThat's what we strive for.\n\nBecause you deserve more than just 'good enough'.", "type": "story"},
            {"message": "We believe the details make the difference.\n\nIt's not about being the biggest or the flashiest. It's about getting the small things right — the things that most people don't notice but everyone feels.\n\nThat's the standard we hold ourselves to.\n\nWhat's something you've experienced recently that just felt... right?", "type": "story"},
            {"message": "A moment of appreciation.\n\nWe're incredibly fortunate to do what we do. To work with amazing people. To create things that bring genuine joy.\n\nNot taking that for granted.\n\nWhat are you grateful for today?", "type": "story"},
        ],
        "engagement": [
            {"message": "Quick question.\n\nWhat does 'luxury' mean to you?\n\nNot expensive. Not flashy. Just... that feeling of something being genuinely special.\n\nDrop your thoughts below 👇", "type": "engagement"},
            {"message": "We're curious.\n\nWhat's the one thing you treat yourself to that makes the week feel worth it?\n\nCould be big, could be small. Just something that's properly yours.\n\nDrop it in the comments 👇", "type": "engagement"},
        ],
        "promo": [
            {"message": "Some things are worth investing in.\n\nNot because they're expensive. But because the experience, the quality, the feeling — it matters.\n\nWe create experiences that people remember.\n\nIf you're looking for something genuinely special, get in touch.\n\nLimited availability. Always.", "type": "promo"},
            {"message": "For those who appreciate the finer things.\n\nWe don't do ordinary. We don't do rushed. We don't do 'good enough'.\n\nWe do things properly, or we don't do them at all.\n\nIf that sounds like your kind of thing, drop us a message.\n\nWe'd love to chat.", "type": "promo"},
        ],
        "tech_tip": [
            {"message": "Here's something worth knowing:\n\nThe difference between good and great usually comes down to maintenance.\n\nRegular care. Proper servicing. Attention to detail.\n\nIt's not glamorous, but it's what keeps things performing at their best for years.\n\nWhen did you last give yours the attention it deserves?", "type": "tech_tip"},
        ],
        "myth": [
            {"message": "Myth: 'Looking after yourself is selfish.'\n\nReality: You can't pour from an empty cup.\n\nTaking time for yourself — properly, not just scrolling on your phone — isn't indulgent. It's essential.\n\nThe best version of you is a rested version of you.\n\nWhen did you last properly switch off?", "type": "myth"},
        ],
    },
}


def get_content_for_personality(personality_id, content_type=None):
    """Get content pool for a personality. Optionally filter by type."""
    pool = PERSONALITY_CONTENT.get(personality_id, PERSONALITY_CONTENT[2])
    if content_type:
        return pool.get(content_type, [])
    # Return all content flattened
    all_content = []
    for ctype, items in pool.items():
        for item in items:
            item_copy = dict(item)
            item_copy["type"] = ctype
            all_content.append(item_copy)
    return all_content


def pick_content(personality_id, content_type=None, recent_messages=None):
    """Pick content from personality pool, avoiding recent repeats."""
    pool = get_content_for_personality(personality_id, content_type)
    if not pool:
        pool = get_content_for_personality(2)  # fallback to friendly

    if recent_messages:
        available = [p for p in pool if p["message"] not in recent_messages]
        if available:
            pool = available

    return random.choice(pool)


def get_time_slot():
    hour = datetime.now().hour
    if hour < 11:
        return "morning"
    elif hour < 14:
        return "lunch"
    elif hour < 17:
        return "afternoon"
    else:
        return "evening"


def get_content_weights(personality_id, time_slot=None):
    """Get content type weights based on personality and time of day."""
    if time_slot is None:
        time_slot = get_time_slot()

    # Base weights per personality
    base_weights = {
        1: {"tech_tip": 35, "engagement": 25, "story": 20, "promo": 10, "myth": 10},
        2: {"story": 30, "engagement": 30, "tech_tip": 15, "promo": 15, "myth": 10},
        3: {"engagement": 35, "story": 25, "promo": 25, "myth": 5, "tech_tip": 10},
        4: {"myth": 25, "engagement": 25, "promo": 25, "story": 15, "tech_tip": 10},
        5: {"story": 35, "engagement": 25, "promo": 15, "myth": 10, "tech_tip": 15},
        6: {"story": 30, "promo": 30, "engagement": 15, "myth": 10, "tech_tip": 15},
    }

    weights = dict(base_weights.get(personality_id, base_weights[2]))

    # Time of day adjustments
    if time_slot == "morning":
        weights["engagement"] = weights.get("engagement", 20) + 10
        weights["promo"] = max(weights.get("promo", 10) - 5, 5)
    elif time_slot == "lunch":
        weights["engagement"] = weights.get("engagement", 20) + 15
        weights["story"] = weights.get("story", 15) + 5
    elif time_slot == "evening":
        weights["engagement"] = weights.get("engagement", 20) + 10
        weights["promo"] = weights.get("promo", 10) + 10
        weights["myth"] = max(weights.get("myth", 10) - 5, 5)

    return weights


def pick_content_weighted(personality_id, recent_messages=None):
    """Pick content using personality + time-based weights."""
    slot = get_time_slot()
    weights = get_content_weights(personality_id, slot)

    # Build weighted pool
    pool = []
    for ctype, weight in weights.items():
        content = get_content_for_personality(personality_id, ctype)
        for item in content:
            item_copy = dict(item)
            item_copy["type"] = ctype
            pool.extend([item_copy] * weight)

    # Avoid recent repeats
    if recent_messages:
        available = [p for p in pool if p["message"] not in recent_messages]
        if available:
            pool = available

    return random.choice(pool)
