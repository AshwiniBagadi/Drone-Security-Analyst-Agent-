"""Run a perceiver over ingested frames: ``IngestionReport`` -> ``PerceptionReport``.

Frames are processed in the chronological order ingestion produced. Quarantined, rejected and
missing frames never reach perception, so they can never become observations (a missing frame is
a monitoring gap, not an empty observation).
"""

from aeris.ingestion.models import IngestionReport
from aeris.models.common import AerisModel, Id
from aeris.models.observation import Observation
from aeris.perception.base import FramePerception, Perceiver, PerceptionStatus


class PerceptionSummary(AerisModel):
    perceiver: str
    frames_processed: int
    frames_empty: int
    frames_with_detections: int
    frames_inconclusive: int
    observations: int
    detections: int
    empty_observations: int
    warnings: int


class PerceptionReport(AerisModel):
    summary: PerceptionSummary
    frames: list[FramePerception]  # chronological, one per ingested frame
    observations: list[Observation]  # flattened, same order
    inconclusive_frame_ids: list[Id]  # neither empty nor detection: state unknown


def perceive_report(report: IngestionReport, perceiver: Perceiver) -> PerceptionReport:
    results = [perceiver.perceive(item.frame) for item in report.ordered_frames]
    observations = [o for r in results for o in r.observations]
    count = {s: sum(1 for r in results if r.status is s) for s in PerceptionStatus}
    detections = sum(1 for o in observations if o.kind.value == "detection")
    return PerceptionReport(
        summary=PerceptionSummary(
            perceiver=perceiver.name,
            frames_processed=len(results),
            frames_empty=count[PerceptionStatus.EMPTY],
            frames_with_detections=count[PerceptionStatus.DETECTIONS],
            frames_inconclusive=count[PerceptionStatus.INCONCLUSIVE],
            observations=len(observations),
            detections=detections,
            empty_observations=len(observations) - detections,
            warnings=sum(len(r.warnings) for r in results),
        ),
        frames=results,
        observations=observations,
        inconclusive_frame_ids=[
            r.frame_id for r in results if r.status is PerceptionStatus.INCONCLUSIVE
        ],
    )
