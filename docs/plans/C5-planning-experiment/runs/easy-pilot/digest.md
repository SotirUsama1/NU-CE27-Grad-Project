
## CONTROL_PARALLEL · EASY_SIMPLE → COMPLETED
- attempt 1: 0.0 s, tokens in 0 / out 0
  - shape: inspections at []; group dock_cargo [TRANSPORT_HEAVY] boxes ['box_a_037'] -> ['dock']; waits on inspection: none
  - candidate:
```
  dock_pickup NAVIGATE_TO box_a_037 group=dock_cargo cap=TRANSPORT_HEAVY <- []
  dock_load WAIT_FOR_LOAD box_a_037 group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_pickup'] item=box_a_037
  dock_trip NAVIGATE_TO dock group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_load']
  dock_unload WAIT_FOR_UNLOAD dock group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_trip'] item=box_a_037
```
  - accepted: (no errors)
- **plan_first**: ok=True first_failed=None notes={}
- **plan_accepted**: ok=True first_failed=None notes={}
- **runtime**: ok=True first_failed=None notes={}
- assignment: {'box_a_037': ['husky1']}
- task windows (s from first claim):
  - 813e4aad-6ce0-42f6-a39b-b53b4228ae6a dock_pickup NAVIGATE_TO box_a_037 group=dock_cargo robot=husky1 COMPLETED [0.0, 0.167205] deps=[]
  - 4b685837-2bdf-4c08-9140-b75b81cf44a3 dock_load WAIT_FOR_LOAD box_a_037 group=dock_cargo robot=husky1 COMPLETED [0.220353, 0.309118] deps=['dock_pickup']
  - e8c48a67-8d03-40f0-8b0e-f9bb2928f289 dock_trip NAVIGATE_TO dock group=dock_cargo robot=husky1 COMPLETED [0.460634, 0.617029] deps=['dock_load']
  - dbc5fdc8-84f8-4c41-aab9-0f3a5fff81df dock_unload WAIT_FOR_UNLOAD dock group=dock_cargo robot=husky1 COMPLETED [0.687557, 0.797531] deps=['dock_trip']

## CONTROL_PARALLEL · EASY_PARALLEL → COMPLETED
- attempt 1: 0.0 s, tokens in 0 / out 0
  - shape: inspections at ['dock']; group scout [INSPECT] boxes [] -> []; waits on inspection: none | group truck_cargo [TRANSPORT_HEAVY] boxes ['box_d_006'] -> ['truck']; waits on inspection: none | group dock_cargo [TRANSPORT_HEAVY] boxes ['box_a_037'] -> ['dock']; waits on inspection: ['dock_trip', 'dock_unload']
  - candidate:
```
  scout_go NAVIGATE_TO dock group=scout cap=INSPECT <- []
  scout_inspect INSPECT_ZONE dock group=scout cap=INSPECT <- ['scout_go']
  truck_pickup NAVIGATE_TO box_d_006 group=truck_cargo cap=TRANSPORT_HEAVY <- []
  truck_load WAIT_FOR_LOAD box_d_006 group=truck_cargo cap=TRANSPORT_HEAVY <- ['truck_pickup'] item=box_d_006
  truck_trip NAVIGATE_TO truck group=truck_cargo cap=TRANSPORT_HEAVY <- ['truck_load']
  truck_unload WAIT_FOR_UNLOAD truck group=truck_cargo cap=TRANSPORT_HEAVY <- ['truck_trip'] item=box_d_006
  dock_pickup NAVIGATE_TO box_a_037 group=dock_cargo cap=TRANSPORT_HEAVY <- []
  dock_load WAIT_FOR_LOAD box_a_037 group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_pickup'] item=box_a_037
  dock_trip NAVIGATE_TO dock group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_load', 'scout_inspect']
  dock_unload WAIT_FOR_UNLOAD dock group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_trip'] item=box_a_037
```
  - accepted: (no errors)
- **plan_first**: ok=True first_failed=None notes={}
- **plan_accepted**: ok=True first_failed=None notes={}
- **runtime**: ok=True first_failed=None notes={}
- assignment: {'box_a_037': ['husky2'], 'box_d_006': ['husky1'], 'inspection': ['jackal1']}
- three-way overlap 0.0 s on []; peak robots 2; makespan 4.499 s
- task windows (s from first claim):
  - 0a33e19d-eb5f-46cf-a3b9-886a5292d71e truck_pickup NAVIGATE_TO box_d_006 group=truck_cargo robot=husky1 COMPLETED [0.0, 0.495868] deps=[]
  - 22080fdb-ee97-49a1-a156-b41910b39403 dock_pickup NAVIGATE_TO box_a_037 group=dock_cargo robot=husky2 COMPLETED [0.244851, 0.78551] deps=[]
  - 37f68b67-68c7-4256-9ca4-69a65be978e3 scout_go NAVIGATE_TO dock group=scout robot=jackal1 COMPLETED [0.604521, 1.365273] deps=[]
  - 13b55cef-d89c-4daf-a2d4-896648379319 truck_load WAIT_FOR_LOAD box_d_006 group=truck_cargo robot=husky1 COMPLETED [0.923054, 1.672493] deps=['truck_pickup']
  - 3edd17de-4f8e-4e45-ac16-dfd286e925d6 dock_load WAIT_FOR_LOAD box_a_037 group=dock_cargo robot=husky2 COMPLETED [1.646627, 2.907781] deps=['dock_pickup']
  - 02372382-ad5a-4b81-964a-2983249ca9c0 scout_inspect INSPECT_ZONE dock group=scout robot=jackal1 COMPLETED [2.893457, 3.579424] deps=['scout_go']
  - dacdc032-e307-4d4b-b5c6-396319b8adfa truck_trip NAVIGATE_TO truck group=truck_cargo robot=husky1 COMPLETED [3.607225, 3.989808] deps=['truck_load']
  - 16a3b972-0b0f-4e99-abe0-a202456fd337 dock_trip NAVIGATE_TO dock group=dock_cargo robot=husky2 COMPLETED [3.887503, 4.161065] deps=['dock_load', 'scout_inspect']
  - bebaa6f1-9f42-45af-8159-4d6a37de42e3 truck_unload WAIT_FOR_UNLOAD truck group=truck_cargo robot=husky1 COMPLETED [4.151411, 4.320533] deps=['truck_trip']
  - 2e4a7cd9-7cb2-4ced-bf66-25f9493f54df dock_unload WAIT_FOR_UNLOAD dock group=dock_cargo robot=husky2 COMPLETED [4.29828, 4.499014] deps=['dock_trip']

## CONTROL_PARALLEL · EASY_SWAP → COMPLETED
- attempt 1: 0.0 s, tokens in 0 / out 0
  - shape: inspections at ['truck']; group scout [INSPECT] boxes [] -> []; waits on inspection: none | group truck_cargo [TRANSPORT_HEAVY] boxes ['box_d_006'] -> ['truck']; waits on inspection: ['truck_trip', 'truck_unload'] | group dock_cargo [TRANSPORT_HEAVY] boxes ['box_a_037'] -> ['dock']; waits on inspection: none
  - candidate:
```
  scout_go NAVIGATE_TO truck group=scout cap=INSPECT <- []
  scout_inspect INSPECT_ZONE truck group=scout cap=INSPECT <- ['scout_go']
  truck_pickup NAVIGATE_TO box_d_006 group=truck_cargo cap=TRANSPORT_HEAVY <- []
  truck_load WAIT_FOR_LOAD box_d_006 group=truck_cargo cap=TRANSPORT_HEAVY <- ['truck_pickup'] item=box_d_006
  truck_trip NAVIGATE_TO truck group=truck_cargo cap=TRANSPORT_HEAVY <- ['truck_load', 'scout_inspect']
  truck_unload WAIT_FOR_UNLOAD truck group=truck_cargo cap=TRANSPORT_HEAVY <- ['truck_trip'] item=box_d_006
  dock_pickup NAVIGATE_TO box_a_037 group=dock_cargo cap=TRANSPORT_HEAVY <- []
  dock_load WAIT_FOR_LOAD box_a_037 group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_pickup'] item=box_a_037
  dock_trip NAVIGATE_TO dock group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_load']
  dock_unload WAIT_FOR_UNLOAD dock group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_trip'] item=box_a_037
```
  - accepted: (no errors)
- **plan_first**: ok=True first_failed=None notes={}
- **plan_accepted**: ok=True first_failed=None notes={}
- **runtime**: ok=True first_failed=None notes={}
- assignment: {'box_a_037': ['husky2'], 'box_d_006': ['husky1'], 'inspection': ['jackal1']}
- three-way overlap 0.027 s on [('jackal1', 'scout_go'), ('husky1', 'truck_pickup'), ('husky2', 'dock_pickup')]; peak robots 3; makespan 2.3251 s
- task windows (s from first claim):
  - 60336d1e-11bb-4808-905b-d23fa5ea3628 truck_pickup NAVIGATE_TO box_d_006 group=truck_cargo robot=husky1 COMPLETED [0.0, 0.65225] deps=[]
  - f07e2f42-3381-4a9b-adfd-66a074748b1f dock_pickup NAVIGATE_TO box_a_037 group=dock_cargo robot=husky2 COMPLETED [0.14349, 0.739192] deps=[]
  - d1e21f94-9122-4dcc-9a20-74c12abf4729 scout_go NAVIGATE_TO truck group=scout robot=jackal1 COMPLETED [0.625271, 0.911224] deps=[]
  - aa26856b-2e8f-4720-8ad5-dd475857d193 truck_load WAIT_FOR_LOAD box_d_006 group=truck_cargo robot=husky1 COMPLETED [0.845832, 1.03153] deps=['truck_pickup']
  - 6e6fd6e1-3d57-4072-9b8d-dad7a35e79a9 dock_load WAIT_FOR_LOAD box_a_037 group=dock_cargo robot=husky2 COMPLETED [1.008518, 1.206653] deps=['dock_pickup']
  - ffb5058b-a591-4cd0-9698-6542e3108ea4 scout_inspect INSPECT_ZONE truck group=scout robot=jackal1 COMPLETED [1.184291, 1.633774] deps=['scout_go']
  - d4c194b4-eb01-40a2-b7ce-c15bd7a7885e dock_trip NAVIGATE_TO dock group=dock_cargo robot=husky2 COMPLETED [1.658578, 1.926624] deps=['dock_load']
  - 3c6c6606-ca0f-4f97-b4aa-5e5f61dd5d03 truck_trip NAVIGATE_TO truck group=truck_cargo robot=husky1 COMPLETED [1.828565, 2.105802] deps=['truck_load', 'scout_inspect']
  - 8b9d0825-e582-48da-897c-07439df6b390 dock_unload WAIT_FOR_UNLOAD dock group=dock_cargo robot=husky2 COMPLETED [2.053519, 2.235998] deps=['dock_trip']
  - 09c8dc94-0a1e-4f29-8a42-3e8386cb44aa truck_unload WAIT_FOR_UNLOAD truck group=truck_cargo robot=husky1 COMPLETED [2.21814, 2.325136] deps=['truck_trip']

## CONTROL_PARALLEL · EASY_SEQUENTIAL → COMPLETED
- attempt 1: 0.0 s, tokens in 0 / out 0
  - shape: inspections at ['box_a_009']; group scout [INSPECT] boxes [] -> []; waits on inspection: none | group dock_cargo [TRANSPORT_HEAVY] boxes ['box_a_037'] -> ['dock']; waits on inspection: ['dock_pickup', 'dock_load', 'dock_trip', 'dock_unload']
  - candidate:
```
  scout_go NAVIGATE_TO box_a_009 group=scout cap=INSPECT <- []
  scout_inspect INSPECT_ZONE box_a_009 group=scout cap=INSPECT <- ['scout_go']
  dock_pickup NAVIGATE_TO box_a_037 group=dock_cargo cap=TRANSPORT_HEAVY <- ['scout_inspect']
  dock_load WAIT_FOR_LOAD box_a_037 group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_pickup'] item=box_a_037
  dock_trip NAVIGATE_TO dock group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_load']
  dock_unload WAIT_FOR_UNLOAD dock group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_trip'] item=box_a_037
```
  - accepted: (no errors)
- **plan_first**: ok=True first_failed=None notes={}
- **plan_accepted**: ok=True first_failed=None notes={}
- **runtime**: ok=True first_failed=None notes={}
- assignment: {'box_a_037': ['husky1']}
- sequence evidence: ```{"inspection": {"task_id": "cb7226f4-e43e-49ac-b155-3cb8bb540ab4", "step_key": "scout_inspect", "robot": "jackal1", "result": "CLEAR", "completed_at": "2026-12-09T14:41:52.631460+00:00"}, "first_cargo_task": {"task_id": "38c2ce10-efbe-4929-83ca-274f683d7904", "step_key": "dock_pickup", "primitive": "NAVIGATE_TO", "target_node": "box_a_037", "robot": "husky1", "claimed_at": "2026-12-09T14:41:52.695588+00:00"}, "first_is_pickup_navigation": true, "stored_dependency_path": true, "pickup_after_inspection": true, "different_robots": true, "gap_s": 0.0641}```
- task windows (s from first claim):
  - 01beec7d-6570-4fb6-b72b-0f46ed8b0da6 scout_go NAVIGATE_TO box_a_009 group=scout robot=jackal1 COMPLETED [0.0, 0.205979] deps=[]
  - cb7226f4-e43e-49ac-b155-3cb8bb540ab4 scout_inspect INSPECT_ZONE box_a_009 group=scout robot=jackal1 COMPLETED [0.364919, 0.465226] deps=['scout_go']
  - 38c2ce10-efbe-4929-83ca-274f683d7904 dock_pickup NAVIGATE_TO box_a_037 group=dock_cargo robot=husky1 COMPLETED [0.529354, 1.164282] deps=['scout_inspect']
  - 8af038c9-4075-488a-bf65-359cde426019 dock_load WAIT_FOR_LOAD box_a_037 group=dock_cargo robot=husky1 COMPLETED [1.281415, 1.478251] deps=['dock_pickup']
  - ee159ddb-0bb7-442d-b4c2-c710186337da dock_trip NAVIGATE_TO dock group=dock_cargo robot=husky1 COMPLETED [1.547477, 1.749336] deps=['dock_load']
  - 0b6f1945-1fe1-4cb8-8d19-d0553fc278e1 dock_unload WAIT_FOR_UNLOAD dock group=dock_cargo robot=husky1 COMPLETED [1.811707, 1.902957] deps=['dock_trip']

## CONTROL_SEQUENTIAL · EASY_PARALLEL → COMPLETED
- attempt 1: 0.0 s, tokens in 0 / out 0
  - shape: inspections at ['dock']; group scout [INSPECT] boxes [] -> []; waits on inspection: none | group truck_cargo [TRANSPORT_HEAVY] boxes ['box_d_006'] -> ['truck']; waits on inspection: ['truck_pickup', 'truck_load', 'truck_trip', 'truck_unload'] | group dock_cargo [TRANSPORT_HEAVY] boxes ['box_a_037'] -> ['dock']; waits on inspection: ['dock_pickup', 'dock_load', 'dock_trip', 'dock_unload']
  - candidate:
```
  scout_go NAVIGATE_TO dock group=scout cap=INSPECT <- []
  scout_inspect INSPECT_ZONE dock group=scout cap=INSPECT <- ['scout_go']
  truck_pickup NAVIGATE_TO box_d_006 group=truck_cargo cap=TRANSPORT_HEAVY <- ['scout_inspect']
  truck_load WAIT_FOR_LOAD box_d_006 group=truck_cargo cap=TRANSPORT_HEAVY <- ['truck_pickup'] item=box_d_006
  truck_trip NAVIGATE_TO truck group=truck_cargo cap=TRANSPORT_HEAVY <- ['truck_load']
  truck_unload WAIT_FOR_UNLOAD truck group=truck_cargo cap=TRANSPORT_HEAVY <- ['truck_trip'] item=box_d_006
  dock_pickup NAVIGATE_TO box_a_037 group=dock_cargo cap=TRANSPORT_HEAVY <- ['truck_unload']
  dock_load WAIT_FOR_LOAD box_a_037 group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_pickup'] item=box_a_037
  dock_trip NAVIGATE_TO dock group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_load', 'scout_inspect']
  dock_unload WAIT_FOR_UNLOAD dock group=dock_cargo cap=TRANSPORT_HEAVY <- ['dock_trip'] item=box_a_037
```
  - accepted: (no errors)
- **plan_first**: ok=False first_failed=pickup_not_gated notes={"pickup_not_gated": "pickup or load waits for the inspection", "other_shipment_not_gated": "the inspection is attached to the other shipment", "branches_independent": "the cargo chains are ordered against each other"}
- **plan_accepted**: ok=False first_failed=pickup_not_gated notes={"pickup_not_gated": "pickup or load waits for the inspection", "other_shipment_not_gated": "the inspection is attached to the other shipment", "branches_independent": "the cargo chains are ordered against each other"}
- **runtime**: ok=True first_failed=None notes={}
- assignment: {'box_a_037': ['husky2'], 'box_d_006': ['husky1'], 'inspection': ['jackal1']}
- three-way overlap 0.0 s on []; peak robots 1; makespan 2.609 s
- task windows (s from first claim):
  - 0d813514-2253-46a2-8af6-371b4558f775 scout_go NAVIGATE_TO dock group=scout robot=jackal1 COMPLETED [0.0, 0.198002] deps=[]
  - 22b3811c-3c3b-4215-adfa-7b9ca137b06b scout_inspect INSPECT_ZONE dock group=scout robot=jackal1 COMPLETED [0.258951, 0.302624] deps=['scout_go']
  - bdca5f44-3105-4f88-9f48-3e5aaca6c042 truck_pickup NAVIGATE_TO box_d_006 group=truck_cargo robot=husky1 COMPLETED [0.328465, 0.482275] deps=['scout_inspect']
  - 95811c2b-d60a-4c5a-a3f4-bba2475e1f49 truck_load WAIT_FOR_LOAD box_d_006 group=truck_cargo robot=husky1 COMPLETED [0.519731, 0.612614] deps=['truck_pickup']
  - e573c4b5-6570-4f4d-88b1-dc8aedbac387 truck_trip NAVIGATE_TO truck group=truck_cargo robot=husky1 COMPLETED [0.675328, 0.800193] deps=['truck_load']
  - 7c327506-25f8-423d-b75f-b01051a2e71f truck_unload WAIT_FOR_UNLOAD truck group=truck_cargo robot=husky1 COMPLETED [0.860189, 0.968215] deps=['truck_trip']
  - fabc6ee0-15f1-4f84-8765-2a6a8a0f67c9 dock_pickup NAVIGATE_TO box_a_037 group=dock_cargo robot=husky2 COMPLETED [0.997125, 1.112376] deps=['truck_unload']
  - d84ea462-f9a2-4c8f-b5f3-c1ec6d32de42 dock_load WAIT_FOR_LOAD box_a_037 group=dock_cargo robot=husky2 COMPLETED [1.182065, 1.298215] deps=['dock_pickup']
  - d466fee4-0dd3-4591-8690-ccc647fcbc7a dock_trip NAVIGATE_TO dock group=dock_cargo robot=husky2 COMPLETED [2.137775, 2.493023] deps=['dock_load', 'scout_inspect']
  - e37402d6-9f7a-4eb7-ad55-4b13347f98d7 dock_unload WAIT_FOR_UNLOAD dock group=dock_cargo robot=husky2 COMPLETED [2.526968, 2.609035] deps=['dock_trip']

## M0_RULE_BASED · EASY_SIMPLE → COMPLETED
- **plan_first**: ok=False first_failed=first_response_none notes={}
- **plan_accepted**: ok=True first_failed=None notes={}
- **runtime**: ok=True first_failed=None notes={}
- assignment: {'box_a_037': ['husky1']}
- task windows (s from first claim):
  - 0ed6a2f9-4736-41ac-b3dc-4437904487ea 1 NAVIGATE_TO box_a_037 group=None robot=husky1 COMPLETED [0.0, 0.661324] deps=[]
  - bea82fe3-6a20-42fa-8077-da47daf52c8b 2 WAIT_FOR_LOAD box_a_037 group=None robot=husky1 COMPLETED [1.082862, 1.538943] deps=[]
  - bf13da3d-a2ff-41a0-a30b-aa5fba22d32b 3 NAVIGATE_TO dock group=None robot=husky1 COMPLETED [1.986832, 2.692937] deps=[]
  - 86bfe8ab-4028-4038-ac0a-d91cdc5d1650 4 WAIT_FOR_UNLOAD dock group=None robot=husky1 COMPLETED [3.315723, 3.772597] deps=[]
  - fb1c04ec-88aa-4f25-9b91-27150b6f4b55 5 REPORT_STATUS dock group=None robot=husky1 COMPLETED [3.83424, 3.866655] deps=[]

## M2_CYBERSCAPE_FULL · EASY_SIMPLE → COMPLETED
- attempt 1: 117.0 s, tokens in 3759 / out 424
  - shape: inspections at []; group cargo_1 [TRANSPORT_HEAVY] boxes ['box_a_037'] -> ['dock']; waits on inspection: none
  - candidate:
```
  a037_pickup NAVIGATE_TO box_a_037 group=cargo_1 cap=TRANSPORT_HEAVY <- []
  a037_load WAIT_FOR_LOAD box_a_037 group=cargo_1 cap=TRANSPORT_HEAVY <- ['a037_pickup'] item=box_a_037
  a037_trip NAVIGATE_TO dock group=cargo_1 cap=TRANSPORT_HEAVY <- ['a037_load']
  a037_unload WAIT_FOR_UNLOAD dock group=cargo_1 cap=TRANSPORT_HEAVY <- ['a037_trip'] item=box_a_037
```
  - accepted: (no errors)
- **plan_first**: ok=True first_failed=None notes={}
- **plan_accepted**: ok=True first_failed=None notes={}
- **runtime**: ok=True first_failed=None notes={}
- assignment: {'box_a_037': ['husky1']}
- task windows (s from first claim):
  - 24882ccc-f0c1-4ffa-89fa-90bca7da30bb a037_pickup NAVIGATE_TO box_a_037 group=cargo_1 robot=husky1 COMPLETED [0.0, 0.147073] deps=[]
  - 5a1a27e2-fb0a-436e-bd9e-fd7d03de94d4 a037_load WAIT_FOR_LOAD box_a_037 group=cargo_1 robot=husky1 COMPLETED [0.214107, 0.308908] deps=['a037_pickup']
  - dcbd8f3b-d7ab-46f6-aec9-764c7f45b6ea a037_trip NAVIGATE_TO dock group=cargo_1 robot=husky1 COMPLETED [0.382558, 0.506855] deps=['a037_load']
  - 9a7411a5-4cc8-40ec-8aaa-5ecdd845286c a037_unload WAIT_FOR_UNLOAD dock group=cargo_1 robot=husky1 COMPLETED [0.585931, 0.680961] deps=['a037_trip']

## M2_CYBERSCAPE_FULL · EASY_PARALLEL → REJECTED
- attempt 1: **TimeoutError** (TIMEOUT)
- attempt 2: **TimeoutError** (TIMEOUT)
- attempt 3: **TimeoutError** (TIMEOUT)
- **plan_first**: ok=False first_failed=first_response_timeout notes={}
- **plan_accepted**: ok=False first_failed=rejected notes={}
- **runtime**: ok=False first_failed=mission_completed notes={"delivered:box_a_037->dock": "0 load steps of box_a_037", "delivered:box_d_006->truck": "0 load steps of box_d_006", "eligible_robot:box_a_037": "robots [], allowed ['husky1', 'husky2']", "eligible_robot:box_d_006": "robots [], allowed ['husky1', 'husky2']"}
- assignment: {'inspection': ['None']}
- three-way overlap: **not measured** (nothing ran)
- no task rows stored, no claims

## M2_CYBERSCAPE_FULL · EASY_SWAP → REJECTED
- attempt 1: **TimeoutError** (TIMEOUT)
- attempt 2: **TimeoutError** (TIMEOUT)
- attempt 3: **TimeoutError** (TIMEOUT)
- **plan_first**: ok=False first_failed=first_response_timeout notes={}
- **plan_accepted**: ok=False first_failed=rejected notes={}
- **runtime**: ok=False first_failed=mission_completed notes={"delivered:box_a_037->dock": "0 load steps of box_a_037", "delivered:box_d_006->truck": "0 load steps of box_d_006", "eligible_robot:box_a_037": "robots [], allowed ['husky1', 'husky2']", "eligible_robot:box_d_006": "robots [], allowed ['husky1', 'husky2']"}
- assignment: {'inspection': ['None']}
- three-way overlap: **not measured** (nothing ran)
- no task rows stored, no claims

## M2_CYBERSCAPE_FULL · EASY_SEQUENTIAL → REJECTED
- attempt 1: **TimeoutError** (TIMEOUT)
- attempt 2: 110.7 s, tokens in 3919 / out 476
  - shape: inspections at ['box_a_009']; group inspect_a009 [INSPECT] boxes [] -> []; waits on inspection: none | group cargo_a037 [TRANSPORT_HEAVY] boxes ['box_a_037'] -> ['dock']; waits on inspection: ['transport_a037', 'a037_load', 'a037_trip', 'a037_unload']
  - candidate:
```
  inspect_a009 INSPECT_ZONE box_a_009 group=inspect_a009 cap=INSPECT <- []
  transport_a037 NAVIGATE_TO box_a_037 group=cargo_a037 cap=TRANSPORT_HEAVY <- ['inspect_a009']
  a037_load WAIT_FOR_LOAD box_a_037 group=cargo_a037 cap=TRANSPORT_HEAVY <- ['transport_a037'] item=box_a_037
  a037_trip NAVIGATE_TO dock group=cargo_a037 cap=TRANSPORT_HEAVY <- ['a037_load']
  a037_unload WAIT_FOR_UNLOAD dock group=cargo_a037 cap=TRANSPORT_HEAVY <- ['a037_trip'] item=box_a_037
```
  - validator: Step 'inspect_a009' (INSPECT_ZONE) must follow NAVIGATE_TO 'box_a_009' with INSPECT in the same affinity_group.
- attempt 3: **TimeoutError** (TIMEOUT)
- **plan_first**: ok=False first_failed=first_response_timeout notes={}
- **plan_accepted**: ok=False first_failed=rejected notes={}
- **runtime**: ok=False first_failed=mission_completed notes={"delivered:box_a_037->dock": "0 load steps of box_a_037", "eligible_robot:box_a_037": "robots [], allowed ['husky1', 'husky2']"}
- no task rows stored, no claims
