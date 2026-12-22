from dryer.report import metrics_path, write_metrics


def test_the_snapshot_is_replaced_whole_and_leaves_no_temporary(tmp_path):
    first = write_metrics([], tmp_path)
    second = write_metrics([], tmp_path)
    assert first == second == metrics_path(tmp_path)
    assert second.read_text(encoding="utf-8") == "{:candidates []}\n"
    assert [p.name for p in second.parent.iterdir()] == ["dry.edn"]
