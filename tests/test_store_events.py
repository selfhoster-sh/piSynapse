"""Live store fan-out (2026-12-20): per-user SSE registry + dirty flags."""
import asyncio

import store_events as se


def test_publish_fans_out_per_user():
    q1 = se.subscribe("alice")
    q2 = se.subscribe("bob")
    try:
        assert se.publish("alice", ("notes",)) == 1
        assert q1.get_nowait() == {"kinds": ["notes"]}
        assert q2.empty()
        assert se.publish("nobody") == 0
        assert se.subscriber_count("alice") == 1
    finally:
        se.unsubscribe("alice", q1)
        se.unsubscribe("bob", q2)
    assert se.subscriber_count() == 0


def test_dirty_flags_are_one_shot():
    se.mark_dirty("u1")
    assert se.take_dirty("u1") is True
    assert se.take_dirty("u1") is False


def test_queue_is_bounded():
    q = se.subscribe("carol")
    try:
        for _ in range(100):
            se.publish("carol")
        assert q.qsize() <= 64
    finally:
        se.unsubscribe("carol", q)
