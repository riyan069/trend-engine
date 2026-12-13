"""Run once to get a Facebook Page token that does not expire.

    python tools/get_facebook_token.py

You need: your Meta app's App ID and App Secret, and a short-lived USER token from the
Graph API Explorer with these permissions: pages_show_list, pages_read_engagement,
pages_manage_posts, publish_video, read_insights.
It prints FB_PAGE_ID and FB_PAGE_TOKEN for each Page you manage.
"""
import json
import urllib.parse
import urllib.request

VER = "v23.0"


def get(url, **params):
    with urllib.request.urlopen(url + "?" + urllib.parse.urlencode(params)) as r:
        return json.load(r)


app_id = input("App ID: ").strip()
secret = input("App Secret: ").strip()
short = input("Short-lived user token from Graph API Explorer: ").strip()

long_user = get(f"https://graph.facebook.com/{VER}/oauth/access_token", grant_type="fb_exchange_token",
                client_id=app_id, client_secret=secret, fb_exchange_token=short)["access_token"]
pages = get(f"https://graph.facebook.com/{VER}/me/accounts", access_token=long_user).get("data", [])
if not pages:
    print("No Pages found. Make sure you picked your Page when granting permissions.")
for p in pages:
    print(f"\nPage: {p['name']}")
    print("FB_PAGE_ID    =", p["id"])
    print("FB_PAGE_TOKEN =", p["access_token"])
print("\nSave the two values for your Page as GitHub secrets.")
