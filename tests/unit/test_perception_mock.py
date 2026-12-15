"""Mock perceiver behaviour on synthetic descriptions (independent of the scenario files)."""

import pytest

from aeris.models.common import ObjectAction, ObjectType, Visibility, Zone
from aeris.models.frame import Frame
from aeris.models.observation import ObservationKind
from aeris.perception import MockPerceiver, PerceptionStatus, WarningCode
from tests.unit.ingestion_builders import T0, frame

P = MockPerceiver()


def see(desc, zone="main_gate", fid="F1", t=0):
    return P.perceive(Frame.model_validate(frame(fid, t, zone=zone, desc=desc)))


def dets(result):
    return [o for o in result.observations if o.kind is ObservationKind.DETECTION]


def codes(result):
    return {w.code for w in result.warnings}


# -- empty -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "The lot is clear: no vehicles and no people visible.",
        "Garage bays are empty.",
        "Loading area is unoccupied.",
        "The truck and the person are no longer visible.",
        "Nobody is visible.",
    ],
)
def test_explicit_emptiness_gives_one_empty_observation(text):
    r = see(text)
    assert r.status is PerceptionStatus.EMPTY and len(r.observations) == 1
    o = r.observations[0]
    assert o.kind is ObservationKind.EMPTY and o.object_type is None and o.confidence is None


def test_unrecognised_text_is_inconclusive_not_empty():
    r = see("Fog covers the camera lens.")
    assert r.status is PerceptionStatus.INCONCLUSIVE and r.observations == []
    assert WarningCode.NO_CONCLUSION in codes(r)


def test_negation_in_one_clause_does_not_hide_an_object_in_another():
    r = see("A white van is parked near the gate; no people visible.")
    assert [o.object_type for o in dets(r)] == [ObjectType.VAN]
    r = see("The truck is no longer visible but a person is walking away.")
    assert [o.object_type for o in dets(r)] == [ObjectType.PERSON]


# -- single / multiple objects, attributes ------------------------------------------------------
def test_single_vehicle_with_color_and_action():
    (o,) = dets(see("A red car is parked near the fence."))
    assert (o.object_type, o.attributes.color, o.action) == (
        ObjectType.CAR,
        "red",
        ObjectAction.STATIONARY,
    )
    assert o.attributes.make is o.attributes.model is o.attributes.plate is None
    assert o.confidence is None and o.visibility is None


def test_make_model_color_and_plate_only_when_stated():
    (o,) = dets(see("A dark green Toyota Hilux pickup truck, plate KA05MN1234, is driving in."))
    a = o.attributes
    assert (o.object_type, a.color, a.make, a.model, a.plate) == (
        ObjectType.TRUCK,
        "dark green",
        "Toyota",
        "Hilux",
        "KA05MN1234",
    )


def test_two_objects_are_extracted_independently_with_their_own_attributes():
    r = see("A person is standing next to a blue Ford F150 pickup truck.")
    person, truck = dets(r)
    assert person.object_type is ObjectType.PERSON and person.attributes.color is None
    assert person.action is ObjectAction.STATIONARY
    assert (truck.object_type, truck.attributes.color, truck.attributes.make) == (
        ObjectType.TRUCK,
        "blue",
        "Ford",
    )
    assert truck.action is None  # the text states no action for the truck
    assert [o.observation_id for o in r.observations] == ["OBS-F1-01", "OBS-F1-02"]


def test_color_is_not_taken_from_person_clothing_or_another_object():
    person, van = dets(see("A person in a red jacket is walking past a grey van."))
    assert person.object_type is ObjectType.PERSON and person.attributes.color is None
    assert van.object_type is ObjectType.VAN and van.attributes.color == "grey"


def test_missing_attributes_stay_none_never_guessed():
    (o,) = dets(see("A vehicle is at the gate."))
    assert o.object_type is ObjectType.VEHICLE
    assert o.attributes.model_dump() == {"color": None, "make": None, "model": None, "plate": None}
    assert o.action is None and o.visibility is None


def test_a_plate_word_without_a_value_gives_no_plate():
    (o,) = dets(see("A car is visible but its plate cannot be read."))
    assert o.attributes.plate is None


# -- actions -----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("A person walks along the fence.", ObjectAction.MOVING),
        ("A car is parked by the wall.", ObjectAction.STATIONARY),
        ("A van enters the lot.", ObjectAction.ENTERING),
        ("A truck is leaving the gate.", ObjectAction.EXITING),
        ("A car is driving toward the exit.", ObjectAction.MOVING),  # 'exit' as a noun
        ("The car stopped at the barrier, waiting to be let in.", ObjectAction.STATIONARY),
        ("A person enters and walks to the door.", ObjectAction.ENTERING),  # direction beats moving
    ],
)
def test_supported_actions_only_from_explicit_cues(text, action):
    assert dets(see(text))[0].action is action


def test_no_action_cue_means_no_action():
    (o,) = dets(see("The person remains near the main gate."))
    assert o.action is None


def test_conflicting_action_cues_are_left_unknown_with_a_warning():
    r = see("A car is parked and driving at the gate.")
    assert dets(r)[0].action is None and WarningCode.AMBIGUOUS_ACTION in codes(r)
    r = see("A person enters and leaves the yard.")
    assert dets(r)[0].action is None and WarningCode.AMBIGUOUS_ACTION in codes(r)


def test_negated_action_is_not_read_as_that_action():
    r = see("A car is not moving at the gate.")
    assert dets(r)[0].action is None and WarningCode.NEGATED_ACTION in codes(r)


def test_each_object_gets_the_action_that_follows_it():
    p, c = dets(see("A person is walking beside a car parked at the gate."))
    assert (p.action, c.action) == (ObjectAction.MOVING, ObjectAction.STATIONARY)


# -- visibility / uncertainty / unknown types ---------------------------------------------------
def test_partial_visibility_keeps_attributes_unknown():
    (o,) = dets(see("Part of a vehicle is visible at the edge of the frame."))
    assert o.visibility is Visibility.PARTIAL and o.object_type is ObjectType.VEHICLE
    assert o.attributes.color is None and o.confidence is None


def test_stated_full_visibility():
    (o,) = dets(see("A blue van is fully visible at the gate."))
    assert o.visibility is Visibility.FULL


@pytest.mark.parametrize(
    "text",
    [
        "Something that may be a person is near the gate.",
        "It appears to be a van near the gate.",
        "A car, possibly red, is at the gate.",
    ],
)
def test_hedged_wording_lowers_confidence_and_warns(text):
    (o,) = dets(see(text))
    assert o.confidence == 0.3 and WarningCode.HEDGED in codes(see(text))


def test_hedged_confidence_is_below_the_configured_uncertainty_threshold():
    from aeris.perception.lexicon import HEDGED_CONFIDENCE
    from tests.unit.ingestion_builders import config

    assert HEDGED_CONFIDENCE < config().monitoring.uncertain_confidence_below


def test_unidentified_object_is_kept_as_unknown():
    r = see("Something is moving near the gate.")
    (o,) = dets(r)
    assert o.object_type is ObjectType.UNKNOWN and o.action is ObjectAction.MOVING
    assert WarningCode.UNIDENTIFIED_OBJECT in codes(r)


def test_unsupported_object_noun_is_unknown_not_a_guessed_type():
    r = see("A motorcycle is parked at the gate.")
    (o,) = dets(r)
    assert o.object_type is ObjectType.UNKNOWN and o.action is ObjectAction.STATIONARY
    assert WarningCode.UNSUPPORTED_OBJECT in codes(r)


def test_pedestrian_door_is_not_a_person():
    r = see("The pedestrian door of the main gate is closed.")
    assert dets(r) == [] and r.status is PerceptionStatus.INCONCLUSIVE


# -- counts ------------------------------------------------------------------------------------
def test_explicit_number_gives_that_many_observations():
    r = see("Two cars are parked near the gate.")
    assert len(dets(r)) == 2 and all(o.confidence is None for o in dets(r))
    assert [o.observation_id for o in r.observations] == ["OBS-F1-01", "OBS-F1-02"]


def test_plural_without_number_gives_one_low_confidence_observation():
    r = see("Vehicles are parked near the gate.")
    (o,) = dets(r)
    assert o.confidence == 0.3 and WarningCode.COUNT_UNKNOWN in codes(r)


# -- provenance, determinism, wording variants --------------------------------------------------
def test_frame_reference_zone_and_timestamp_are_preserved():
    f = Frame.model_validate(frame("F9", 123, zone="garage", desc="A red car is parked."))
    (o,) = P.perceive(f).observations
    assert (o.frame_id, o.zone, o.timestamp) == ("F9", Zone.GARAGE, f.timestamp)
    assert o.timestamp == T0.replace(minute=2, second=3)
    e = P.perceive(Frame.model_validate(frame("F8", 0, zone="garage", desc="Garage is empty.")))
    assert (e.observations[0].frame_id, e.observations[0].zone) == ("F8", Zone.GARAGE)


def test_repeated_extraction_is_identical():
    f = Frame.model_validate(frame("F1", 0, desc="A person is standing next to a blue Ford F150."))
    assert P.perceive(f) == P.perceive(f) == MockPerceiver().perceive(f)


def test_case_and_punctuation_variants():
    assert dets(see("a BLUE suv, PARKED."))[0].attributes.color == "blue"
    assert dets(see("A BLUE SUV IS PARKED."))[0].action is ObjectAction.STATIONARY


def test_every_result_validates_as_observations_and_never_mixes_empty_with_detections():
    for text in ["A car is parked; nobody is visible.", "Lot is clear.", "Fog.", "Two vans enter."]:
        r = see(text)
        kinds = {o.kind for o in r.observations}
        assert kinds <= {ObservationKind.EMPTY} or kinds == {ObservationKind.DETECTION}
