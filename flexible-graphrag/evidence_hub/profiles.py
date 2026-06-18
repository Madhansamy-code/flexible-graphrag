"""Assessment profile definitions for evidence-hub workflows."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass(frozen=True)
class AssessmentProfile:
    profile_id: str
    name: str
    description: str
    required_entities: List[str]
    optional_entities: List[str]
    output_artifacts: List[str]
    forced_controls: List[str] = field(default_factory=list)
    forced_security_levels: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "profile_id": self.profile_id,
            "name": self.name,
            "description": self.description,
            "required_entities": self.required_entities,
            "optional_entities": self.optional_entities,
            "output_artifacts": self.output_artifacts,
            "forced_controls": self.forced_controls,
            "forced_security_levels": self.forced_security_levels,
            "notes": self.notes,
        }


IBRA_INTERIM_PROFILE = AssessmentProfile(
    profile_id="ibra_interim",
    name="Interim Baseline OT Cyber Risk Assessment",
    description="Scenario-led, non-intrusive FR-level indicative assessment profile.",
    required_entities=["Evidence", "Asset", "Zone", "Conduit", "Risk"],
    optional_entities=["ThreatScenario", "Treatment", "OpenQuestion"],
    output_artifacts=[
        "OT Cyber Risk Register",
        "Vulnerability Analysis Register",
        "Major Residual Risk Treatment Memo",
        "Interim Architecture Risk View",
        "Roadmap to Full IEC 62443",
    ],
    notes=[
        "Does not force SR/RE control-by-control verdicts.",
        "Does not force SL-T determination.",
        "Allows candidate and not_assessed states.",
        "Caveat: documentation-led, non-intrusive, no VAPT.",
    ],
)


FULL_62443_PROFILE_STUB = AssessmentProfile(
    profile_id="full_62443_stub",
    name="Full IEC 62443-3-2/3-3 Profile Stub",
    description="Placeholder profile for later control-depth and SL-T workflows.",
    required_entities=["Evidence", "Asset", "Zone", "Conduit", "Risk"],
    optional_entities=["SR", "RE", "SL-T", "ControlVerdict"],
    output_artifacts=["Full control assessment", "SL-T rationale"],
    forced_controls=["future"],
    forced_security_levels=["future"],
    notes=["Not implemented in v1; included to prove profile extensibility."],
)


class ProfileRegistry:
    def __init__(self):
        self._profiles = {
            IBRA_INTERIM_PROFILE.profile_id: IBRA_INTERIM_PROFILE,
            FULL_62443_PROFILE_STUB.profile_id: FULL_62443_PROFILE_STUB,
        }
        self.default_profile_id = IBRA_INTERIM_PROFILE.profile_id

    def list_profiles(self) -> List[Dict]:
        return [profile.to_dict() for profile in self._profiles.values()]

    def get(self, profile_id: str) -> AssessmentProfile:
        return self._profiles[profile_id]

    def default(self) -> AssessmentProfile:
        return self.get(self.default_profile_id)
