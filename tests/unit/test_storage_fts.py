"""Phase 8: FTS5 availability, indexing, synchronisation and safe handling of user input."""

import pytest

from aeris.storage import AerisDatabase, Fts5UnavailableError, fts5_available, open_database
from aeris.storage import connection as connection_module
from aeris.storage.codec import fts_match_expression
from tests.unit.storage_builders import (
    BLUE,
    EMPTY,
    MAYBE,
    WALK,
    ambiguous_frames,
    entry_frames,
    f,
    saved,
)


def test_fts5_is_detected_not_assumed(monkeypatch):
    conn = open_database()
    assert fts5_available(conn) is True
    monkeypatch.setattr(connection_module, "fts5_available", lambda _c: False)
    with pytest.raises(Fts5UnavailableError, match="FTS5"):
        open_database()


def test_index_tables_exist_and_start_in_sync():
    db, q, _ = saved(ambiguous_frames())
    tables = {r[0] for r in db.conn.execute("SELECT name FROM sqlite_master")}
    assert {"fts_frames", "fts_observations", "fts_events", "fts_alerts"} <= tables
    q.verify_text_index()


def test_search_frame_descriptions():
    _, q, _ = saved([f("G1", 0, "garage", BLUE), f("W1", 10, "warehouse", WALK)])
    assert [x.item.frame.frame_id for x in q.search_frames("blue suv")] == ["G1"]
    assert [x.item.frame.frame_id for x in q.search_frames("walking")] == ["W1"]
    assert q.search_frames("helicopter") == []
    assert [x.item.frame.frame_id for x in q.search_frames("blue", zone=None)] == ["G1"]
    assert (
        q.search_frames("blue", zone=__import__("aeris.models.common").models.common.Zone.WAREHOUSE)
        == []
    )


def test_search_observation_text_uses_attributes_type_action_and_zone():
    _, q, _ = saved([f("G1", 0, "garage", BLUE), f("E1", 10, "warehouse", EMPTY)])
    assert [x.item.observation_id for x in q.search_observations("blue suv garage")] == [
        "OBS-G1-01"
    ]
    assert [x.item.observation_id for x in q.search_observations("empty warehouse")] == [
        "OBS-E1-01"
    ]


def test_search_events_candidates_and_alerts():
    _, q, p = saved(entry_frames())
    assert p.alerts.alerts
    assert {h.kind for h in q.search_text("restricted")} == {"alert"}
    assert q.get_alerts(text="entered")[0].item.alert.rule_id == "restricted_zone_entry"
    assert q.get_alerts(text="zebra") == []
    summary_word = p.reasoning.events[0].summary.split()[0]
    assert q.get_events(text=summary_word)
    _, q2, p2 = saved([f("E0", 0, "warehouse", EMPTY), f("U1", 60, "warehouse", MAYBE)])
    word = p2.reasoning.candidate_events[0].summary.split()[0]
    assert q2.get_candidate_events(text=word)
    assert q2.search_text(word, kinds=("candidate_event",))[0].kind == "candidate_event"
    assert not q2.get_events(text="possible")  # candidate text never matches confirmed events


def test_index_stays_in_sync_after_update_and_delete():
    db, q, _ = saved([f("G1", 0, "garage", BLUE)])
    assert q.search_frames("blue")
    db.conn.execute("UPDATE frames SET description = 'A red truck is parked.' WHERE frame_id='G1'")
    assert q.search_frames("blue") == [] and len(q.search_frames("truck")) == 1
    q.verify_text_index()
    db.conn.execute("PRAGMA foreign_keys = OFF")  # raw delete of a leaf row for the trigger test
    db.conn.execute("DELETE FROM observations")
    db.conn.execute("DELETE FROM frames")
    db.conn.execute("PRAGMA foreign_keys = ON")
    assert q.search_frames("truck") == [] and q.search_observations("suv") == []
    q.verify_text_index()


def test_alert_text_updates_keep_the_index_in_sync():
    db, q, _ = saved(entry_frames())
    db.conn.execute("UPDATE alerts SET message = 'Perimeter breach near shelving', reason = 'x'")
    assert q.get_alerts(text="shelving") and q.get_alerts(text="entered") == []
    q.verify_text_index()


@pytest.mark.parametrize(
    "bad",
    [
        "", "   ", '"', '"unterminated', "AND", "OR NOT", "NEAR(", "*", "a*", "col:blue", "(", "))",
        "-", "blue -suv", "^blue", "'", "blue'; DROP TABLE frames; --", "\x00", "💥", "a" * 5000,
    ],
)  # fmt: skip
def test_malformed_or_hostile_search_text_never_raises_or_harms(bad):
    db, q, _ = saved([f("G1", 0, "garage", BLUE)])
    q.search_frames(bad)
    q.search_observations(bad)
    q.search_text(bad)
    q.get_alerts(text=bad)
    assert db.conn.execute("SELECT COUNT(*) FROM frames").fetchone()[0] == 1


def test_unsearchable_text_returns_nothing_instead_of_everything():
    _, q, _ = saved([f("G1", 0, "garage", BLUE)])
    assert q.search_frames("") == [] and q.search_frames("***") == [] and q.search_text(" ") == []
    assert len(q.search_frames(None)) == 1  # no text filter at all: everything


def test_operators_are_matched_as_words_not_interpreted():
    assert fts_match_expression('blue OR "suv') == '"blue" "OR" "suv"'
    assert fts_match_expression("***") is None
    _, q, _ = saved([f("G1", 0, "garage", BLUE), f("W1", 5, "warehouse", WALK)])
    assert q.search_frames("blue OR walking") == []  # all words must occur (and OR is a word)


def test_text_hits_carry_ids_zone_time_and_snippet_in_stable_order():
    _, q, _ = saved([f("G1", 0, "garage", BLUE), f("G2", 60, "garage", BLUE)])
    hits = q.search_text("blue suv", kinds=("frame",))
    assert [h.record_id for h in hits] == ["G1", "G2"] and hits[0].run_id == "r1"
    assert hits[0].zone.value == "garage" and "[" in hits[0].snippet
    assert hits == q.search_text("blue suv", kinds=("frame",))
    assert len(q.search_text("blue", limit=1)) == 1


def test_two_databases_do_not_share_an_index():
    a, qa, _ = saved([f("G1", 0, "garage", BLUE)], run_id="a")
    b = AerisDatabase()
    assert (
        qa.search_frames("blue")
        and b.conn.execute("SELECT COUNT(*) FROM frames").fetchone()[0] == 0
    )
