from app import books


def test_parse_toc_lines():
    text = """目 录
第一单元 小数乘法 …………… 1
第二单元 位置 ……………… 12
第三单元 小数除法 ······ 24
"""
    entries = books._parse_toc_lines(text)
    titles = [e["title"] for e in entries]
    assert "第一单元 小数乘法" in titles
    assert entries[1]["printed"] == 12


def test_parse_toc_block_handles_multiline_entries():
    text = """目 录
一 小手艺展示
—— 分数乘法………………2
二 摸球游戏
—— 可 能 性……………19
“黄金比”之美…………53
回顾整理
—— 总 复 习…………103"""
    entries = books._parse_toc_block(text)
    assert [e["title"] for e in entries] == [
        "一 小手艺展示——分数乘法", "二 摸球游戏——可能性", "“黄金比”之美", "回顾整理——总复习"]
    assert [e["printed"] for e in entries] == [2, 19, 53, 103]


def test_find_toc_combines_consecutive_pages():
    pages = [
        {"n": 1, "text": "封面"},
        {"n": 6, "text": "目录\n一 小数乘法…………1"},
        {"n": 7, "text": "二 位置…………12\n三 小数除法…………24"},
        {"n": 8, "text": "正文"},
    ]
    assert len(books._find_toc(pages)) == 3


def test_calibrate_skips_toc_pages_and_finds_offset():
    pages = [
        {"n": 1, "text": "封面"},
        {"n": 6, "text": "目录 第一单元 小数乘法………………1 第二单元 位置…………12"},
        {"n": 7, "text": "第一单元 小数乘法 例题"},
        {"n": 18, "text": "第二单元 位置 例题"},
    ]
    entries = [{"title": "第一单元 小数乘法", "printed": 1},
               {"title": "第二单元 位置", "printed": 12}]
    assert books._calibrate(pages, entries) == 6


def test_headings_fallback_needs_two_markers():
    pages = [{"n": 3, "text": "第一单元 小数乘法"}, {"n": 15, "text": "第二单元 位置"}]
    found = books._chapters_from_headings(pages)
    assert [f["n"] for f in found] == [3, 15]


def test_norm_text_collapses_spaces():
    assert books._norm_text("  第一行 \n\n\n\n第二行  ") == "第一行\n\n第二行"
