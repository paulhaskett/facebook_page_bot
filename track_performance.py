#!/usr/bin/env python3
"""Track Page performance — follower counts and post metrics for all clients.
Called by cron daily. Can also be run manually.

Usage:
    python3 track_performance.py              # Track all active clients
    python3 track_performance.py --followers   # Only follower snapshots
    python3 track_performance.py --posts       # Only post performance checks
    python3 track_performance.py --summary     # Print a summary report
"""

import sys
import os
import json
import requests
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
from database import get_all_clients, record_follower_snapshot, record_post_metrics, get_follower_history

GRAPH_URL = "https://graph.facebook.com/v25.0"


def track_followers():
    """Record follower count for all active clients."""
    clients = get_all_clients()
    results = []
    for c in clients:
        if c["paused"]:
            continue
        try:
            r = requests.get(f"{GRAPH_URL}/{c['page_id']}", params={
                "access_token": c["page_token"],
                "fields": "fan_count,followers_count"
            }, timeout=15)
            data = r.json()
            count = data.get("fan_count") or data.get("followers_count", 0)
            if count and record_follower_snapshot(c["id"], count):
                results.append(f"  ✓ {c['name']}: {count} followers")
            else:
                results.append(f"  ✗ {c['name']}: failed to record")
        except Exception as e:
            results.append(f"  ✗ {c['name']}: {e}")
    return results


def check_recent_post_performance():
    """Check likes/comments/shares for recent posts (last 48h) for all clients."""
    clients = get_all_clients()
    results = []
    for c in clients:
        if c["paused"]:
            continue
        try:
            # Get posts from the last 2 days
            r = requests.get(f"{GRAPH_URL}/{c['page_id']}/posts", params={
                "access_token": c["page_token"],
                "fields": "id,message,created_time,"
                          "likes.limit(0).summary(total_count),"
                          "comments.limit(0).summary(total_count),"
                          "shares",
                "limit": 10
            }, timeout=30)
            data = r.json()
            posts = data.get("data", [])
            if not posts:
                results.append(f"  - {c['name']}: no recent posts")
                continue

            checked = 0
            for post in posts:
                post_id = post["id"]
                likes = post.get("likes", {}).get("summary", {}).get("total_count", 0)
                comments = post.get("comments", {}).get("summary", {}).get("total_count", 0)
                shares = post.get("shares", {}).get("count", 0) if post.get("shares") else 0

                # Try impressions separately (may fail for small pages)
                impressions = 0
                try:
                    ins_r = requests.get(
                        f"{GRAPH_URL}/{post_id}/insights/post_impressions",
                        params={"access_token": c["page_token"]},
                        timeout=10
                    )
                    ins_data = ins_r.json()
                    if "data" in ins_data and ins_data["data"]:
                        vals = ins_data["data"][0].get("values", [])
                        if vals:
                            impressions = vals[-1].get("value", 0)
                except Exception:
                    pass

                reactions = likes
                record_post_metrics(c["id"], post_id, likes, comments, shares, impressions, reactions)
                checked += 1

            results.append(f"  ✓ {c['name']}: checked {checked} post(s)")
        except Exception as e:
            results.append(f"  ✗ {c['name']}: {e}")
    return results


def print_summary():
    """Print a summary report for all clients."""
    clients = get_all_clients()
    for c in clients:
        if c["paused"]:
            continue
        print(f"\n{'='*50}")
        print(f"  {c['name']}")
        print(f"{'='*50}")

        # Follower trend
        history = get_follower_history(c["id"], 30)
        if history:
            history.reverse()  # oldest first
            print(f"\n  📊 Follower Trend (last {len(history)} days):")
            prev = None
            for h in history:
                change = ""
                if prev is not None:
                    diff = h["follower_count"] - prev
                    if diff > 0:
                        change = f" ▲ +{diff}"
                    elif diff < 0:
                        change = f" ▼ {diff}"
                print(f"    {h['snapshot_date']}: {h['follower_count']}{change}")
                prev = h["follower_count"]
        else:
            print("\n  📊 No follower history yet")

        # Recent posts performance
        from database import get_recent_post_metrics
        posts = get_recent_post_metrics(c["id"], 7)
        if posts:
            print(f"\n  📝 Recent Posts (last 7 days):")
            total_likes = sum(p.get("likes", 0) or 0 for p in posts)
            total_comments = sum(p.get("comments_count", 0) or 0 for p in posts)
            total_shares = sum(p.get("shares", 0) or 0 for p in posts)
            print(f"    {len(posts)} post(s) — ❤️{total_likes} 💬{total_comments} 🔄{total_shares}")
            for p in posts[:5]:
                msg = (p.get("message") or "")[:60]
                print(f"    · {msg}...")
                print(f"      ❤️{p.get('likes',0)} 💬{p.get('comments_count',0)} 🔄{p.get('shares',0)}")
        else:
            print("\n  📝 No recent posts")


def main():
    args = sys.argv[1:]

    if "--summary" in args:
        print_summary()
        return

    if not args or "--followers" in args:
        print(f"\n  📊 Tracking followers...")
        for r in track_followers():
            print(r)

    if not args or "--posts" in args:
        print(f"\n  📝 Checking post performance...")
        for r in check_recent_post_performance():
            print(r)

    if not args:
        print(f"\n  ✅ Done at {datetime.now().strftime('%H:%M:%S')}")


if __name__ == "__main__":
    main()
