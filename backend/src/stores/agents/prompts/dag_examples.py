"""Worked examples of the default planner prompt."""

DAG_EXAMPLES = """Mission: Carry box B-003 to the open floor near the start.
{"mission_summary":"Transport box B-003 to the open floor","infeasible_reason":null,"contingency_rules":[],"steps":[
  {"step_key":"pickup","primitive_type":"NAVIGATE_TO","target_node":"box_b_003","required_capability":"CARRY","affinity_group":"cargo","depends_on":[],"params":{}},
  {"step_key":"load","primitive_type":"WAIT_FOR_LOAD","target_node":"box_b_003","required_capability":"CARRY","affinity_group":"cargo","depends_on":["pickup"],"params":{"item":"box_b_003"}},
  {"step_key":"deliver","primitive_type":"NAVIGATE_TO","target_node":"home","required_capability":"CARRY","affinity_group":"cargo","depends_on":["load"],"params":{}},
  {"step_key":"unload","primitive_type":"WAIT_FOR_UNLOAD","target_node":"home","required_capability":"CARRY","affinity_group":"cargo","depends_on":["deliver"],"params":{"item":"box_b_003"}}
]}

Mission: Scout the centre of zone D while picking up box C-003, then deliver there after inspection.
{"mission_summary":"Scout zone D and deliver box C-003","infeasible_reason":null,"contingency_rules":[],"steps":[
  {"step_key":"scout","primitive_type":"NAVIGATE_TO","target_node":"zone_d","required_capability":"INSPECT","affinity_group":"scout","depends_on":[],"params":{}},
  {"step_key":"inspect","primitive_type":"INSPECT_ZONE","target_node":"zone_d","required_capability":"INSPECT","affinity_group":"scout","depends_on":["scout"],"params":{}},
  {"step_key":"pickup","primitive_type":"NAVIGATE_TO","target_node":"box_c_003","required_capability":"CARRY","affinity_group":"cargo","depends_on":[],"params":{}},
  {"step_key":"load","primitive_type":"WAIT_FOR_LOAD","target_node":"box_c_003","required_capability":"CARRY","affinity_group":"cargo","depends_on":["pickup"],"params":{"item":"box_c_003"}},
  {"step_key":"deliver","primitive_type":"NAVIGATE_TO","target_node":"zone_d","required_capability":"CARRY","affinity_group":"cargo","depends_on":["inspect","load"],"params":{}},
  {"step_key":"unload","primitive_type":"WAIT_FOR_UNLOAD","target_node":"zone_d","required_capability":"CARRY","affinity_group":"cargo","depends_on":["deliver"],"params":{"item":"box_c_003"}}
]}"""
