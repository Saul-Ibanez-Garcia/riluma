from timeline_history import TimelineHistory


def test_history_supports_undo_redo_and_snapshot_copy():
    history = TimelineHistory()
    assert history.push({"clips": [1]}) is True
    assert history.push({"clips": [2]}) is True
    assert history.can_undo is True
    assert history.undo_index == 0
    assert history.move_to(0) is True
    assert history.can_redo is True
    assert history.redo_index == 1
    snapshot = history.snapshot_at(1)
    snapshot["clips"].append(3)
    assert history.snapshot_at(1) == {"clips": [2]}
    assert history.move_to(1) is True


def test_history_ignores_duplicates_and_discards_redo_branch():
    history = TimelineHistory()
    assert history.push({"value": 1}) is True
    assert history.push({"value": 1}) is False
    history.push({"value": 2})
    history.move_to(0)
    history.push({"value": 3})
    assert history.can_redo is False
    assert history.snapshot_at(1) == {"value": 3}


def test_history_limit_force_and_clear():
    history = TimelineHistory(limit=2)
    history.push({"v": 1})
    history.push({"v": 1}, force=True)
    history.push({"v": 2})
    assert history.snapshot_at(0) == {"v": 1}
    assert history.snapshot_at(2) is None
    history.clear()
    assert history.index == -1
    assert history.snapshot_at(0) is None
    assert history.can_undo is False
    assert history.can_redo is False
