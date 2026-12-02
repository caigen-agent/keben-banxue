from app import catalog


def test_catalog_has_books_and_stats():
    data = catalog.load()
    assert len(data["books"]) > 2000
    assert data["stats"]["size_gb"] > 0


def test_meta_orders_stages_and_counts():
    meta = catalog.meta()
    names = [s["name"] for s in meta["stages"]]
    assert names[0] == "小学"
    assert "初中" in names and "高中" in names
    primary = next(s for s in meta["stages"] if s["name"] == "小学")
    math = next(s for s in primary["subjects"] if s["name"] == "数学")
    assert math["count"] > 0
    assert math["publishers"]


def test_search_filters_by_stage_subject_publisher():
    items = catalog.search("小学", "数学", "人教版", "", "textbook", 50)
    assert items
    assert all(b["stage"] == "小学" and b["subject"] == "数学" and b["publisher"] == "人教版" for b in items)


def test_search_orders_by_grade_then_volume():
    items = catalog.search("小学", "数学", "青岛版", "", "textbook", 50)
    grades = [b["grade"] for b in items]
    assert grades == sorted(grades, key=lambda g: catalog.GRADE_ORDER.get(g, 99))
    first_grade = [b for b in items if b["grade"] == "一年级"]
    assert [b["volume"] for b in first_grade] == ["上册", "下册"]


def test_split_books_have_ordered_parts():
    split = [b for b in catalog.load()["books"] if b.get("split")]
    assert split
    for book in split[:5]:
        assert len(book["part_paths"]) >= 2
        assert len(book["part_urls"]) == len(book["part_paths"])


def test_exam_groups_include_papers():
    groups = catalog.exam_groups()
    assert groups
    assert any(b["type"] == "exam" for g in groups for b in g["books"])
