# C7 Gazebo runs (phase G), 2026-12-11

Fleet: `tests/run_gazebo_l.sh` (fresh fleet per case and planner, husky1 parked in MAINTENANCE at jackal_drop_2),
ROBOT_CARGO=1 (real PICK / PLACE by pick.py), qwen2.5:7b-instruct on Ollama for LLM_COMPACT. Code at checkpoint
`c7-us3` plus the T014 Sim files. Folders: `gazebo/s6-s1/`, `gazebo/seq-1..3/` (fleet logs in `fleet-*.log`).

| Case | M0+ | LLM_COMPACT |
|---|---|---|
| L_S6_1 (swap, one carrier) | REJECTED by the new check: "Swapping A-037 and D-006 needs 2 robots that can carry them at once, or a free spot in between; only husky2 can now." Nothing dispatched. Verdict ok (SC-001) | REJECTED, nothing dispatched, but on its own wrong plan (C6 spot rule: "PLACE 'place_a037' puts box_a_037 on the spot of box_d_006 before box_d_006 is taken away"), before the new check is reached. Same as C6 T023 and as sim_mock (`t012-sim`) |
| L_S1_1 | COMPLETED: husky2 go, load, go, unload | COMPLETED: same |
| L_EASY_SEQUENTIAL ×3 | COMPLETED 3/3 | COMPLETED 3/3 |

## L_EASY_SEQUENTIAL (after the reboot, 15:44–17:06)

The NVIDIA driver failed at 15:27 (`NVRM: failed to allocate vmap() page descriptor table!`; `nvidia-smi` found no
GPU, every fleet container failed at start). The user rebooted; the GPU was back at 15:43.

First two runs (`gazebo/old-parking/seq-1`): M0+ ESCALATED, LLM TIMED_OUT. Both times husky2, carrying A-037 to
the dock, could not get past husky1: the test parked husky1 at jackal_drop_2 (-4.84, 8.95), in the y 9 aisle that
leads from the A block's west gap to the lane north to the dock. The planner found no path ("failed to generate
a valid path to (-1.84, 24.20)", 92 times in the LLM run). Two fixes:
- `tests/run_gazebo_l.sh` parks husky1 at packing_station_1 (9.0, 10.5), open floor off every route of these cases.
- US3 (plan D7a): the recovery now runs after any failed drive except a canceled one. In the M0+ run the failure
  came back as an invalidated path, then a timeout, both excluded before, so no recovery had run.
The L_S6_1 and L_S1_1 runs above used the old parking spot; husky2's routes there do not cross the y 9 aisle.

Then, three times per planner (`gazebo/seq-1-try2` (M0+; try 1 met a leftover fleet container), `seq-1` (LLM),
`seq-2`, `seq-3`): **6/6 COMPLETED**, husky2 and jackal1, real pick and put.

US3 in action (seq-3, M0+): jackal1 on its way to A-009 logged "Failed to make progress" at t=1797000703; 2 s
later its costmaps were cleared (the backend's recovery through the pick bridge), the supervisory step said RETRY;
the same again at t=1797000728; then the drive succeeded and the mission completed. That is C6 T023's failure
(jackal1 stalled near (-0.9, 1.3), three retries from the same spot, ESCALATE), now recovered. seq-1 (LLM) had one
abort with a recovery too (then a REPLAN, completed).

## US3 on the live fleet (T014)

`unstick.py` through the pick bridge: STARTED, then RECOVERED in about 10 s (both costmaps cleared). jackal1 at
shelf_box_a_009 was not inside the keep-out zone, so the escape move itself did not run there.
