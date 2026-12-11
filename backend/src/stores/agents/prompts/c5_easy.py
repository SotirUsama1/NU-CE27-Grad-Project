"""The C5 easy-box planner prompt variant (docs/plans/C5-planning-experiment, iteration 2), opt-in.

Worked examples use eligible easy boxes (Sim shelf_easy_boxes.yaml) that no evaluation mission names: A-004 and
D-038 (husky shelf level 2), zone B and home as places. The default variant stays byte-identical.
"""

C5_EASY_GUIDANCE = """

Units and limits: in the fleet state, max_payload_kg is in kg, max_shelf_box_m gives the largest box depth and
width in metres a robot's arm takes from a rack shelf, and shelf_levels lists the rack shelf levels it reaches
(the same numbering as a box's shelf_level). A robot can carry a box only if all of these fit.

Affinity groups: give every independently transported box its own affinity group (for example cargo_1 and
cargo_2) and keep all four steps of that box in it, so one robot carries the box from pickup to unload. Steps
in different groups may run on different robots at the same time; add a dependency between groups only when
the request orders them. Inspection steps use their own group with the INSPECT capability.

Two different kinds of waiting:
- "wait for the inspection before the loaded trip": only the NAVIGATE_TO(destination) after the load depends
  on the INSPECT_ZONE step; that robot's pickup and load stay free to start at once.
- "only after the inspection is complete, start the next robot": the first step of the waiting group, its
  first NAVIGATE_TO, depends on the INSPECT_ZONE step, so that robot starts no work before the inspection."""


C5_EASY_EXAMPLES = """Mission: Carry box A-004 to home and box D-038 to the centre of zone B at the same time.
{"mission_summary":"Deliver A-004 to home and D-038 to zone B in parallel","infeasible_reason":null,"contingency_rules":[],"steps":[
  {"step_key":"a004_pickup","primitive_type":"NAVIGATE_TO","target_node":"box_a_004","required_capability":"CARRY","affinity_group":"cargo_1","depends_on":[],"params":{}},
  {"step_key":"a004_load","primitive_type":"WAIT_FOR_LOAD","target_node":"box_a_004","required_capability":"CARRY","affinity_group":"cargo_1","depends_on":["a004_pickup"],"params":{"item":"box_a_004"}},
  {"step_key":"a004_trip","primitive_type":"NAVIGATE_TO","target_node":"home","required_capability":"CARRY","affinity_group":"cargo_1","depends_on":["a004_load"],"params":{}},
  {"step_key":"a004_unload","primitive_type":"WAIT_FOR_UNLOAD","target_node":"home","required_capability":"CARRY","affinity_group":"cargo_1","depends_on":["a004_trip"],"params":{"item":"box_a_004"}},
  {"step_key":"d038_pickup","primitive_type":"NAVIGATE_TO","target_node":"box_d_038","required_capability":"CARRY","affinity_group":"cargo_2","depends_on":[],"params":{}},
  {"step_key":"d038_load","primitive_type":"WAIT_FOR_LOAD","target_node":"box_d_038","required_capability":"CARRY","affinity_group":"cargo_2","depends_on":["d038_pickup"],"params":{"item":"box_d_038"}},
  {"step_key":"d038_trip","primitive_type":"NAVIGATE_TO","target_node":"zone_b","required_capability":"CARRY","affinity_group":"cargo_2","depends_on":["d038_load"],"params":{}},
  {"step_key":"d038_unload","primitive_type":"WAIT_FOR_UNLOAD","target_node":"zone_b","required_capability":"CARRY","affinity_group":"cargo_2","depends_on":["d038_trip"],"params":{"item":"box_d_038"}}
]}

Mission: Take box D-038 to the centre of zone B; it may be collected now, but a scout must check zone B before the loaded trip there.
{"mission_summary":"Scout zone B, deliver D-038 there after the check","infeasible_reason":null,"contingency_rules":[],"steps":[
  {"step_key":"scout_go","primitive_type":"NAVIGATE_TO","target_node":"zone_b","required_capability":"INSPECT","affinity_group":"scout","depends_on":[],"params":{}},
  {"step_key":"scout_check","primitive_type":"INSPECT_ZONE","target_node":"zone_b","required_capability":"INSPECT","affinity_group":"scout","depends_on":["scout_go"],"params":{}},
  {"step_key":"d038_pickup","primitive_type":"NAVIGATE_TO","target_node":"box_d_038","required_capability":"CARRY","affinity_group":"cargo_1","depends_on":[],"params":{}},
  {"step_key":"d038_load","primitive_type":"WAIT_FOR_LOAD","target_node":"box_d_038","required_capability":"CARRY","affinity_group":"cargo_1","depends_on":["d038_pickup"],"params":{"item":"box_d_038"}},
  {"step_key":"d038_trip","primitive_type":"NAVIGATE_TO","target_node":"zone_b","required_capability":"CARRY","affinity_group":"cargo_1","depends_on":["d038_load","scout_check"],"params":{}},
  {"step_key":"d038_unload","primitive_type":"WAIT_FOR_UNLOAD","target_node":"zone_b","required_capability":"CARRY","affinity_group":"cargo_1","depends_on":["d038_trip"],"params":{"item":"box_d_038"}}
]}"""
