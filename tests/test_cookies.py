from app.services.cookies import analyze_cookie


def test_valid_pairs_and_cf_clearance():
    info, header = analyze_cookie("cf_clearance=abc; sid=123")
    assert info["valid_pairs"] == 2 and info["has_cf_clearance"] and header == "cf_clearance=abc; sid=123"
    assert "abc" not in str(info["names"])  # só nomes, nunca valores


def test_cookie_attributes_are_dropped():
    info, header = analyze_cookie("cf_clearance=abc; Path=/; Domain=.x.com; Secure; HttpOnly")
    assert header == "cf_clearance=abc"
    assert "Path" in info["attributes_ignored"]


def test_value_without_name_is_malformed():
    info, header = analyze_cookie("justavaluewithoutname")
    assert info["valid_pairs"] == 0 and info["malformed"] == 1 and header == ""


def test_empty_cookie():
    info, header = analyze_cookie("")
    assert not info["provided"] and header == ""
