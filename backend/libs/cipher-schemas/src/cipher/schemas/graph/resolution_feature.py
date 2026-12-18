"""One scored entity-resolution signal, shared by the resolution explanation and merge suggestions."""

from pydantic import Field

from cipher.schemas._base.base import BaseModel, EnumStr, StrEnum


class FeatureLevel(StrEnum):
    """Ordinal outcome of one comparison feature. `CONFLICT` is a hard veto."""

    CONFLICT = "conflict"
    NONE = "none"
    WEAK = "weak"
    MODERATE = "moderate"
    STRONG = "strong"
    EXACT = "exact"


class ResolutionFeature(BaseModel):
    """One scored comparison signal between a mention and a candidate."""

    name: EnumStr = Field(description="Feature id, e.g. 'name_structure', 'selector_overlap'")
    level: FeatureLevel
    weight: float = Field(description="Fellegi-Sunter match weight for this level (log2 m/u)")
    contribution: float = Field(description="Signed contribution to the total log-odds")
    detail: str | None = Field(default=None, description="Human-readable evidence")
    file_ids: list[str] = Field(
        default=[], description="Files that show the evidence (first few), to open from the chip"
    )
