"""The structured input accepted from a trusted camera worker."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Identifier = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")]
Unit = Annotated[float, Field(ge=0, le=1)]
OBSTRUCTION_CLASSES = frozenset({"bicycle", "bus", "car", "motorcycle", "truck", "box", "crate", "pallet"})
OBSTRUCTION_SECONDS = 10


class CameraEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: Identifier
    camera_id: Identifier
    zone_code: Identifier
    kind: Literal["object", "stationary", "people", "plate"]
    observed_at: AwareDatetime
    samples: int = Field(ge=2, le=100_000)
    confidence: Unit
    label: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9 _-]{0,47}$")
    box: tuple[Unit, Unit, Unit, Unit] | None = None  # normalized x1, y1, x2, y2 in the camera image
    count: int | None = Field(default=None, ge=1, le=300)
    moving: bool | None = None
    stationary_seconds: float | None = Field(default=None, ge=OBSTRUCTION_SECONDS, le=86_400)
    plate: str | None = Field(default=None, pattern=r"^[A-Z0-9]{4,12}$")

    @model_validator(mode="after")
    def check_shape(self) -> "CameraEvent":
        if (self.kind == "people") != (self.count is not None):
            raise ValueError("Only people events carry an anonymous count.")
        if (self.kind == "plate") != (self.plate is not None):
            raise ValueError("A plate reading belongs only to a plate event.")
        if self.plate and (not any(ch.isdigit() for ch in self.plate) or not any(ch.isalpha() for ch in self.plate)):
            raise ValueError("A plate reading must contain letters and digits.")
        if (self.kind == "stationary") != (self.stationary_seconds is not None):
            raise ValueError("Stationary events require a duration.")
        if self.kind != "object" and self.moving is not None:
            raise ValueError("Motion state belongs only to an object sighting.")
        if self.kind == "people":
            if self.label is not None or self.box is not None:
                raise ValueError("People events carry only aggregate counts.")
        elif not self.label or self.label in {"person", "people"} or self.box is None:
            raise ValueError("Object events require a non-person class and box.")
        if self.box is not None:
            x1, y1, x2, y2 = self.box
            if x1 >= x2 or y1 >= y2:
                raise ValueError("Camera box has no area.")
        return self
