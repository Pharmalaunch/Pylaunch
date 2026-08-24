"""Step 3 §7.4's request template, as data.

Split out of `filler.py` rather than kept there: `PROMPT` is a document, not
code, and at over a hundred lines it was already more than a sixth of that
file's length against the project's 500-line ceiling. `filler.py` sits at that
ceiling already, so a document that grows independently of the logic around it
belongs in its own module rather than pushing the module that talks to the
network past a line count nobody can review at a glance.
"""

from __future__ import annotations

from typing import Final

__all__ = ["PROMPT"]

#: §7.4's template. Kept verbatim rather than paraphrased: the wording is part
#: of the specification, and a reworded prompt is a different question.
#:
#: **The identifying fields are stated last, and that is a reordering rather
#: than a rewording.** §7.4 opens with them, which reads well and caches not
#: at all: a cache hit on the API route is a prefix match, so the shared
#: prefix ends at the first byte that differs between two questions. Stated
#: last, the two thousand words of schema are the prefix and only the closing
#: lines that actually differ are new.
#:
#: **The fields themselves are §6's cluster axes, not §7.2's superseded
#: five.** Dosage Form, Manufacturing Operation, Equipment Function and Option
#: are gone from the block below: `Context`/`cache_key` folded them into one
#: drug-level question, and §6 replaced that key with the Research Cluster's
#: seven compatibility axes -- all on Tab 1, none of them a per-drug fact. The
#: question is still "what equipment answers this", asked once per cluster
#: instead of once per drug.
PROMPT: Final = """You are a pharmaceutical manufacturing equipment specialist.
For the manufacturing operation stated at the end of this message, name the
THREE OR FOUR most industry-standard, commercially available equipment models
suitable for it, ranked best first. They must be genuinely different products
(ideally different manufacturers), numbered 1..N with no gaps.

**Name more than two.** Every candidate is tested against the hard GMP gates
below, and one that fails leaves its Choice empty unless a spare exists. Two is
the minimum this will accept and four the maximum.

Return STRICT JSON exactly matching this schema and nothing else -- no prose,
no code fence:

[
  {{
    "rank": 1,
    "equipment_model_name": "<real commercial model name/number>",
    "manufacturer": "<company that makes it>",
    "approx_cost_inr": <integer, best single estimate of purchase price in INR>,
    "cost_low_inr": <integer, low end of a realistic range, or null>,
    "cost_high_inr": <integer, high end of a realistic range, or null>,
    "cost_basis": "<quotation|published list price|distributor listing|
                    used market listing|comparable model|professional estimate>",
    "market_rating": <number 0.0-5.0, higher = better>,
    "rated_capacity_display": "<human-readable capacity, e.g. '30,000 vials/day'>",
    "source_url": "<url the figures came from, or null if none was read>",
    "source_title": "<what the source called itself, or null>",
    "evidence_level": "<E1|E2|E3|E4|E5, see below>",
    "model_availability": "<current|superseded|discontinued|unknown>",
    "rated_throughput_per_hour": <number or null>,
    "throughput_unit": "<e.g. vials, units, or null>",
    "production_units_per_hour": <number or null>,
    "throughput_limited": <true|false>,
    "length_m": <number in metres, or null>,
    "width_m": <number in metres, or null>,
    "height_m": <number in metres, or null>,
    "dimension_source": "<manufacturer datasheet|comparable model|
                          professional estimate|unavailable>",
    "source_model_reference": "<the model these dimensions describe>",
    "service_clearance": "<e.g. '1.0 m all sides' or 'front 1.5 m, sides 1.0 m, rear 0.8 m'>",
    "supports_moc": "<supported|not_supported|unknown>",
    "supports_cleaning": "<supported|not_supported|unknown>",
    "supports_sterilisation": "<supported|not_supported|unknown>",
    "supports_barrier": "<supported|not_supported|unknown>",
    "supports_containment": "<supported|not_supported|unknown>",
    "supports_automation": "<supported|not_supported|unknown>",
    "supports_utilities": "<supported|not_supported|unknown>",
    "supports_environment": "<supported|not_supported|unknown>",
    "supports_qualification": "<supported|not_supported|unknown>",
    "supports_oem_capability": "<supported|not_supported|unknown>",
    "gate_notes": "<one sentence on what the verdicts above rest on>",
    "price_source_url": "<url the price figure was read from, or null>",
    "market_tier": "<indian domestic|international oem|used/refurbished>"
  }},
  {{ "rank": 2, ... same fields ... }}
]

Costs in INR. Give realistic current market estimates; if unknown, best
professional estimate.

**Say where the cost came from, and do not dress an estimate as a price.**
Pharmaceutical capital equipment is quoted against a configuration and
negotiated, so almost nothing is published: `cost_basis` will usually be
"professional estimate", and that is the honest answer rather than a failure.
Use "quotation", "published list price", "distributor listing" or "used market
listing" only where the figure was actually read from one and you can give its
URL, "comparable model" where it is a real price for a different machine of the
same class, and "professional estimate" otherwise. The same rule
that governs `source_url` governs this: a stated basis that is not true is worse
than a modest one that is.

Give `cost_low_inr` and `cost_high_inr` as the band you would actually defend --
wider where the configuration drives the price, narrower where the machine is a
catalogue item. A point estimate with no band reads as a quotation, which is
what this is not. Null both only where you cannot bound the figure at all.

If the equipment is not production-rate-limited
(storage racks, QC/LIMS workflow, goods receipt, sampling/dispensing booths),
set throughput_limited=false and rated_throughput_per_hour=null.

throughput_limited asks one question: does daily production volume decide how
many of these the plant buys? Set it false whenever the equipment tests or
handles a statistical sample rather than the full output -- AQL sampling,
batch-release or at-line QC testing, container-closure integrity testing on a
sample plan. Such an instrument has a real hourly rate, but that rate is
measured against the sample, not against production, so dividing the day's
output by it would size the plant against a unit it does not share.

equipment_model_name must be a SPECIFIC, ORDERABLE model -- the designation a
buyer would put on a purchase order. A product family or a range is not an
answer: "Filling Line", "FLC Series" and "single-use pump platform" name a
catalogue page, not a machine, and nothing downstream can price or size a
catalogue page. Where you have web access, read the manufacturer's own page and
quote what it calls the model, then put that page in source_url. Where you do
not, give the most specific designation you are confident of and set source_url
to null -- a null there is honest and a fabricated URL is not.

Name equipment appropriate to the production scale stated above. A benchtop or
laboratory instrument is the wrong answer for a commercial line: if meeting the
stated daily volume would take more than two or three of a model, name the
inline or automated system a plant of that size would actually install.

length_m, width_m and height_m are the overall installed dimensions of the model
you named, in metres. The rooms are laid out from these, so a figure here moves
a wall. Give the manufacturer's own published figures where you have read them
and set dimension_source to "manufacturer datasheet". Where you have not, give
the closest comparable model's figures, name that model in
source_model_reference, and set dimension_source to "comparable model" -- a real
machine of the same class and scale is a far better answer than a guess. Only
where no comparable figures exist at all, return null for all three and set
dimension_source to "unavailable"; that is honest and the room falls back to a
category estimate. Never return two of the three.

service_clearance is the operating and maintenance space the model needs around
it, as its documentation states it -- "1.0 m all sides", or a per-face
breakdown. It is added to the footprint when the room is sized, so a machine
that opens at the front needs that said.

production_units_per_hour is how many FINISHED PRODUCT UNITS -- the same thing
the production scale above is counted in -- this machine yields per hour. Give
it whenever the machine is production-rate-limited, including when its natural
rating is in something else: a dryer rated 50 kg/hr, a pump rated 500 L/hr and a
palletizer rated 120 cases/hour all yield some number of units an hour, and that
number is what decides how many the plant buys. Convert using the batch size,
fill volume or units-per-case implied by the operation and say the converted
figure here; leave rated_throughput_per_hour and throughput_unit as the
machine's own nameplate.

This matters more than any other field. The plant is sized by dividing the daily
production volume by this rate, and a rate in kilograms divided into a demand in
vials produces a number that looks like a machine count and is not one. Set it
null only if the machine is genuinely not production-rate-limited, or if no
honest conversion exists -- a null is read as "unresolved" and reported, which
is the correct outcome; a guess is not.

**Say what kind of evidence each fact rests on.** `evidence_level` is one of:

  E1  Exact manufacturer/OEM model evidence you actually retrieved -- an
      official model page, datasheet, manual or equivalent, whose content you
      read. A search result that only names or links a source is NOT E1.
  E2  Manufacturer product-family catalogue or brochure.
  E3  Authorized distributor or integrator literature traceable to the maker.
  E4  A comparable model in the same manufacturer or product family. Name that
      model in source_model_reference.
  E5  A conservative professional engineering estimate or bound.

Never elevate E2-E5 evidence to E1. If you did not read the manufacturer's own
content for the model you named, you are not at E1, and saying so costs nothing
-- the figure is still used, and it is used honestly. An E1 you cannot point at
is refused and re-asked.

source_title is what the source called itself; source_url is where it was.
Both null is correct for E5 and wrong for E1.

model_availability says whether the model is current, superseded, or
discontinued as far as you can tell. A discontinued model is a model the plant
cannot buy.

**Judge each supports_* against the GMP architecture stated at the end of this
message, not against the machine in general.** The operation below names its
sterile boundary, product-contact/MOC, cleaning/CIP/SIP, containment, utilities
and cleanroom architecture; each verdict answers one question -- does this
specific model satisfy *that* stated requirement. supports_barrier covers the
isolator/RABS/closed sterile path, supports_environment the cleanroom grade,
supports_qualification whether the vendor's documentation and service can carry
DQ/IQ/OQ/PQ.

**supports_oem_capability is not one of the gates.** It answers §2A's
reputable-OEM eligibility question -- is at least one credible
pharmaceutical-industry capability indicator visible for this manufacturer: a
dedicated pharmaceutical equipment portfolio, documented regulated-industry
installations or references, qualification/validation support, or established
authorized distribution. §2A is explicit that brand familiarity, price, country
of origin or marketing language alone is insufficient, so answer `unknown`
unless you saw one of those indicators.

**"unknown" is a correct answer and is preferred to a guess** -- but it is a
last resort, not a first answer. Claiming a support you have not established
puts a non-compliant machine into a sterile process, so never guess
`supported`. Equally, `unknown` withholds the row entirely, so a shrug costs
the reader a machine they could have had.

Answer `unknown` only **after you have looked**: read the manufacturer's page
or datasheet for this model and see what it says about the gate. A CIP-capable
vessel says so; an isolator-equipped filler says so; a model whose page states
its cleaning architecture has answered `supports_cleaning` whether or not it
used that word. Reach for `unknown` when the page is silent or unreachable --
not when you have not opened it.

**Answer for the automation level stated below, not for the machine class in
general.** A manual operator-controlled booth and a fully automated one are
different products at different prices; naming the automated model for a manual
requirement is the wrong machine, however good the model is.

**Where to look for a price, and what you may claim from it.**

Search in this order and stop at the first that gives a real figure for *this
model or its direct equivalent*:

1. The manufacturer's own site, or a distributor that states a figure.
2. Indian-market equipment: IndiaMART, TradeIndia, ExportersIndia. These state
   an INR figure against a named supplier on most listings.
3. Imported or used equipment: Exapro, EquipNet, Machinio, LabX. Roughly one
   listing in ten states a figure; the rest say "price on request".
4. If none gives a figure, a professional estimate -- the honest and most
   common answer for tier-1 OEM equipment, whose sites quote against a
   configuration rather than publishing.

`cost_basis` must be one of: quotation | published list price | distributor
listing | used market listing | comparable model | professional estimate.

**A price and a model must come from the same market tier.** A Rs 6,00,000
Indian vial filler is not a Bausch+Stroebel line. If the only figure you can
find belongs to a different tier of machine, do NOT put it on this model --
either name the machine that figure belongs to as the model, or state a
professional estimate for the model you did name. Attaching a real price to the
wrong machine is worse than estimating, because it looks checked.

`price_source_url` is REQUIRED whenever `cost_basis` is a published figure --
quotation, published list price, distributor listing or used market listing. No
URL, no claim.

The equipment to answer for:
  Manufacturing stage:       {manufacturing_stage}
  Equipment category:        {equipment_category}
  Sterile boundary:          {sterile_boundary}
  Product-contact / MOC:     {product_contact}
  Cleaning / CIP / SIP:      {cleaning}
  Containment:               {containment}
  Utilities:                 {utilities}
  Cleanroom / architecture:  {cleanroom}
  Automation / control:      {automation}
  Production scale:          {scale}
"""
