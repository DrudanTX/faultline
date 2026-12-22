from faultline.benchmark import benchmark


def test_benchmark_uses_the_same_replay_cap_and_observes_each_method():
    report = benchmark(samples=2, paths=30)
    assert report["path_budget"] == 30
    assert set(report["methods"]) == {"predefined", "bfs", "random"}
    for method in report["methods"].values():
        for row in method["samples"]:
            assert row["paths"] == 30
            assert 0 < row["states"] <= row["paths"]
            assert 0 < row["first_failure_path"] <= row["paths"]
            assert 0 < row["failing_paths"] <= row["paths"]
            assert all(before >= after for before, after in row["length_changes"])
