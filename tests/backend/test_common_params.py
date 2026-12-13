from backend.common.params import int_param, page_params


def test_int_param_falls_back_on_missing_or_invalid_values():
    assert int_param("3", 1) == 3
    assert int_param(None, 1) == 1
    assert int_param("", 7) == 7
    assert int_param("abc", 25) == 25


def test_page_params_clamps_page_and_size():
    assert page_params({}, 25, 200) == (1, 25)
    assert page_params({"page": "0", "page_size": "1000"}, 25, 200) == (1, 200)
    assert page_params({"page": "x", "page_size": "-3"}, 50, 200) == (1, 1)
    assert page_params({"page": "4", "page_size": "10"}, 25, 200) == (4, 10)
