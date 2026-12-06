"""A scripted stand-in for the OpenAI provider. It returns what a correct model *should* extract for the
seed captures, so tests exercise everything after the model (grounding, resolve, checks, scoring,
persistence) deterministically and offline. Model calls are still logged, with zero cost."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from amber_site.llm import LLM, LLMUnavailable, Segment, Transcript


def ev(span: str, quote: str) -> dict[str, str]:
    return {"span_id": span, "quote": quote}


def decision(**kw: Any) -> dict[str, Any]:
    base = {"summary": "", "element_ref": None, "element_evidence": None, "material_ref": None, "material_evidence": None,
            "refers_to_here": False, "change_kind": "other", "attribute": None, "from_value": None, "to_value": None,
            "value_evidence": None, "is_delta": False, "target_zone_ref": None, "target_evidence": None, "reason": None,
            "reason_evidence": None, "decided_by_role": None, "role_evidence": None, "is_final": True,
            "reverses_previous": False}
    base.update(kw)
    return base


def seed_extraction(prompt: str) -> dict[str, Any]:
    if "DB-3C" in prompt and "spine corridor" in prompt:
        return {"decisions": [
            decision(summary="Move DB-3C from the electrical room to the spine corridor wall next to the riser door.",
                     element_ref="DB-3C", element_evidence=ev("S4", "let's move DB-3C out to the spine corridor"),
                     change_kind="move", attribute="location", target_zone_ref="the spine corridor",
                     target_evidence=ev("S4", "out to the spine corridor"),
                     reason="cable tray clashes with it and it would lose the 1.2 m working space",
                     reason_evidence=ev("S2", "The new cable tray run along this wall clashes with DB-3C"),
                     decided_by_role="SITE_ENGINEER", role_evidence=ev("S4", "let's move DB-3C out to the spine corridor")),
            decision(summary="Order about 20 m more of the 25 mm conduit for the extra run.",
                     material_ref="25 mm conduit", material_evidence=ev("S6", "more of the 25 mm conduit"),
                     change_kind="quantity", attribute="quantity", to_value="20 m",
                     value_evidence=ev("S6", "about twenty metres more of the 25 mm conduit"), is_delta=True,
                     reason="extra run to the corridor", reason_evidence=ev("S6", "for the extra run to the corridor"),
                     decided_by_role="SITE_ENGINEER", role_evidence=ev("S6", "We'll need about twenty metres more")),
        ]}
    if "slipping" in prompt and "35 kA" in prompt:
        return {"decisions": [
            decision(summary="Use the 35 kA switchboard from stock for SB-2 instead of the 50 kA unit.",
                     element_ref="SB-2", element_evidence=ev("S3", "in stock for SB-2"), change_kind="substitute",
                     attribute="sccr_kA", from_value="50 kA", to_value="35 kA",
                     value_evidence=ev("S3", "We'll take the 35 kA switchboard"),
                     reason="SB-2 delivery slipping about three weeks; protect the energisation date",
                     reason_evidence=ev("S1", "SB-2 is slipping by about three weeks"),
                     decided_by_role="SITE_MANAGER", role_evidence=ev("S3", "We'll take the 35 kA switchboard")),
        ]}
    if "not acceptable" in prompt:
        return {"decisions": [
            decision(summary="Keep SB-2 at 50 kA and wait for the original unit; the 35 kA unit is not acceptable.",
                     element_ref="SB-2", element_evidence=ev("S2", "Keep SB-2 at 50 kA"), change_kind="substitute",
                     attribute="sccr_kA", from_value="35 kA", to_value="50 kA", value_evidence=ev("S2", "Keep SB-2 at 50 kA"),
                     reason="fault level at this board is above 40 kA",
                     reason_evidence=ev("S1", "the fault level at this board is above 40 kA"),
                     decided_by_role="CONSULTANT_ELEC", role_evidence=ev("S2", "Keep SB-2 at 50 kA"), reverses_previous=True),
        ]}
    if "32 amp isolator" in prompt:
        return {"decisions": [
            decision(summary="Install an AC supply for the new exhaust fan: one 32 A isolator next to the battery room door.",
                     material_ref="32 amp isolator", material_evidence=ev("S2", "one 32 amp isolator next to the door"),
                     refers_to_here=True, change_kind="install", attribute="quantity", to_value="one",
                     value_evidence=ev("S2", "one 32 amp isolator"), reason="new hydrogen exhaust fan on this wall",
                     reason_evidence=ev("S1", "added a hydrogen exhaust fan on this wall"),
                     decided_by_role="SITE_ENGINEER", role_evidence=ev("S2", "we have to install an AC supply")),
            decision(summary="Three more metres of the 300 mm cable tray to carry the fan cable across.",
                     material_ref="300 mm cable tray", material_evidence=ev("S3", "the 300 mm cable tray"),
                     change_kind="quantity", attribute="quantity", to_value="three metres",
                     value_evidence=ev("S3", "three metres of the 300 mm cable tray"), is_delta=True,
                     decided_by_role="MEP_COORDINATOR", role_evidence=ev("S3", "We also need three metres")),
        ]}
    if "that AC thing" in prompt:
        return {"decisions": [
            decision(summary="Put in an AC thing here.", material_ref="that AC thing",
                     material_evidence=ev("S1", "put in that AC thing over here"), refers_to_here=True, change_kind="install",
                     decided_by_role="FOREMAN_ELEC", role_evidence=ev("S1", "put in that AC thing"))]}
    if "install an isolator for the fan" in prompt:
        return {"decisions": [
            decision(summary="Install an isolator for the fan.", material_ref="isolator",
                     material_evidence=ev("S1", "install an isolator for the fan"), refers_to_here=True, change_kind="install",
                     attribute="quantity", to_value="two", value_evidence=ev("S1", "two of them"),
                     decided_by_role="SITE_ENGINEER", role_evidence=ev("S1", "install an isolator"))]}
    if "two 63 amp isolators" in prompt:
        return {"decisions": [
            decision(summary="Fit two 63 A isolators for the chiller controls.", material_ref="63 amp isolators",
                     material_evidence=ev("S1", "two 63 amp isolators"), refers_to_here=True, change_kind="install",
                     attribute="quantity", to_value="two", value_evidence=ev("S1", "Fit two 63 amp isolators"),
                     decided_by_role="SITE_ENGINEER", role_evidence=ev("S1", "Fit two 63 amp isolators"))]}
    if "Shift that thing" in prompt:
        return {"decisions": [
            decision(summary="Shift something a bit to the left because it blocks the aisle.", element_ref="that thing",
                     element_evidence=ev("S1", "Shift that thing a bit to the left"), refers_to_here=True, change_kind="move",
                     reason="it's in the way of the aisle", reason_evidence=ev("S1", "it's in the way of the aisle"),
                     decided_by_role="FOREMAN_ELEC", role_evidence=ev("S1", "Shift that thing"), is_final=False),
        ]}
    return {"decisions": []}


class ScriptedLLM(LLM):
    def __init__(self, sink=None, photo_readings: dict[str, tuple[str, str]] | None = None, photo_extractions=None,
                 tamper=None, answer=None):
        super().__init__(mode="fake", models={k: "fake-model" for k in ("extract", "vision", "answer", "transcribe", "embed", "rules")},
                         replay_dir=Path("/nonexistent"), sink=sink)
        self.photo_readings = photo_readings or {}
        self.photo_extractions = photo_extractions or {}
        self.tamper = tamper  # optional fn(dict) -> dict to simulate a model that misquotes
        self.answer = answer
        self.calls: list[str] = []
        self.embed_enabled = True
        self.suggestion: dict | None = None
        self.embedded: list[str] = []

    @property
    def available(self) -> bool:
        return True

    def structured(self, schema, *, system, user, purpose, model_role="extract", variant="a"):
        self.calls.append(purpose)
        self._log(model="fake-model", purpose=purpose, input_tokens=len(user) // 4, output_tokens=50)
        if schema.__name__ == "TranscriptExtraction":
            data = seed_extraction(user)
            if self.tamper:
                data = self.tamper(data, variant)
            return schema.model_validate(data)
        if schema.__name__ == "PhotoExtraction":
            for key, data in self.photo_extractions.items():
                if key in user:
                    return schema.model_validate(data)
            return schema.model_validate({"doc_kind": "unreadable", "manufacturer": None, "manufacturer_evidence": None,
                                          "element_tag": None, "tag_evidence": None, "fields": [], "po_number": None,
                                          "po_evidence": None, "delivery_note_no": None, "dn_evidence": None, "lines": [],
                                          "illegible": ["all"]})
        if schema.__name__ == "WhyAnswer":
            if self.answer is None:
                raise LLMUnavailable("no scripted answer")
            return schema.model_validate(self.answer(user) if callable(self.answer) else self.answer)
        if schema.__name__ == "LabelSuggestion":
            if self.suggestion is None:
                raise LLMUnavailable("no scripted suggestion")
            return schema.model_validate(self.suggestion)
        raise LLMUnavailable(f"no script for {schema.__name__}")

    scene_readings: dict[str, dict] | None = None  # image sha256 -> SceneReading dict, set by site-watch tests

    def vision_structured(self, schema, image_path, *, system, prompt, purpose, variant="a"):
        self.calls.append(purpose)
        sha = hashlib.sha256(Path(image_path).read_bytes()).hexdigest()
        reading = (self.scene_readings or {}).get(sha)
        if reading is None:
            raise LLMUnavailable(f"no scripted reading for this {purpose} call (replay mode)")
        self._log(model="fake-model", purpose=purpose, input_tokens=800, output_tokens=120)
        return schema.model_validate(reading)

    def embed(self, texts, *, purpose="embed"):
        """Deterministic bag-of-words vectors (hashed, plural-insensitive), so the dense channel runs offline.
        Set `embed_enabled = False` to simulate embeddings being unavailable."""
        if not self.embed_enabled:
            raise LLMUnavailable("embeddings turned off in this test")
        self.calls.append(purpose)
        self.embedded.extend(texts)
        self._log(model="fake-embed", purpose=purpose, input_tokens=sum(len(t) // 4 for t in texts))
        out = []
        for t in texts:
            v = [0.0] * 256
            for w in re.findall(r"[a-z0-9]+", t.lower()):
                w = w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 256] += 1.0
            out.append(v)
        return out

    def vision_text(self, image_path, *, system, prompt, purpose, variant="a"):
        self.calls.append(purpose)
        self._log(model="fake-model", purpose=purpose, input_tokens=800, output_tokens=40)
        first, second = self.photo_readings.get(Path(image_path).read_bytes().decode(errors="ignore").strip(), ("NO_TEXT", "NO_TEXT"))
        return first if variant == "a" else second

    def transcribe(self, audio_path, *, purpose="transcribe"):
        raise LLMUnavailable("no audio in tests")


def as_spans(text: str) -> list[str]:
    return [s for s in re.split(r"\n", text) if s.strip()]
