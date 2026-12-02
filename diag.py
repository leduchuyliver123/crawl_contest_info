"""Chẩn đoán tạm: đọc robots.txt và cấu trúc HTML thật của GDG/Luma. Sẽ xoá sau khi xem log."""
import re, time, urllib.error, urllib.request, urllib.robotparser

UA = "crawl-contest-info/0.1 (+https://github.com/leduchuyliver123/crawl_contest_info)"

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""

robots = {}
for host in ["https://gdg.community.dev", "https://luma.com"]:
    status, text = get(host + "/robots.txt")
    print(f"===== ROBOTS {host} ({status}) =====")
    print(text[:4000])
    rp = urllib.robotparser.RobotFileParser(); rp.parse(text.splitlines()); robots[host] = rp
    time.sleep(1)

pages = [
    "https://gdg.community.dev/gdg-ha-noi/",
    "https://gdg.community.dev/gdg-on-campus-hanoi-university-of-science-technology-hanoi-vietnam/",
    "https://gdg.community.dev/events/details/google-gdg-on-campus-hanoi-university-of-science-technology-hanoi-vietnam-presents-google-developer-groups-on-campus-hackathon-vietnam-2025/",
    "https://luma.com/hanoi",
    "https://luma.com/gsaish26-hanoi",
]
for url in pages:
    host = re.match(r"https://[^/]+", url).group(0)
    allowed = robots[host].can_fetch(UA, url)
    print(f"\n===== PAGE {url} | robots allow={allowed} =====")
    if not allowed:
        continue
    status, html = get(url)
    print("status", status, "len", len(html))
    links = sorted(set(re.findall(r'href="((?:https://gdg\.community\.dev)?/events/details/[^"#?]+)', html)))
    print("event links:", len(links)); [print("  ", l) for l in links[:15]]
    for m in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S)[:3]:
        print("LD+JSON:", m.strip()[:1500])
    print("og:", re.findall(r'<meta[^>]+property="og:[a-z]+"[^>]*>', html)[:6])
    print("__NEXT_DATA__:", "__NEXT_DATA__" in html, "| upcoming idx:", html.lower().find("upcoming"))
    i = html.lower().find("upcoming")
    if i > 0:
        print("SNIPPET:", re.sub(r"\s+", " ", html[i:i+1200]))
    for pat in [r'datetime="[^"]+"', r'"start_date"\s*:\s*"[^"]+"', r'class="[^"]*date[^"]*"[^>]*>[^<]{0,80}']:
        print(pat, re.findall(pat, html)[:5])
    time.sleep(1.5)
