"""Structured-output schemas the models must fill, and the prompts that ask for them.

Every field the model extracts comes with `Evidence` (segment ID + verbatim quote). Code then checks
the quote against the real transcript or photo reading (grounding.py). The model never decides a verdict.
Schemas are strict-mode friendly: every field is required, and optional values are `X | None`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .vocab import TYPE_NAMES, attribute_names, attributes

AttributeName = Literal[tuple(attribute_names())]  # type: ignore[valid-type]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(_Strict):
    span_id: str = Field(description="ID of the segment/line the quote comes from, e.g. 'S3' or 'L2'.")
    quote: str = Field(description="The exact words from that segment, copied verbatim. Short: 2-15 words.")


# ------------------------------------------------------------------ speech / text

ChangeKind = Literal["move", "substitute", "quantity", "requirement", "install", "other"]


class ExtractedDecision(_Strict):
    summary: str = Field(description="One plain sentence: what was decided.")
    element_ref: str | None = Field(description="The equipment the decision is about, exactly as said (e.g. 'DB-3C', "
                                                "'the transfer switch', 'that thing'). Null for bulk materials.")
    element_evidence: Evidence | None
    material_ref: str | None = Field(description="For bulk materials (conduit, cable tray, cable), or for a new item to "
                                                 "install that has no equipment tag (an isolator, a socket, a fan), the "
                                                 "item as said, with its size or rating if said (e.g. '32 amp isolator'). "
                                                 "Leave out how many.")
    material_evidence: Evidence | None
    refers_to_here: bool = Field(description="True only if the speaker points at the spot they are standing at "
                                             "('this panel here', 'right here', 'yahan wala').")
    change_kind: ChangeKind = Field(description="move = relocate; substitute = different product/rating; "
                                                "quantity = more/less of a material already being ordered; requirement = "
                                                "change a spec value; install = a new item has to be installed or added "
                                                "that isn't on the drawings (e.g. an isolator for a new fan); other.")
    attribute: AttributeName | None = Field(description="Which attribute changes, from the allowed list. Null if none fits.")
    from_value: str | None = Field(description="Old value with unit as said, e.g. '50 kA'. Null if not said.")
    to_value: str | None = Field(description="New value with unit as said, e.g. '35 kA' or '20 m'. For install: how "
                                             "many or how much, as said (e.g. 'one', 'three metres'). Null if not said.")
    value_evidence: Evidence | None = Field(description="Quote containing to_value.")
    is_delta: bool = Field(description="True if to_value is an amount to add/remove ('20 m more'), not a new total.")
    target_zone_ref: str | None = Field(description="For moves: where it goes, as said (e.g. 'the spine corridor').")
    target_evidence: Evidence | None
    reason: str | None = Field(description="Why, in a few words, only if a reason is stated.")
    reason_evidence: Evidence | None
    decided_by_role: str | None = Field(description="Role of who decided or agreed (e.g. 'SITE_MANAGER'). Use the "
                                                    "speaker role labels given. Never a personal name.")
    role_evidence: Evidence | None
    is_final: bool = Field(description="True if agreed/decided. False if only proposed, asked or speculated.")
    reverses_previous: bool = Field(description="True if this explicitly cancels or reverses an earlier decision.")


class TranscriptExtraction(_Strict):
    decisions: list[ExtractedDecision]


EXTRACT_SYSTEM = """You turn construction site speech into structured decision records for a site decision log.

Rules:
- Extract only decisions or agreed changes about equipment, materials, locations or specs. Skip greetings,
  status updates and questions. One record per distinct decision. Return an empty list if there are none.
- Copy references exactly as spoken. Do NOT correct, complete or invent tags, model numbers, values or rooms.
- A new item that must be installed or added (not a tagged piece of equipment) is change_kind install: put the
  item and its size/rating in material_ref, how many in to_value with attribute quantity. Never invent a size,
  rating or quantity that wasn't said.
  If something is vague ("that thing", "a bit to the left"), keep it vague and leave unknown fields null.
- Every non-null field must have evidence: the segment id and a short verbatim quote from that segment.
- `attribute` must be one of the allowed names or null.
- `decided_by_role`: use the speaker role labels shown in brackets. Never output personal names.
"""

EXTRACT_SYSTEM_B = """You are auditing a site recording for decisions that change what gets built or ordered.
List each decision separately. Use only words that are actually in the transcript; never fill gaps.
For each field you fill, cite the segment id and quote the exact words. Unknown means null.
Attributes must come from the allowed list. Roles come from the speaker labels; never names.
A new untagged item that has to be installed is change_kind install (item and size in material_ref, how many in to_value)."""


def transcript_prompt(segments: list[dict], context: str) -> str:
    lines = "\n".join(f"{s['span_id']} [{s.get('speaker_role') or 'SPEAKER'}] {s['text']}" for s in segments)
    return f"{context}\n\nAllowed attributes: {', '.join(attribute_names())}\n\nTranscript:\n{lines}"


# ------------------------------------------------------------------ photos

VERBATIM_SYSTEM = "You are an exact transcriber of text visible in photos. You never interpret or correct."
VERBATIM_PROMPT = ("Write down every piece of text visible in this photo, line by line, exactly as printed, "
                   "including codes, numbers and units. Do not explain, translate, correct or complete anything. "
                   "Write ? for any character you cannot read. If there is no readable text, reply NO_TEXT.")
SECOND_READING_PROMPT = ("List all characters and words printed in this image in reading order, one line per printed "
                         "line. Keep the exact characters (0 vs O, 1 vs I, 8 vs B matter). Use ? for unclear characters. "
                         "No commentary. If nothing is readable, reply NO_TEXT.")


class PhotoField(_Strict):
    attribute: AttributeName
    value: str = Field(description="Exactly as written in the reading, including unit.")
    evidence: Evidence


class PhotoLine(_Strict):
    description: str | None
    model_no: str | None
    qty: str | None = Field(description="Quantity as written, with unit if shown.")
    po_line_ref: str | None = Field(description="Order line number if the line shows one.")
    evidence: Evidence


class PhotoExtraction(_Strict):
    doc_kind: Literal["nameplate", "delivery_note", "label", "other", "unreadable"]
    manufacturer: str | None
    manufacturer_evidence: Evidence | None
    element_tag: str | None = Field(description="A site equipment tag if printed (e.g. on a sticker), else null.")
    tag_evidence: Evidence | None
    fields: list[PhotoField] = Field(description="Nameplate/label ratings and model number.")
    po_number: str | None
    po_evidence: Evidence | None
    delivery_note_no: str | None
    dn_evidence: Evidence | None
    lines: list[PhotoLine] = Field(description="Delivery note item lines. Empty for nameplates.")
    illegible: list[str] = Field(description="Things that seem to be there but are unreadable (e.g. 'model number').")


PHOTO_EXTRACT_SYSTEM = """You turn the verbatim text reading of a site photo into structured fields.
Use ONLY the reading lines given. Copy values exactly as written (keep the reading's characters even if they
look wrong). Never fill in a missing or unreadable value: put it under `illegible` instead.
Every field needs evidence: the line id and the exact text from that line. Attributes come from the allowed list."""


def photo_prompt(lines: list[dict]) -> str:
    body = "\n".join(f"{ln['span_id']}: {ln['text']}" for ln in lines)
    return f"Allowed attributes: {', '.join(attribute_names())}\n\nReading:\n{body}"


# ------------------------------------------------------------------ answers

class WhyAnswer(_Strict):
    answer: str = Field(description="2-4 short sentences. Every sentence ends with the source numbers it relies on, "
                                    "like [1] or [2][3]. Only state what the sources say.")
    used_sources: list[int]
    insufficient: bool = Field(description="True if the sources do not explain it.")


WHY_SYSTEM = """You explain to someone standing on a construction site why a piece of equipment is the way it is.
Use only the numbered sources. Every sentence must cite at least one source number in brackets. If the sources
do not explain it, say so and set insufficient=true. Mention open conflicts or pending approvals plainly.
Never invent names, dates, values or reasons. Roles only, no personal names."""


RFI_SYSTEM = """You answer a request for information (RFI) from a construction site engineer, using only the numbered
project records given (site decisions, spec clauses, transcript lines, drawings, orders). Every sentence must end with
the source numbers it relies on, like [1] or [2][3]. Quote numbers, units, tags and clause numbers exactly as the sources
give them. If the sources do not answer the question, or it needs a decision nobody has recorded yet, say so and set
insufficient=true: a person will answer it. Never add typical values, other standards, advice or your own judgement.
Roles only, no personal names."""


# ------------------------------------------------------------------ spec rules

def rule_attributes() -> list[str]:
    """Attributes a spec rule can be about: numeric and with a unit (not order quantities)."""
    return [a for a, s in attributes().items() if s.get("kind") == "number" and s.get("unit")]


RuleAttribute = Literal[tuple(rule_attributes())]  # type: ignore[valid-type]
ElementType = Literal[tuple(TYPE_NAMES)]  # type: ignore[valid-type]


class ExtractedRule(_Strict):
    applies_types: list[ElementType] = Field(description="Equipment types the requirement is about, from the allowed list. "
                                                         "Use the clause words and the section title; never guess.")
    applies_tags: list[str] = Field(description="Equipment tags (e.g. 'SB-2') only if the clause names them. Usually empty.")
    attribute: RuleAttribute = Field(description="Which measurable attribute, from the allowed list.")
    op: Literal["gte", "lte", "eq"] = Field(description="gte for 'not less than / at least / minimum', lte for "
                                                         "'not more than / not exceed / maximum', eq for an exact value.")
    value: float = Field(description="The number exactly as written in the clause.")
    unit: str = Field(description="The unit exactly as written next to the number (e.g. 'kA', 'm', 'kVA').")
    quote: str = Field(description="Words copied verbatim from the clause that contain the comparison and the value, "
                                   "e.g. 'not less than 50 kA'. 3-15 words.")


class ClauseRules(_Strict):
    rules: list[ExtractedRule] = Field(description="One entry per measurable requirement. Empty if there is none.")
    unclear: str | None = Field(description="If the clause has a measurable requirement that does not fit the allowed "
                                            "attributes or types, or is ambiguous, say so here in one sentence. Else null.")


RULES_SYSTEM = """You read one clause of a construction specification and extract its measurable requirements.

Rules:
- Only what this clause itself requires. Never use outside knowledge or typical values.
- attribute must come from the allowed list; if the requirement is about something not in the list
  (temperature, colour, warranty, material, ...), do not force it: return no rule for it and explain in `unclear`.
- value and unit exactly as written; quote copied word for word from the clause text (not from the context lines).
- applies_types: the equipment the requirement is about, from the allowed types, based on the clause and section title.
- A clause with no number to comply with (submittals, procedures, materials) has no rules: return an empty list
  and unclear = null.
"""


def rules_prompt(section: str, section_title: str, article: str, article_title: str, lead_in: list[str],
                 clause_locator: str, clause_text: str) -> str:
    attrs = "\n".join(f"- {a}: {attributes()[a].get('label')} ({attributes()[a].get('unit')})" for a in rule_attributes())
    types = ", ".join(TYPE_NAMES)
    ctx = f"Section {section} {section_title}; article {article} {article_title}."
    if lead_in:
        ctx += " Parent clause text: " + " / ".join(lead_in)
    return (f"Allowed attributes:\n{attrs}\n\nAllowed equipment types: {types}\n\nContext (not quotable): {ctx}\n\n"
            f"Clause {clause_locator}:\n{clause_text}")


SPEC_SYSTEM = """You answer a question about a construction project's specification for someone on site.
Use only the numbered sources. Every sentence must end with the source numbers it relies on, like [1] or [2][3].
Quote numbers, units and clause numbers exactly as the sources give them. If the sources do not answer the question,
say so and set insufficient=true. Never add typical values, other standards or your own judgement."""
