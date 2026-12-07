from pyparse.layout.pdf import _fold_nested


def _block(x0: float, top: float, x1: float, bottom: float, line: str) -> dict:
    return {"x0": x0, "top": top, "x1": x1, "bottom": bottom, "lines": [line], "size": 10.0}


def test_block_inside_a_larger_block_is_folded_into_it():
    column = _block(50, 100, 300, 400, "column")
    callout = _block(60, 200, 200, 230, "callout")
    beside = _block(320, 100, 500, 150, "beside")
    blocks = _fold_nested([column, callout, beside])
    assert [block["lines"] for block in blocks] == [["column", "callout"], ["beside"]]
