from app.services.network import JS_RUNTIMES
from app.services.profiles import apply_common_ydl_opts


def test_common_opts_enable_node_and_deno_runtimes():
    opts: dict = {}
    apply_common_ydl_opts(opts, {})
    assert set(opts["js_runtimes"]) == {"deno", "node"}


def test_common_opts_do_not_share_the_runtime_dict_between_calls():
    first: dict = {}
    apply_common_ydl_opts(first, {})
    first["js_runtimes"]["node"]["path"] = "/x"
    assert JS_RUNTIMES["node"] == {}


def test_explicit_js_runtimes_are_kept():
    opts = {"js_runtimes": {"bun": {}}}
    apply_common_ydl_opts(opts, {})
    assert opts["js_runtimes"] == {"bun": {}}
