"""The claim query's robot predicate (moved out of TaskModel, C7 T003)."""

# Whether robot ``r`` may run task ``t``: the claim query's robot predicate, one rule with the validator's
# ``robot_meets_requirements`` (regression_tests/test_box_requirements.py checks they agree). A shelf key binds
# a robot only when its specs state that limit (generic profiles do not); a malformed limit fails closed.
ROBOT_ELIGIBLE_SQL = """
    (t.required_capability IS NULL OR r.capabilities ? t.required_capability)
    AND (t.primitive_type <> 'INSPECT_ZONE' OR r.capabilities ? 'INSPECT')
    AND (NOT COALESCE(t.params ? 'required_capabilities', false)
         OR (jsonb_typeof(t.params->'required_capabilities') = 'array'
             AND r.capabilities @> (t.params->'required_capabilities')))
    AND (NOT COALESCE(t.params ? 'min_payload_kg', false)
         OR CASE WHEN jsonb_typeof(t.params->'min_payload_kg') = 'number'
              THEN (t.params->>'min_payload_kg')::numeric >= 0 AND
                   COALESCE(
                       CASE WHEN jsonb_typeof(r.specs->'max_payload_kg') = 'number'
                            THEN (r.specs->>'max_payload_kg')::numeric END, 0
                   ) >= (t.params->>'min_payload_kg')::numeric
              ELSE false END)
    AND (NOT COALESCE(t.params ? 'required_shape', false)
         OR (jsonb_typeof(t.params->'required_shape') = 'string'
             AND jsonb_typeof(r.specs->'supported_shapes') = 'array'
             AND (r.specs->'supported_shapes') ? (t.params->>'required_shape')))
    AND (NOT COALESCE(t.params ? 'required_shelf_levels', false)
         OR NOT COALESCE(r.specs ? 'shelf_levels', false)
         OR (jsonb_typeof(t.params->'required_shelf_levels') = 'array'
             AND jsonb_typeof(r.specs->'shelf_levels') = 'array'
             AND (r.specs->'shelf_levels') @> (t.params->'required_shelf_levels')))
    AND (NOT COALESCE(t.params ? 'shelf_box_depth_m', false)
         OR NOT COALESCE(r.specs ? 'max_shelf_box_m', false)
         OR (jsonb_typeof(t.params->'shelf_box_depth_m') = 'number'
             AND jsonb_typeof(r.specs->'max_shelf_box_m'->'depth') = 'number'
             AND (r.specs->'max_shelf_box_m'->>'depth')::numeric
                 >= (t.params->>'shelf_box_depth_m')::numeric))
    AND (NOT COALESCE(t.params ? 'shelf_box_width_m', false)
         OR NOT COALESCE(r.specs ? 'max_shelf_box_m', false)
         OR (jsonb_typeof(t.params->'shelf_box_width_m') = 'number'
             AND jsonb_typeof(r.specs->'max_shelf_box_m'->'width') = 'number'
             AND (r.specs->'max_shelf_box_m'->>'width')::numeric
                 >= (t.params->>'shelf_box_width_m')::numeric))
"""
