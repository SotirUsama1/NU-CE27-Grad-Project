# Robot & Demo Arm Capabilities

This document summarizes each warehouse robot, its arm configuration in the current fleet demo (`Sim/gzScripts/runFleetConveyorDemo.sh`), and the manipulation capabilities implemented in `Sim/ros_ws/src/warehouse_gripper/scripts/pick.py` and `Sim/ros_ws/src/warehouse_gripper/urdf/suction_gripper.xacro`.

---

## 1. Current Fleet Demo Lineup

In `Sim/gzScripts/runFleetConveyorDemo.sh`, three mobile manipulators operate in parallel in Zone A, picking boxes from racks and delivering them to the shipping dock conveyor (`dock_conveyor`, belt top `z = 0.63 m`, rails `z = 0.73 m`):

| Namespace | Mobile Base | Demo Arm | Suction Gripper | Demo Mission |
| :--- | :--- | :--- | :--- | :--- |
| `husky1` | Clearpath Husky | **UR10e** | Large plate (`30 × 40 cm`, 12 cups) | Pick `box_C_104` (8 kg, mid/top shelf) → `conveyor_west` |
| `mir1` | MiR-250 | **UR10e** | Large plate (`30 × 40 cm`, 12 cups) | Pick `box_C_086` (8 kg, mid/top shelf) → `conveyor_east` |
| `jackal1` | Clearpath Jackal | **UR3e** | Small plate (`30 × 18 cm`, 6 cups) | Pick `box_A_117` (2 kg, bottom shelf) → `conveyor_south` |

---

## 2. Per-Robot Specifications & Capabilities

### Clearpath Husky (`warehouse_husky`)
- **Demo arm:** `ur10e` (launch supports `none`, `ur3e`, `ur5e`, `ur10e` on the top plate)
- **Footprint (half-length × half-width):** `0.50 m × 0.345 m` (`1.00 m × 0.69 m` total)
- **Supported arm payload (with UR10e):** up to **10.0 kg** (handles heavy 8 kg `box_C` cartons)
- **Gripper (with UR10e):** Large vacuum plate (`30 × 40 cm`, 12 bellows cups)
- **Reachable rack shelf levels (with UR10e):** Levels **2, 3, and 4** (`z = 0.55 m`, `1.00 m`, `1.45 m`)
- **Carry modes:** Over-robot carry (box suspended inside footprint, bottom `8 cm` above lidar) or behind-robot carry (`0.08 m` behind rear, `0.08 m` off floor)
- **Conveyor placement:** Supported (`--place --on-conveyor`, tested on `conveyor_west`)
- **Rack maneuvering parameters:**
  - Turn room from rack face: `1.20 m`
  - Stopping gap tolerance: `±0.03 m`
  - Minimum creep speed at rack: `0.035 m/s`
  - On-the-spot rotation speed: `0.4 – 0.8 rad/s`

### MiR-250 (`warehouse_mir`)
- **Demo arm:** `ur10e` (launch supports `none`, `ur3e`, `ur5e`, `ur10e` on the top deck)
- **Footprint (half-length × half-width):** `0.40 m × 0.29 m` (`0.80 m × 0.58 m` total)
- **Supported arm payload (with UR10e):** up to **10.0 kg** (handles heavy 8 kg `box_C` cartons)
- **Gripper (with UR10e):** Large vacuum plate (`30 × 40 cm`, 12 bellows cups)
- **Reachable rack shelf levels (with UR10e):** Levels **2, 3, and 4** (`z = 0.55 m`, `1.00 m`, `1.45 m`)
- **Carry modes:** Over-robot carry (inside footprint, `8 cm` above lidar) or behind-robot carry
- **Conveyor placement:** Supported (`--place --on-conveyor`, tested on `conveyor_east`)
- **Rack maneuvering parameters:**
  - Turn room from rack face: `1.05 m`
  - Stopping gap tolerance: `±0.05 m`
  - Minimum creep speed at rack: `0.10 m/s`
  - On-the-spot rotation speed: `0.5 – 1.0 rad/s`

### Clearpath Jackal (`warehouse_jackal`)
- **Demo arm:** `ur3e` (launch supports `none` or `ur3e` on the rear mount)
- **Footprint (half-length × half-width):** `0.26 m × 0.22 m` (`0.52 m × 0.44 m` total)
- **Supported arm payload (with UR3e):** up to **3.0 kg** (handles light 2 kg `box_A` cartons; heavier boxes are refused with `TOO_HEAVY`)
- **Gripper (with UR3e):** Small vacuum plate (`30 × 18 cm`, 6 bellows cups)
- **Reachable rack shelf levels (with UR3e):** Level **1** (`z = 0.10 m`, bottom shelf)
- **Carry mode:** Behind-robot carry only (`0.08 m` behind rear, `0.08 m` off floor — arm is too short for over-robot carry)
- **Conveyor placement:** Supported (`--place --on-conveyor`, tested on `conveyor_south`)
- **Rack maneuvering parameters:**
  - Turn room from rack face: `0.85 m`
  - Stopping gap tolerance: `±0.05 m`
  - Minimum creep speed at rack: `0.06 m/s`
  - On-the-spot rotation speed: `0.8 – 1.5 rad/s`

---

## 3. Arm Capabilities Comparison (`pick.py`)

`pick.py` automatically detects the mounted arm from the URDF upper-arm length and applies the corresponding limits and kinematics:

| Capability | UR10e | UR5e *(supported, not in current 3-robot demo)* | UR3e |
| :--- | :--- | :--- | :--- |
| **Max Payload** | `10.0 kg` | `5.0 kg` | `3.0 kg` |
| **Upper-Arm Length** | `0.6127 m` | `0.4250 m` | `0.24355 m` |
| **Suction Plate** | Large (`30 × 40 cm`, 12 cups) | Small (`30 × 18 cm`, 6 cups) | Small (`30 × 18 cm`, 6 cups) |
| **Reachable Rack Shelf Levels** | Levels `2, 3, 4` (`0.55, 1.00, 1.45 m`) | Level `2` (`0.55 m`) | Level `1` (`0.10 m`) |
| **Shelf Pick Standoff (rear to rack)** | `0.34 m` | `0.30 m` | `0.40 m` |
| **Shelf Place Standoff (rear to rack)** | `0.44 m` | `0.30 m` | `0.40 m` |
| **Over-Robot Carry** | Yes (preferred) | Yes (preferred) | No (behind-robot only) |
| **Behind-Robot Carry** | Fallback | Fallback | Yes (only mode) |
| **Tall Box Floor Pick (`≥ 0.35 m`)** | Yes (auto-positions to `0.42 m`, range `0.38–0.47 m`) | N/A (8 kg tall boxes exceed 5 kg limit) | N/A (exceeds 3 kg limit) |

---

## 4. Shared Manipulation & Safety Features

All three robots share the following manipulation pipeline in `warehouse_gripper`:

- **Pre-pick validation:** Refuses overweight boxes (`TOO_HEAVY`) and unreachable shelf levels, depths, or lateral offsets (`NOT_REACHABLE`) before moving the arm.
- **Box size limits on shelves:** Max depth `0.85 m`, max width `0.65 m`, max lateral offset from robot centerline `0.25 m` (auto-realigns if `> 0.15 m`).
- **Suction gripper physics (`libvacuum_gripper.so`):** Requires at least `4` cups fully on the box face and `≥ 10.0 kPa` vacuum to confirm hold (`suction/part_present`). Uses `0.6 s` evacuation wait and `0.8 s` release wait.
- **Shelf extraction workflow:** Aligns facing straight out of the rack, grips the box's front face with the plate upright, lifts `2 cm`, and drives straight forward to pull the box out before swinging to carry pose.
- **Parking brake:** Engages automatically during picks and while standing with a carried box so the robot does not slide; released automatically by `warehouse_navigation/go_to.py` while driving.
- **Multi-robot rack lock (`/rack_busy`):** Ensures only one robot manipulates within `3.0 m` at a rack at a time so neighboring robots do not block each other's turns.
- **Supported operations:**
  - Floor pick & carry: `ros2 run warehouse_gripper pick.py --robot <ns> <box>`
  - Shelf pick & carry: drive to `shelf_box_*` waypoint, then run `pick.py`
  - Floor place: `pick.py --robot <ns> <box> --place`
  - Conveyor drop-off: `pick.py --robot <ns> <box> --place --on-conveyor` (falls back to floor placement if conveyor IK cannot be planned)
  - Lift test (lift, hold, put back): `pick.py --robot <ns> <box> --test`
