"""Entity association: a hypothesis built from evidence, never forced."""

from aeris.models.common import ObjectType as OT
from aeris.reasoning import AssociationOutcome as AO
from aeris.reasoning.association import associate
from tests.unit.ingestion_builders import config
from tests.unit.reasoning_builders import det, empty

CFG = config()


def go(*obs):
    r = associate(list(obs), CFG)
    return (
        r,
        {d.observation_id: d for d in r.decisions},
        {o.observation_id: o for o in r.observations},
    )


def test_supported_match_same_type_and_color_across_zones():
    r, d, o = go(
        det("a", 0, "main_gate", OT.SUV, color="blue"),
        det("b", 50, "parking_lot", OT.SUV, color="blue"),
    )
    assert len(r.entities) == 1 and o["a"].entity_id == o["b"].entity_id == "ENT-001"
    assert d["a"].outcome is AO.NEW_ENTITY and d["b"].outcome is AO.ATTRIBUTE_MATCH
    assert d["b"].supporting_observation_ids == ["a"]  # traceable to the earlier sighting
    assert o["b"].association_confidence == 0.8 and o["a"].association_confidence is None
    assert (
        r.entities[0].observation_ids == ["a", "b"]
        and r.entities[0].last_zone.value == "parking_lot"
    )


def test_similar_but_distinct_vehicles_conflicting_color_never_merge():
    r, d, o = go(det("a", 0, otype=OT.SUV, color="blue"), det("b", 30, otype=OT.SUV, color="red"))
    assert o["a"].entity_id != o["b"].entity_id and len(r.entities) == 2
    assert "conflicting color" in d["b"].rejected[0].reason


def test_conflicting_make_or_plate_also_blocks():
    r, d, o = go(
        det("a", 0, otype=OT.CAR, color="blue", make="Ford"),
        det("b", 30, otype=OT.CAR, color="blue", make="Honda"),
    )
    assert len(r.entities) == 2 and "conflicting make" in d["b"].rejected[0].reason


def test_different_object_types_never_merge_even_with_equal_color():
    r, d, _ = go(
        det("a", 0, otype=OT.SUV, color="blue"), det("b", 30, otype=OT.TRUCK, color="blue")
    )
    assert len(r.entities) == 2 and "object type differs" in d["b"].rejected[0].reason


def test_generic_vehicle_does_not_merge_with_a_specific_type():
    r, _, _ = go(det("a", 0, otype=OT.TRUCK, color="blue"), det("b", 30, otype=OT.VEHICLE))
    assert len(r.entities) == 2


def test_missing_attributes_need_same_zone_continuity():
    same, d, _ = go(det("a", 0, otype=OT.SUV), det("b", 60, otype=OT.SUV))
    assert len(same.entities) == 1 and d["b"].outcome is AO.CONTINUITY_MATCH
    assert same.observations[1].association_confidence == 0.5
    other, d, _ = go(det("a", 0, "main_gate", OT.SUV), det("b", 60, "garage", OT.SUV))
    assert len(other.entities) == 2 and "different zone" in d["b"].rejected[0].reason
    far, d, _ = go(det("a", 0, otype=OT.SUV), det("b", 181, otype=OT.SUV))
    assert len(far.entities) == 2 and "exceeds the 180s limit" in d["b"].rejected[0].reason


def test_continuity_boundary_is_inclusive():
    r, _, _ = go(det("a", 0), det("b", 180))
    assert len(r.entities) == 1


def test_one_known_attribute_is_not_a_conflict_with_an_unknown_one():
    r, d, _ = go(det("a", 0, otype=OT.SUV, color="blue"), det("b", 60, otype=OT.SUV))
    assert len(r.entities) == 1 and d["b"].outcome is AO.CONTINUITY_MATCH
    assert r.entities[0].attributes.color == "blue"  # known value kept


def test_entity_attributes_merge_without_overwriting():
    r, _, _ = go(
        det("a", 0, otype=OT.CAR, color="red"),
        det("b", 30, otype=OT.CAR, color="red", make="Honda"),
    )
    a = r.entities[0].attributes
    assert (a.color, a.make, a.model) == ("red", "Honda", None)


def test_ambiguous_candidates_leave_entity_unset():
    # two blue SUVs are known; a third blue SUV could be either
    r, d, o = go(
        det("a", 0, "main_gate", OT.SUV, color="blue", frame_id="F1"),
        det("b", 0, "garage", OT.SUV, color="blue", frame_id="F2"),
        det("c", 60, "parking_lot", OT.SUV, color="blue"),
    )
    assert len(r.entities) == 2 and o["c"].entity_id is None
    assert d["c"].outcome is AO.AMBIGUOUS and d["c"].compatible_entity_ids == ["ENT-001", "ENT-002"]
    assert d["c"].entity_id is None and o["c"].association_confidence is None


def test_two_objects_in_one_frame_are_never_merged():
    r, d, o = go(
        det("a", 0, otype=OT.SUV, color="blue", frame_id="F1"),
        det("b", 0, otype=OT.SUV, color="blue", frame_id="F1"),
    )
    assert o["a"].entity_id != o["b"].entity_id and len(r.entities) == 2
    assert d["a"].outcome is d["b"].outcome is AO.NEW_ENTITY


def test_two_observations_of_one_frame_competing_for_one_candidate_are_ambiguous():
    r, d, o = go(
        det("a", 0, otype=OT.SUV, color="blue", frame_id="F1"),
        det("b", 60, otype=OT.SUV, color="blue", frame_id="F2"),
        det("c", 60, "garage", OT.SUV, color="blue", frame_id="F2"),
    )
    assert o["b"].entity_id is None and o["c"].entity_id is None
    assert d["b"].outcome is d["c"].outcome is AO.AMBIGUOUS
    assert len(r.entities) == 1  # nothing was forced or invented


def test_long_gap_breaks_association_inclusive_at_the_limit():
    ok, _, _ = go(
        det("a", 0, otype=OT.SUV, color="blue"), det("b", 1800, otype=OT.SUV, color="blue")
    )
    assert len(ok.entities) == 1
    far, d, _ = go(
        det("a", 0, otype=OT.SUV, color="blue"), det("b", 1801, otype=OT.SUV, color="blue")
    )
    assert len(far.entities) == 2 and "exceeds the 1800s" in d["b"].rejected[0].reason


def test_empty_frame_means_the_person_had_gone_so_no_continuity():
    r, d, _ = go(det("a", 0), empty("e", 60), det("b", 100))
    assert len(r.entities) == 2 and "observed empty" in d["b"].rejected[0].reason


def test_empty_frame_does_not_block_a_vehicle_with_matching_attributes():
    r, _, _ = go(
        det("a", 0, otype=OT.SUV, color="blue"),
        empty("e", 60),
        det("b", 100, otype=OT.SUV, color="blue"),
    )
    assert len(r.entities) == 1


def test_empty_observations_never_create_entities():
    r, d, o = go(empty("e1", 0), empty("e2", 10))
    assert r.entities == [] and d == {} and all(x.entity_id is None for x in o.values())


def test_uncertain_and_unknown_observations_are_never_associated():
    r, d, o = go(
        det("a", 0, conf=0.3),
        det("b", 10, otype=OT.UNKNOWN),
        det("c", 20),
        det("d", 30, conf=0.6),
    )
    assert d["a"].outcome is d["b"].outcome is AO.NOT_ASSOCIABLE
    assert o["a"].entity_id is None and o["b"].entity_id is None
    assert o["c"].entity_id == "ENT-001" and o["d"].entity_id == "ENT-001"  # 0.6 is not below 0.6
    assert r.entities[0].observation_ids == ["c", "d"]


def test_inputs_are_not_mutated_and_result_is_deterministic():
    obs = [det("a", 0), det("b", 60)]
    r1 = associate(obs, CFG)
    assert all(o.entity_id is None for o in obs)
    assert associate(obs, CFG) == r1
