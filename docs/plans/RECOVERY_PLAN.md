# Recovery plan: what the fleet does when a step fails (parts A to F)

Agreed with the user in December 2026. Status as of 2026-12-23; everything since `32ac91a` is uncommitted.

| Part | What | Status |
|---|---|---|
| A | **No-progress check.** A drive that gets no 1 m closer along its route for 120 s (or waits over 300 s in total) stops, runs unstick, takes a camera picture and goes to the supervisor LLM. | Done 2026-12-21 |
| B | **Live positions.** Each robot's x, y and nearest place, in the planner's and the supervisor's prompts. | Done 2026-12-22 |
| C | **REROUTE.** The code finds up to 3 ways round the spot ahead on the map. Nav2 checks each one, and the LLM picks one. The spot is saved for the whole fleet for 10 min, and later drives go round it with no LLM call. | Done 2026-12-23 (Gazebo: west block COMPLETED; two-robot runs end on pick.py or map problems) |
| D | **HANDOVER.** A robot that can't get its box to the goal puts it on a free shelf spot it can reach. That spot's level must also fit another carrier. Another robot then picks it up from there and finishes the job. The robot goes back to IDLE (the user's choice, 2026-12-23: not MAINTENANCE). If the box can't be put down: ESCALATE. | Done 2026-12-23. Gazebo H12 run 5: husky1 put A-037 back, mir1 took it to the conveyor (runs 1 to 5 in REAPPLY_ON_PETER.md) |
| E | **Switched off 2026-12-25, the user's choice** (`PERSON_QUESTION_S` 0: escalated at once; the LLM now asks only about a mission text that is not clear, `ask_unclear.py`). **A new place, approved by a person.** Before a robot that holds a box is escalated, the code lists free places that fit the box and can be reached, the LLM picks one and asks a person in plain words. The LLM reads the answer: yes sends the box there, no escalates, and when the answer is not clear it asks the person again (4 questions at most, 30 min to answer each: `PERSON_QUESTION_S`, 0 turns it off). | Done 2026-12-23: unit and database tests, and 12 of 12 real answers read right by Sonnet. Gazebo 2026-12-24 (`20261223-ask-person-1`): dock closed, husky1 asked for staging, "maybe" was asked again, "yes" sent the box there |
| F | **Go first.** A robot may use a corridor another robot reserved, if it will be out of it at least 15 s before the other one arrives. Code decides this, not the LLM, because it is a matter of seconds. | Not started; last, because it changes the reservations that prevent crashes |

Rules that hold for every part:
- Nav2 always drives. The LLM only chooses: which way, which robot moves, wait, replan, hand over, escalate.
- Every LLM answer is checked by code. A wrong answer goes back to the LLM with the error.
- A person's yes counts only for the place that was asked about. Another place the person names is asked again.
- A RETRY-type answer counts toward `SUPERVISOR_MAX_RETRIES` (2). The exception is a step's first CLEAR_WAY, because the robot in the way is not the stuck robot's fault.

Problems found along the way that are not fixed yet are listed under "Still open" in `REAPPLY_ON_PETER.md`.
