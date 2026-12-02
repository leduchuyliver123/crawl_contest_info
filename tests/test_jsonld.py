from core.schemas import Format
from crawler.jsonld import attendance_format, extract_jsonld, extract_og, find_event, first_image, parse_location

PAGE = """
<head>
<meta property="og:title" content="Hack &amp; Learn · Luma" data-next-head=""/>
<meta name="image" property="og:image" content="https://img/x.png" />
<script type="application/ld+json">{"@context":"https://schema.org","@type":"Organization","name":"Org"}</script>
<script type="application/ld+json">[{"@type":"BreadcrumbList"},{"@type":"Event","name":"Hack & Learn"}]</script>
<script type="application/ld+json">{"@graph":[{"@type":"EducationEvent","name":"Workshop"}]}</script>
<script type="application/ld+json">{ không phải JSON }</script>
</head>
"""


def test_extract_jsonld_flattens_lists_and_graph():
    objects = extract_jsonld(PAGE)
    assert [o.get("@type") for o in objects] == ["Organization", "BreadcrumbList", "Event", None, "EducationEvent"]
    assert find_event(objects)["name"] == "Hack & Learn"
    assert find_event([{"@type": ["Thing", "EducationEvent"], "name": "W"}])["name"] == "W"
    assert find_event([{"@type": "Organization"}]) is None


def test_extract_og():
    og = extract_og(PAGE)
    assert og["title"] == "Hack & Learn · Luma"
    assert og["image"] == "https://img/x.png"


def test_attendance_and_image():
    assert attendance_format("https://schema.org/MixedEventAttendanceMode") == Format.HYBRID
    assert attendance_format("OnlineEventAttendanceMode") == Format.ONLINE
    assert attendance_format(None) is None
    assert first_image(["https://a.png", "https://b.png"]) == "https://a.png"
    assert first_image({"url": "https://c.png"}) == "https://c.png"
    assert first_image([]) is None


def test_parse_location():
    luma = {"@type": "Place", "name": "Đại Mỗ, Vietnam",
            "address": {"@type": "PostalAddress", "addressLocality": "Đại Mỗ", "addressRegion": "Hà Nội", "addressCountry": "VN"}}
    assert parse_location(luma) == ("Đại Mỗ, Vietnam", "Đại Mỗ, Vietnam, Đại Mỗ, Hà Nội", False)
    assert parse_location({"@type": "VirtualLocation", "url": "https://x"}) == (None, None, True)
    assert parse_location("Hanoi, Vietnam") == (None, "Hanoi, Vietnam", False)
    assert parse_location(None) == (None, None, False)
