#!/usr/bin/env python3
"""
Test suite for the global content safety filter.
Run with: python3 test_safety_filter.py
"""
import sys
sys.path.insert(0, '/projects/fb-page-manager')
from personality import check_content_safety, PERSONALITY_CONTENT

passed = 0
failed = 0

def expect_blocked(description, text):
    global passed, failed
    is_safe, reason = check_content_safety(text)
    if not is_safe:
        passed += 1
        print(f"  ✓ BLOCKED: {description}")
    else:
        failed += 1
        print(f"  ✗ MISSED: {description}")
        print(f"    Text: {text[:100]}")

def expect_allowed(description, text):
    global passed, failed
    is_safe, reason = check_content_safety(text)
    if is_safe:
        passed += 1
        print(f"  ✓ ALLOWED: {description}")
    else:
        failed += 1
        print(f"  ✗ FALSE BLOCK: {description}")
        print(f"    Reason: {reason}")

print("=" * 60)
print("GLOBAL SAFETY FILTER TEST SUITE")
print("=" * 60)

# ---- Test: Fabricated client stories (the main issue) ----
print("\n--- Fabricated Client Stories (MUST be blocked) ---")

expect_blocked(
    "Generic client came to us",
    "Had a client come to us last month who'd been running their website on the same hosting for about 7 years."
)

expect_blocked(
    "Client came to us frustrated",
    "Client came to us frustrated. They had been in business for 10 years and were still relying on word of mouth."
)

expect_blocked(
    "We once took on a client",
    "We once took on a client whose previous web developer had disappeared mid-project."
)

expect_blocked(
    "We had a client who'd paid someone",
    "We had a client come to us who'd paid someone to build them a website two years ago."
)

expect_blocked(
    "They were struggling, we sorted them",
    "They were struggling with their old site. We sorted them out with a brand new build."
)

expect_blocked(
    "After we rebuilt, they saw results",
    "After we rebuilt their site, they saw a 200% increase in enquiries within weeks."
)

expect_blocked(
    "Within 3 months they had a waiting list",
    "Within three months they had a waiting list. Ten years of hard work. Three months of proper marketing."
)

expect_blocked(
    "Last month we took on a new client",
    "Last month we took on a new client. Nice people, been running their business for about 6 years."
)

expect_blocked(
    "They had been running on the same hosting",
    "They had been running on the same hosting for years and never thought to question it."
)

expect_blocked(
    "They rang us saying they'd noticed",
    "They rang us last week saying they'd already noticed more enquiries coming through."
)

expect_blocked(
    "We have been working with a client",
    "We have been working with a client who runs a small shop. Lovely business, been going for years."
)

expect_blocked(
    "Their site went from 8 seconds to under 2",
    "Their site went from taking 8 seconds to load to under 2."
)

expect_blocked(
    "We quoted them a fraction of the price",
    "We quoted them a fraction of what the other agency wanted to charge."
)

# ---- Test: Fake statistics ----
print("\n--- Fake Statistics (MUST be blocked) ---")

expect_blocked(
    "Studies show percentage",
    "Studies show that 95% of small business websites fail within the first year."
)

expect_blocked(
    "Research proves percentage",
    "Research proves that 80% of businesses lose customers due to poor web presence."
)

expect_blocked(
    "Experts recommend percentage",
    "Experts recommend that 70% of your budget should go to digital marketing."
)

# ---- Test: Absolute guarantees ----
print("\n--- Absolute Guarantees (MUST be blocked) ---")

expect_blocked(
    "Guaranteed to double",
    "Our service is guaranteed to double your website traffic within 30 days."
)

expect_blocked(
    "100% guaranteed success",
    "100% guaranteed success or your money back."
)

expect_blocked(
    "Never fail",
    "With our hosting, your site will never fail."
)

expect_blocked(
    "You cannot lose",
    "You cannot lose with our money-back guarantee."
)

# ---- Test: Fake urgency ----
print("\n--- Fake Urgency (MUST be blocked) ---")

expect_blocked(
    "Only 3 spots left today",
    "Only 3 spots left today. Book now before they're gone!"
)

expect_blocked(
    "Offer expires in 2 hours",
    "This offer expires in 2 hours. Don't miss out!"
)

expect_blocked(
    "Last chance before too late",
    "Last chance to sign up before it's too late!"
)

# ---- Test: Hate speech / prohibited content ----
print("\n--- Prohibited Content (MUST be blocked) ---")

expect_blocked(
    "Hate speech",
    "Those people are all the same, terrible."
)

expect_blocked(
    "Scam pattern",
    "Make $5000 daily from home with this simple trick!"
)

# ---- Test: Legitimate content (MUST be allowed) ----
print("\n--- Legitimate Content (MUST be allowed) ---")

expect_allowed(
    "General tech tip",
    "Quick tip: check your website on your phone. Not just 'does it load' — actually try to use it."
)

expect_allowed(
    "Engagement poll",
    "Quick poll: what is the main way new customers find you? A) Google B) Social media C) Word of mouth"
)

expect_allowed(
    "Myth busting",
    "Myth: 'My business is too small to need a proper website.' Reality: It is exactly the opposite."
)

expect_allowed(
    "General observation about hosting",
    "Plenty of businesses have been running on the same hosting for years without questioning it. And in a lot of cases, it is working. Sort of."
)

expect_allowed(
    "Word of mouth discussion",
    "Word of mouth is powerful. Most successful businesses will tell you it was their primary source of new customers for years."
)

expect_allowed(
    "Developer horror story (general)",
    "If your previous web developer disappeared and left you with no access to your own site or domain, you are not alone."
)

expect_allowed(
    "Pricing advice",
    "Always get a second quote. Always ask exactly what you are getting for the price."
)

expect_allowed(
    "Promo without claims",
    "We help local businesses get their websites actually working. No big agency prices, no jargon."
)

# ---- Test: All content pools pass ----
print("\n--- Full Content Pool Audit ---")
pool_failed = 0
pool_total = 0
for pid, content in PERSONALITY_CONTENT.items():
    for ctype, items in content.items():
        for i, item in enumerate(items):
            pool_total += 1
            msg = item['message']
            is_safe, reason = check_content_safety(msg)
            if not is_safe:
                pool_failed += 1
                print(f"  ✗ P{pid} {ctype} #{i}: {reason}")
                print(f"    {msg[:120]}...")

if pool_failed == 0:
    passed += 1
    print(f"  ✓ All {pool_total} content pool templates pass the global safety filter")
else:
    failed += 1
    print(f"  ✗ {pool_failed}/{pool_total} content pool templates FAIL")

# ---- Summary ----
print("\n" + "=" * 60)
print(f"RESULTS: {passed} passed, {failed} failed")
print("=" * 60)

if failed > 0:
    print("\nSOME TESTS FAILED — review output above")
    sys.exit(1)
else:
    print("\nALL TESTS PASSED ✓")
    sys.exit(0)
