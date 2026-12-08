"""Hàng đợi dòng lịch sử chờ gửi (outbox): gửi theo thứ tự, giữ lại khi lỗi tạm thời, lưu được xuống đĩa."""
from outbox import DROP, OK, RETRY, Outbox


def rows(*names):
    return [{"kind": "borrow", "tag": n} for n in names]


class FakeServer:
    def __init__(self, answers=None):
        self.answers = dict(answers or {})   # tag -> OK / RETRY / DROP (mặc định OK)
        self.received = []

    def __call__(self, row):
        self.received.append(row["tag"])
        return self.answers.get(row["tag"], OK)


def test_rows_are_sent_in_order_and_removed():
    saved = []
    box = Outbox(save=saved.append)
    box.add(rows("A", "B"))
    server = FakeServer()

    result = box.flush(server)

    assert server.received == ["A", "B"]
    assert result.sent == 2 and result.dropped == []
    assert box.entries == []
    assert saved[-1] == []


def test_temporary_failure_keeps_that_row_and_everything_after_it():
    box = Outbox()
    box.add(rows("A", "B", "C"))
    server = FakeServer({"B": RETRY})

    result = box.flush(server)

    assert server.received == ["A", "B"]          # không gửi C trước B: giữ đúng thứ tự
    assert result.sent == 1 and result.kept == 2
    assert [r["tag"] for r in box.entries] == ["B", "C"]

    server.answers.clear()
    box.flush(server)
    assert box.entries == []


def test_rejected_row_is_dropped_and_reported_so_the_queue_does_not_jam():
    box = Outbox()
    box.add(rows("A", "B"))

    result = box.flush(FakeServer({"A": DROP}))

    assert [r["tag"] for r in result.dropped] == ["A"]
    assert box.entries == []


def test_queue_is_saved_on_every_change_and_restored_from_saved_entries():
    saved = []
    box = Outbox(save=saved.append)
    box.add(rows("A"))
    box.add(rows("B"))
    assert [r["tag"] for r in saved[-1]] == ["A", "B"]

    restored = Outbox(entries=saved[-1])
    server = FakeServer()
    restored.flush(server)
    assert server.received == ["A", "B"]


def test_rows_added_while_flushing_are_kept():
    box = Outbox()
    box.add(rows("A"))

    def send(row):
        if row["tag"] == "A":
            box.add(rows("B"))
        return OK

    box.flush(send)
    assert box.entries == []                       # B được gửi trong cùng lượt


def test_second_flush_while_one_is_running_does_nothing():
    box = Outbox()
    box.add(rows("A"))
    inner = []

    def send(row):
        inner.append(box.flush(lambda r: OK))
        return OK

    box.flush(send)
    assert inner == [None]
