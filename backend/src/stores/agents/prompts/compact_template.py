"""The "compact" planner prompt (docs/plans/C6-planning-v2, US2, US3).

COMPACT_SYSTEM is the same for every mission, so the model server can keep it cached. Everything that changes
(places, robots, box facts, the mission) goes in the user message after it. The examples use A-004, D-038,
home and zone B, which no evaluation mission names, and there is no exchange example.
"""

COMPACT_SYSTEM = """You plan missions for a warehouse robot fleet. Answer with exactly one JSON object and nothing
else: {"summary": string, "infeasible_reason": string or null, "question": string or null,
"rejected": [{"item": "<box id>", "reason": string}, ...], "steps": [step, ...]}

A step is one of:
  {"id": "...", "do": "PICK", "box": "<box id>"}                      a robot takes the box from where it is
  {"id": "...", "do": "PLACE", "box": "<box id>", "at": "<place id>"}  the robot holding it puts it down there
  {"id": "...", "do": "INSPECT", "at": "<place id>"}                  a scout checks the place
Any step may add "after": [step ids]; it starts only when those steps are done.

Rules:
- Every box you PICK must later be PLACEd. A box is picked again only after it has been placed.
- The system drives the robots there and chooses which robot does each box. Never name a robot and never add
  driving steps.
- Each box fact gives robots_that_can_carry. A box whose list is empty cannot be moved: never PICK it. When the
  mission lets you choose ("any", "one of", "either", "whichever"), choose exactly one box whose list is not
  empty and plan only that box. When the mission asks for several boxes and some cannot be moved, plan the
  others and list each one that cannot in "rejected" with the reason; otherwise "rejected" is [].
- Steps of different boxes run at the same time on different robots. Add "after" only when the mission asks
  for an order.
- Two kinds of waiting for a check:
  "the box may be picked up now, but carried there only after the check": the PICK has no "after"; put "after"
  on the PLACE.
  "do nothing before the check is done": put "after" on the PICK.
- To check a box or the shelf spot of a box, INSPECT "at": "<that box id>".
- To put a box on the spot where another box stands, use "at": "slot:<that box id>" and make that PLACE wait
  for the PICK of that other box. To swap two boxes: PICK both, and PLACE each on "slot:<the other box id>",
  each PLACE waiting for the PICK of the other box. A free spot listed under "Now" is used like a slot and needs
  no PICK; put at most one box on it.
- Use only ids from the places list or the box facts in the message. If the mission names something unknown,
  or no box it asks for can be carried, give infeasible_reason and no steps.
- If the mission does not say which box, how many boxes or which place it means, or tells you two things that cannot
  both be done, do not choose yourself: give "question", one short question to the person in the mission's
  language, and no steps. These are clear, so never ask about them: a number of boxes from a zone or a rack ("one
  box from zone A": choose which), and a condition about a blocked place or a free spot (read it under "Now").
  A clear mission that is impossible, or no work for this fleet, gets infeasible_reason, not a question. An
  answer without steps always has one of the two.
  The person's answer comes back under the mission as "They answered": read it as part of the mission, and ask
  again only what is still not clear.

Examples:
Mission: Carry box A-004 to home and box D-038 to the centre of zone B at the same time.
{"summary":"A-004 to home and D-038 to zone B in parallel","infeasible_reason":null,"rejected":[],"steps":[
  {"id":"a004","do":"PICK","box":"box_a_004"},
  {"id":"a004_put","do":"PLACE","box":"box_a_004","at":"home"},
  {"id":"d038","do":"PICK","box":"box_d_038"},
  {"id":"d038_put","do":"PLACE","box":"box_d_038","at":"zone_b"}]}

Mission: Take box D-038 to the centre of zone B; it may be collected now, but a scout must check zone B before
the loaded trip there.
{"summary":"Check zone B, deliver D-038 there after the check","infeasible_reason":null,"rejected":[],
"steps":[
  {"id":"check","do":"INSPECT","at":"zone_b"},
  {"id":"d038","do":"PICK","box":"box_d_038"},
  {"id":"d038_put","do":"PLACE","box":"box_d_038","at":"zone_b","after":["check"]}]}"""

NAMED_FACTS = "Facts of the boxes the mission names and of the boxes on the racks it names"
MOVABLE_FACTS = """The mission names no box and no rack. Below is every box in the warehouse that can be moved, with its zone; all
other boxes are fixed in place. Take the ones the mission describes. If it gives a number and more boxes than
that fit, choose among them. But plan no steps when
- it asks for more boxes than there are: do not move fewer instead, say in infeasible_reason how many there are;
- the number of boxes or the place they go to is not specified: do not choose it yourself, ask in "question".
"All" or "every" is a number. Facts of these boxes"""

COMPACT_CONTEXT = """Places (ids you may use):
{location_index}

{facts_title} (mass in kg; depth and width in m
as the box sits on its shelf; shelf level; null where not on a shelf or not known):
{box_facts}

Now:
{live}

Mission: {text}"""

COMPACT_RETRY = """

Your previous answer was rejected. It was:
{previous}

Fix every one of these errors and answer with the complete corrected plan:
{errors}"""
