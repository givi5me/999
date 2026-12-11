import sys, requests

KEYS = {}
for line in open(r"C:\Users\givi5\.zcode\cli\mcp\search-engines\keys.env", encoding="utf-8"):
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        KEYS[k.strip()] = v.strip()
FC = KEYS["FIRECRAWL_API_KEY"]
print("key prefix:", FC[:8])
u = "https://direct.mit.edu/ngtn/article/30/4/455/120716/With-Feeling-How-Emotions-Shape-Negotiation"
r = requests.post("https://api.firecrawl.dev/v1/scrape",
                  json={"url": u, "formats": ["markdown"]},
                  headers={"Authorization": f"Bearer {FC}"}, timeout=90)
print("status:", r.status_code)
print(r.text[:500])
