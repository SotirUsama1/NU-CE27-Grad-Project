#!/usr/bin/env python3
"""Pick up a box with a robot's suction gripper and carry it, or put a carried box down.

  ros2 run warehouse_gripper pick.py box_A_001                  pick it up and hold it over the robot (husky1)
  ros2 run warehouse_gripper pick.py box_A_001 --place          put it down on the floor behind the robot
  ros2 run warehouse_gripper pick.py box_A_001 --test           only lift it, hold it, put it back
  ros2 run warehouse_gripper pick.py --robot husky2 box_C_001

Payload check first: a box heavier than the arm may carry (UR10e 10 kg, UR5e 5 kg, UR3e 3 kg) is refused
(status TOO_HEAVY) before anything moves.
While carrying, the box hangs under the plate above the robot: inside its outline (so Nav2's footprint still
holds) and its bottom 8 cm above the lidar (so the lidar does not see it). The robot stays parked (a robot standing
still with a box slides away otherwise; parked, it still drives when told to); warehouse_navigation go_to.py
releases it while driving. The vacuum
stays on.

Where the box and the robot are comes from Gazebo (`gz model -p`, the simulator's ground truth; there is no
camera yet). The arm joint angles come from inverse kinematics on the robot's own description, so it works
for every arm (UR10e, UR5e, UR3e). The plate goes flat on the top face of the box, along its longer side.

The robot's parking brake is on for the whole pick. A tall box (the 8 kg one) is only picked from 38-47 cm away: if it stands closer or further, the robot first
drives to 42 cm from it with Nav2 (drive_on_heading or backup), then picks.
Picking, each move one trajectory for arm_controller:
  1. tuck without turning, turn while tucked (as arm_pose.py: a stretched-out arm never sweeps sideways)
  2. to 12-70 cm above the box, then straight down until the cups are 5 mm above its top
  3. vacuum on, lift straight up by --lift, check it came up (part_present and its height)
  4. straight up until it clears the robot, then over the robot (the carry pose)
Placing: from the carry pose to above the floor behind the robot, straight down, vacuum off, up, travel pose.
A box on a rack shelf (warehouse_navigation config/shelf_easy_boxes.yaml lists the easy ones; drive to its
shelf_box_ place first): the robot turns to face straight out of the rack and stands 0.40 m from it, the plate
goes upright onto the box's front face, vacuum on, 1 cm up, then the robot drives forward to pull the box out
and the arm carries it (over the robot, or low behind it). Boxes on another level than the arm's, too deep, or
with no arm pose for them are refused: status NOT_REACHABLE. --place puts such a box down on the floor.
Every move is checked first against the box (standing or carried), the robot's body and the floor.
Prints one JSON line with the result: status PICKED (--test), CARRYING, PLACED, TOO_HEAVY, NOT_REACHABLE,
NOT_HELD or ERROR,
and "time": where the time went (real seconds in all, deciding, asking Gazebo; simulated seconds in all and of
arm motion).
"""
import argparse
import contextlib
import copy
import json
import math
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

import numpy as np
import rclpy
import rclpy.parameter
from builtin_interfaces.msg import Duration
from control_msgs.action import FollowJointTrajectory
from rcl_interfaces.srv import GetParameters
from rclpy.action import ActionClient
from sensor_msgs.msg import JointState
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from std_msgs.msg import Bool, Float64, String
from std_srvs.srv import SetBool
from trajectory_msgs.msg import JointTrajectoryPoint

JOINTS = ['arm_shoulder_pan_joint', 'arm_shoulder_lift_joint', 'arm_elbow_joint',
          'arm_wrist_1_joint', 'arm_wrist_2_joint', 'arm_wrist_3_joint']
TUCK = [-0.8, 2.6, 0.0, -1.571, 0.0]        # warehouse_husky arm_pose.py tuck, without the pan
TRAVEL = [3.14, -3.14, 3.0, 2.094, -2.094, 1.571]   # warehouse_husky arm_pose.py travel
PLATE = 0.08            # cup faces, in front of arm_tool0 (warehouse_gripper suction_gripper.xacro)
ARM_LINKS = ['arm_upper_arm_link', 'arm_forearm_link', 'arm_wrist_1_link', 'arm_wrist_2_link', 'arm_wrist_3_link']
CLEARANCE = 0.08        # how far the arm links (about 6 cm thick) must stay from the box
HOVER = 0.005           # the cup faces stop this far above the box top: the cups seal within about 1 cm and the
                        # suction pulls the box onto the bellows. Pressing the plate onto the box instead made
                        # Gazebo blow up (the arm joints push with real torques against a solid box).
HIGHS = (0.45, 0.55, 0.70, 0.30, 0.20, 0.12)   # first go this high above the box, then straight down (a
                                               # joint move sweeps sideways); higher for big boxes close to the
                                               # robot, lower for short arms
JOINT_SPEED = 1.0       # rad/s for the slowest-planned joint of a move (0.6 before: slow on a slow simulation;
                        # the parking brake holds the robot still while the arm moves, so faster moves are safe)
# shortest time (s) of one step: of a big joint move, of a step of a straight line, and of the last steps of
# a straight line before the box or the floor (slower there, so the arm does not overshoot into it)
BIG_STEP, LINE_STEP, LAST_STEPS = 1.0, 0.25, 0.4
VACUUM_S = 0.6          # s to wait after the valve opens: the cups reach 95 % in 0.45 s (evacuation_time 0.15)
RELEASE_S = 0.8         # s after it closes: the vacuum is 95 % gone in 0.75 s (release_time 0.25)
TIMES = {'gz_s': 0.0, 'gz_calls': 0, 'state_reads': 0, 'plan_s': 0.0, 'arm_sim_s': 0.0}   # where the time goes (in the result)
# Payload limit of each arm (kg), and how to tell the arms apart: the length of the upper arm (m)
PAYLOAD_KG = {'ur10e': 10.0, 'ur5e': 5.0, 'ur3e': 3.0}
UPPER_ARM = {'ur10e': 0.6127, 'ur5e': 0.425, 'ur3e': 0.24355}
# Half length and half width of each robot's footprint (warehouse_nav nav2_launch.py FOOTPRINTS), m
OUTLINE = {'husky': (0.50, 0.345), 'jackal': (0.26, 0.22), 'mir': (0.40, 0.29)}
HOLD_KPA = 10.0         # a gripper with at least this much vacuum is holding something
LIDAR_CLEAR = 0.08      # a carried box hangs with its bottom this far above the lidar, inside the outline
PLACE_GAP = 0.06        # a placed box goes down this far behind the robot's rear
AWAY_M = 0.30           # then the robot drives this far forward, away from it: the box is lower than the lidar,
                        # so Nav2 does not see it, and a robot turning on the spot right next to it (a Husky's
                        # corners sweep 0.61 m from its centre, the box stood 0.56 m away) drove into it and got stuck
# Tall boxes (the 8 kg ones, 0.45 m) can only be picked from a certain distance: closer, the folded arm would
# hit them while turning; further, the arm does not reach. Measured once for the UR10e (the only arm allowed to
# lift them): gaps of 0.40-0.45 m work also when the robot stops 3 cm or 2 degrees off. It drives to 0.42 m.
TALL_BOX = 0.35                  # m: boxes at least this tall follow the rule
TALL_GAP = (0.38, 0.47, 0.42)    # m: smallest, largest, wanted gap between the robot's end and the box
NEAR_GAP = (-1.0, 0.25, 0.10)    # the same for other boxes: any gap up to 0.25 m is fine, further: back up to 0.10
BEHIND_GAP = 0.08       # a box carried behind the robot (short arms) hangs this far behind its rear,
CARRY_LOW = 0.08        # with its bottom this high above the floor
# Boxes on rack shelves (warehouse_navigation config/racks.yaml) are gripped on their front face, with the plate
# upright, lifted 1 cm and pulled straight out by the robot driving forward (the arms do not reach far enough to
# pull a box all the way out themselves). Only the easy ones: the level each arm reaches well from the aisle
# (worked out offline for the three arms), boxes up to SHELF_MAX_DEPTH deep; others are refused (NOT_REACHABLE).
SHELF_LEVELS = {'ur10e': (2, 3, 4), 'ur5e': (2,), 'ur3e': (1,)}
SHELF_MAX_DEPTH = 0.85  # m, front to back (allows 0.78 m deep 8 kg boxes)
# One robot at a time at a rack: two Huskies 1.9 m apart both lining up (turning, driving along the rack) blocked
# each other's turns until both picks failed. Before the close-in moves at a shelf (line up, grip, pull out, or
# put a box onto it) a robot claims its spot on /rack_busy; it waits while a robot closer than LOCK_DIST claimed
# earlier. Giving it up is announced (also after an error); a claim not heard for LOCK_STALE_S (its pick.py was
# killed) no longer counts. Long: pick.py sends nothing while it plans (up to ~70 s of inverse kinematics).
LOCK_DIST = 3.0         # m between robot centres
LOCK_STALE_S = 180.0    # s (real time) without a heartbeat
LOCK_WAIT_S = 900.0     # s (simulated) at most to wait for the rack, then NOT_REACHABLE
HELD_MAX_S = 120.0      # s a move may wait on top of its own time while the traffic guard holds the robot
SHELF_MAX_WIDTH = 0.65  # m, along the shelf (allows 0.60 m wide 8 kg boxes)
# m between the robot's rear and the rack face while gripping: as close as each arm grips well (worked out
# offline: UR10e 0.35-0.55, UR5e 0.25-0.45, UR3e 0.30-0.50), so there is aisle left to drive forward (aisles are
# 2 m wide; Nav2 stops a Husky about 0.2 m before the boxes across it). A Husky within GAP_TOL of 0.40: from 0.37 its
# elbow swung into the box, pushed D-038 8 cm in and turned it 11 deg, and no cup sealed (H01, 2026-12-24)
SHELF_GAP = {'ur10e': 0.40, 'ur5e': 0.30, 'ur3e': 0.40, 'mir': 0.36}
DEEP_TOL, DEEP_MAX, DEEP_GAP_MIN = 0.02, 0.15, 0.25   # m: a box this much deeper than the rack face (up to
                        # DEEP_MAX) is gripped from that much closer, never nearer than DEEP_GAP_MIN (pick_shelf)
SHELF_PLACE_GAP = {'ur10e': 0.44, 'ur5e': 0.30, 'ur3e': 0.40}   # m, the same for putting a box onto a shelf: the long
                        # UR10e reached no spot straight behind it from 0.34 (its picks always were 0.3 m to the side)
GAP_TOL = {'husky': 0.02, 'jackal': 0.05, 'mir': 0.08}   # m: the Jackal/MiR stop a few cm past where they are told
SHELF_YAW_TOL = 0.05    # rad: the robot turns to face straight out of the rack first (it pulls along its heading)
TURN_ROOM = {'husky': 1.2, 'jackal': 0.85, 'mir': 0.70}   # m from the rack face to the robot's centre to turn there (about
                        # the middle of the 2.5 m aisles of the easy boxes; MiR kept stalling on long outward creeps)
CREEP_V = {'husky': 0.035, 'jackal': 0.06, 'mir': 0.10}   # m/s, least, driving straight at a rack (creep): MiR at 0.22
                        # yaw-corrected left/right; 0.10 keeps casters tracking without a zigzag
ROTATE_W = {'husky': (0.4, 0.8), 'jackal': (0.8, 1.5), 'mir': (0.1, 1.0)}   # rad/s, least and most, turning on the spot (rotate):
                        # slower, the wheels only drag (the Jackal with its arm turned 0.04 rad in 20 s at 0.4);
                        # the MiR turns well at 0.1, and from 0.5 it went on 0.05-0.08 rad after every stop
CREEP_YAW_GAIN = {'husky': 1.5, 'jackal': 1.5, 'mir': 0.08}  # rad/s per rad of heading error while creeping: MiR casters
                        # zig-zag at high gain; keep tiny while rolling so it walks straight
PUSH_OUT = 0.04         # m: putting a box onto a shelf, it is held this far out of the rack before the robot
                        # backs up and pushes it in
SIDE_REACH = 0.40       # m: and it goes onto a free spot at most this far along the rack from straight behind
SPOT_OFF = 0.25         # m: a box for a shelf place asked for (--spot) stands at most this far along the rack from it
SHELF_SIDE_MAX = 0.30   # m: a shelf box further to the side of the robot is refused (once, gripped 0.45 m to the
                        # side, a Husky was thrown 0.7 m sideways into the next robot while pulling the box out)
SHELF_SIDE_FIX = {'husky': 0.14, 'jackal': 0.15, 'mir': 0.12}   # m: further off-centre than this, move along the rack first
LINE_UP_CLOSER = {'husky': 0.08}   # m: no arm pose from further to the side than this: move along the rack once more,
                        # to within this (C-104 was refused three times from 0.13 m, H10, 2026-12-25)
SIDE_REACH_PICK = {}    # m per robot: up to here no move along the rack when the arm has a clean way to the box. Off: with
                        # 0.28, husky1 was thrown onto the racks pulling out D-038 from 0.23 m beside it (H01, 2026-12-24)
FLAT = 15               # deg: a box tipped more than this after the swing to the carry pose is reported, not driven away
PULL_DRIFT = {'husky': 0.20, 'jackal': 0.20, 'mir': 0.40}  # m: abort creep if sideways drift exceeds this (MiR casters)
PLACE_PROUD = 0.01      # m: with its front this far out of the rack face (flush, the UR10e's large plate, turned a
                        # degree, reached into the rack plane)
SIDE_SWING_S = 5.0      # s at least for a swing with a box held by its face (in 1.5 s husky2's box peeled off)
FRONT_PAN = 0.0         # rad: the folded arm points forward, over the robot (folded and turned backwards, as for
                        # a floor pick, the UR10e reaches 0.21 m behind the robot: into the rack, it pushed a box in)
CREEP = (0.005, 4)      # m, steps: if the cups do not seal, the plate moves in this much at a time (arm sag)
SHELF_LIFT = 0.02       # m: the plate rises this much before the box is pulled out (the box less: the cup
                        # lips give; 3 mm of a 1 cm lift measured)
# The swing from the tuck to PRE_OUT in front of the box: kept APPROACH_MARGIN in front of the rack face,
# checked at APPROACH_CHECKS points. 3 cm at 21 points let the UR10e's plate (0.2 m between checked points on a
# big swing, and the arm lagging its plan) brush the box: the box was pushed 2.5-13 cm before the grip (NOT_HELD).
APPROACH_MARGIN = 0.06
APPROACH_CHECKS = 61
BOX_ROOM = 0.03         # m: the upper arm and the forearm swing past the box this far away, if any plan does
PUSHED = 0.01           # m: a box moved more than this by the swing is measured again and gripped in a second try
TURNED = (0.05, 0.35)   # rad: a box turned this much on its shelf is gripped square to its own face, not to the rack
PRE_OUT = 0.10          # m: the plate first stops this far in front of the box, then goes straight in
PULL_EXTRA = 0.08       # m: pulled this much further than the box is deep (room to swing it away)
BOARD_MARGIN = 0.015    # m between the plate's edges and the shelf boards below and above it
MIN_CUPS = 4            # cups that must sit fully on the box face
# plate size (m, along the pad link's x and y) and cup centres, per arm (warehouse_gripper suction_gripper.xacro)
PLATE_CUPS = {'large': (0.30, 0.40, [(x, y) for x in (-0.1, 0, 0.1) for y in (-0.15, -0.05, 0.05, 0.15)]),
              'small': (0.30, 0.18, [(x, y) for x in (-0.1, 0, 0.1) for y in (-0.05, 0.05)])}
PLATE_OF_ARM = {'ur10e': 'large', 'ur5e': 'small', 'ur3e': 'small'}
CUP_R = 0.03
# m: half the thickness of the arm's parts, for the check against the racks (Task.off_racks), and the room kept
ARM_THICK, RACK_ROOM = {'arm_upper_arm_link': 0.09, 'arm_forearm_link': 0.07}, 0.03
WRIST_THICK = 0.06
SIDE_CLEARANCE = 0.05   # how far the arm stays from a box held by its face (the elbow passes beside it)


# ---------------------------------------------------------------- kinematics from the robot description
def rpy_matrix(r, p, y):
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    return np.array([[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
                     [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
                     [-sp, cp * sr, cp * cr]])


def transform(xyz, rpy):
    t = np.eye(4)
    t[:3, :3] = rpy_matrix(*rpy)
    t[:3, 3] = xyz
    return t


def axis_angle(axis, a):
    k = np.asarray(axis, float) / np.linalg.norm(axis)
    kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    t = np.eye(4)
    t[:3, :3] = np.eye(3) + math.sin(a) * kx + (1 - math.cos(a)) * kx @ kx
    return t


class Kinematics:
    """Forward and inverse kinematics of the arm, in the robot's base_link, from its URDF."""

    def __init__(self, urdf):
        root = ET.fromstring(urdf)
        self.joint_of = {}        # child link -> (name, type, parent, origin, axis)
        self.limits = {}
        self.beside = {}          # upper arm / forearm link -> m its tube runs beside the line between the joints
        for link in ARM_THICK:
            o = root.find(f"link[@name='{link}']/collision/origin")
            self.beside[link] = float(o.get('xyz', '0 0 0').split()[2]) if o is not None else 0.0
        for j in root.findall('joint'):
            o = j.find('origin')
            xyz = [float(v) for v in (o.get('xyz', '0 0 0') if o is not None else '0 0 0').split()]
            rpy = [float(v) for v in (o.get('rpy', '0 0 0') if o is not None else '0 0 0').split()]
            ax = j.find('axis')
            axis = [float(v) for v in ax.get('xyz').split()] if ax is not None else [1, 0, 0]
            self.joint_of[j.find('child').get('link')] = (j.get('name'), j.get('type'), j.find('parent').get('link'),
                                                          transform(xyz, rpy), axis)
            lim = j.find('limit')
            if lim is not None and j.get('type') == 'revolute':
                self.limits[j.get('name')] = (float(lim.get('lower')), float(lim.get('upper')))
            elif j.get('type') == 'continuous':      # e.g. the UR3e's last wrist joint turns without limit
                self.limits[j.get('name')] = (-2 * math.pi, 2 * math.pi)
        children = set(self.joint_of)
        parents = {v[2] for v in self.joint_of.values()}
        self.root = (parents - children).pop()
        self.lo = np.array([self.limits[n][0] for n in JOINTS])
        self.hi = np.array([self.limits[n][1] for n in JOINTS])

    def chain(self, link, base):
        out = []
        while link != base:
            out.append(self.joint_of[link])
            link = self.joint_of[link][2]
        return out[::-1]

    def pose(self, link, q=None, base='base_link'):
        q = dict(zip(JOINTS, q)) if q is not None else {}
        t = np.eye(4)
        for name, typ, _, origin, axis in self.chain(link, base):
            t = t @ origin
            if typ in ('revolute', 'continuous'):
                t = t @ axis_angle(axis, q.get(name, 0.0))
        return t

    def tool(self, q):
        return self.pose('arm_tool0', q)

    def arm_type(self):
        """ur10e, ur5e or ur3e, from the length of the upper arm (shoulder to elbow)"""
        length = np.linalg.norm(self.joint_of['arm_forearm_link'][3][:3, 3])
        return min(UPPER_ARM, key=lambda t: abs(UPPER_ARM[t] - length))

    def within_reach(self, target):
        """False if arm_tool0 cannot get to the 4x4 `target` whatever the joints: farther from the shoulder than
        all the arm's links end to end. A quick test before the slow inverse kinematics (the UR3e tried
        approach heights it can never reach for 100 s)."""
        if not hasattr(self, '_reach'):
            self._shoulder = self.pose('arm_shoulder_link', np.zeros(6))[:3, 3]     # on the pan axis
            self._reach = sum(np.linalg.norm(origin[:3, 3])
                              for _, _, _, origin, _ in self.chain('arm_tool0', 'arm_shoulder_link'))
        return np.linalg.norm(target[:3, 3] - self._shoulder) <= self._reach + 0.01

    def ik(self, target, seed, iters=300):
        """Joint angles putting arm_tool0 at the 4x4 `target` (base_link), from `seed`; None if not reachable.
        Gives up early once the error has not shrunk for 25 steps: then it does not converge from this seed
        (out of reach, or a bad start). Same answers as running all 300 steps, several times faster.
        (An exact Jacobian instead of the finite differences below was 4x faster again, but changed which
        solution some start guesses end in, and lost the 8 kg box at the far end of its distance range.)"""
        q = np.array(seed, float)
        best, best_at = float('inf'), 0
        for k in range(iters):
            t = self.tool(q)
            jac = np.zeros((6, 6))
            for i in range(6):
                dq = q.copy()
                dq[i] += 1e-5
                td = self.tool(dq)
                jac[:3, i] = (td[:3, 3] - t[:3, 3]) / 1e-5
                jac[3:, i] = 0.5 * sum(np.cross(t[:3, j], td[:3, j]) for j in range(3)) / 1e-5
            dp = target[:3, 3] - t[:3, 3]
            dr = 0.5 * sum(np.cross(t[:3, i], target[:3, i]) for i in range(3))
            err = np.concatenate([dp, dr])
            if np.linalg.norm(dp) < 1e-3 and np.linalg.norm(dr) < 5e-3:
                # dr is also 0 with the tool turned by 180 deg: such a pose tipped the held box over on the way to the
                # carry pose (mir1 63 deg in H01, husky1 upside down; 2026-12-24)
                return q if np.trace(t[:3, :3].T @ target[:3, :3]) > 2.9 else None
            e = np.linalg.norm(err)
            if e < best * 0.99:
                best, best_at = e, k
            elif k - best_at > 25:        # no real progress for 25 steps: stuck (out of reach or a bad start)
                return None
            lam = 0.05
            q = q + jac.T @ np.linalg.solve(jac @ jac.T + lam ** 2 * np.eye(6), err)
            q = np.clip(q, self.lo, self.hi)
        return None


# ---------------------------------------------------------------- Gazebo ground truth
def gz(*args):
    """Run Gazebo's command-line tool (`gz model ...`) and return what it prints.
    It asks the running gzserver over Gazebo's own messaging. An answer usually takes about a second, much
    longer while Gazebo is very busy (the boxes settling at start); and now and then a call hangs and never
    answers (once for 2 minutes, then the next try answered at once). So each try waits longer than the one
    before: a hung call is tried again after 20 s, a slow Gazebo still gets up to 2 minutes."""
    timeouts = (20, 40, 90, 120)
    for attempt, limit in enumerate(timeouts):
        t0 = time.time()
        try:
            return subprocess.run(['gz', *args], capture_output=True, text=True, timeout=limit).stdout
        except subprocess.TimeoutExpired:
            if attempt == len(timeouts) - 1:
                raise RuntimeError(f'Gazebo did not answer `gz {" ".join(args)}` ({len(timeouts)} tries)')
        finally:
            TIMES['gz_s'] += time.time() - t0
            TIMES['gz_calls'] += 1


def gz_read(args, parse, what):
    """`gz <args>`, parsed by `parse` (None if the answer cannot be read). A busy Gazebo sometimes answers with
    empty or cut-off text, so ask up to 5 times."""
    for attempt in range(5):
        value = parse(gz(*args))
        if value is not None:
            return value
        time.sleep(1.0 + attempt)
    raise RuntimeError(f'no {what} from Gazebo (asked 5 times)')


def _floats(text, n):
    try:
        v = [float(x) for x in text.split()[:n]]
    except ValueError:
        return None
    return v if len(v) == n else None


# Poses from /gazebo/model_states (the world copy warehouse_husky husky.launch.py starts publishes it): a fresh
# message answers in under 0.1 simulated s, where `gz model -p` starts a program (~0.6 s, 50 calls a pick).
# Without the topic (another world or launch) gz_pose asks `gz` as before.
STATES = {'node': None, 'msg': None, 'count': 0, 'absent': False}


def on_model_states(msg):
    STATES['msg'] = msg
    STATES['count'] += 1


def pose_matrix(p):
    """4x4 transform of a geometry_msgs Pose"""
    x, y, z, w = p.orientation.x, p.orientation.y, p.orientation.z, p.orientation.w
    t = np.eye(4)
    t[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                 [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                 [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    t[:3, 3] = [p.position.x, p.position.y, p.position.z]
    return t


def state_pose(model):
    """pose of `model` from the next /gazebo/model_states message (so it is newer than this call), or None"""
    node = STATES['node']
    if node is None or (STATES['absent'] and STATES['msg'] is None):
        return None
    n0, end = STATES['count'], time.time() + 2.0
    while STATES['count'] == n0 and time.time() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
    if STATES['count'] == n0:
        if STATES['msg'] is None:
            STATES['absent'] = True              # not heard yet: use `gz`, until a late first message comes
        return None
    m = STATES['msg']
    try:
        i = m.name.index(model)
    except ValueError:
        return None
    TIMES['state_reads'] += 1
    return pose_matrix(m.pose[i])


def gz_pose(model):
    t = state_pose(model)
    if t is not None:
        return t
    v = gz_read(('model', '-m', model, '-p'), lambda out: _floats(out, 6), f'pose of {model} (is it a model?)')
    return transform(v[:3], v[3:])


def wake(model):
    """Gazebo puts a resting box to sleep (its link is disabled), and the gripper cannot seal on a sleeping box.
    Setting its pose (1 mm up, then back) wakes it, as Peter's demo does."""
    t = gz_pose(model)
    x, y, z = t[:3, 3]
    yaw = math.atan2(t[1, 0], t[0, 0])
    for dz in (0.001, 0.0):
        gz('model', '-m', model, '-x', str(x), '-y', str(y), '-z', str(z + dz), '-Y', str(yaw))


def gz_box_info(model):
    """(size [x, y, z], mass) of a box model, from one `gz model -i`"""
    import re

    def parse(info):   # the collision box of the model: "box { size { x: .. y: .. z: .. } }", and "mass: .."
        m = re.search(r'box\s*\{\s*size\s*\{\s*x:\s*([\d.e-]+)\s*y:\s*([\d.e-]+)\s*z:\s*([\d.e-]+)', info)
        mass = re.search(r'mass:\s*([\d.e-]+)', info)
        return ([float(m.group(i)) for i in (1, 2, 3)], float(mass.group(1))) if m and mass else None
    return gz_read(('model', '-m', model, '-i'), parse, f'box shape and mass of {model}')


# ---------------------------------------------------------------- the robot
class Arm:
    def __init__(self, robot):
        self.robot = robot
        # simulation time: every wait below is in simulated seconds, so it holds however slowly Gazebo runs
        self.node = rclpy.create_node('pick', namespace=robot,
                                      parameter_overrides=[rclpy.parameter.Parameter('use_sim_time', value=True)])
        self.traj = ActionClient(self.node, FollowJointTrajectory, 'arm_controller/follow_joint_trajectory')
        self.valve = self.node.create_client(SetBool, 'suction/set_vacuum')
        self.brake_srv = self.node.create_client(SetBool, 'parking_brake')
        self.park_srv = self.node.create_client(SetBool, 'park')
        self.state = {}
        self.node.create_subscription(JointState, 'joint_states', self.on_joints, 10)
        self.node.create_subscription(Bool, 'suction/part_present', lambda m: self.state.__setitem__('present', m.data), 10)
        self.node.create_subscription(Float64, 'suction/vacuum', lambda m: self.state.__setitem__('vacuum', m.data), 10)
        # small exact moves at a rack (creep, rotate): wheel commands where Nav2's go (twist_mux), the robot's
        # true pose from the simulator as feedback
        self.cmd = self.node.create_publisher(Twist, 'cmd_vel_nav', 10)
        self.moves = []
        self.node.create_subscription(Odometry, 'ground_truth/odom', lambda m: self.state.__setitem__('odom', m), 5)
        # the traffic guard's decision (STOP / YIELD / AWAY / RETURN lock the wheels): time held by it does not count against a move
        self.node.create_subscription(String, 'traffic_state', lambda m: self.state.__setitem__('traffic', m.data), 10)
        # every model's pose (see gz_pose)
        from gazebo_msgs.msg import ModelStates
        self.node.create_subscription(ModelStates, '/gazebo/model_states', on_model_states, 1)
        STATES['node'] = self.node
        # one robot at a time at a rack (see LOCK_DIST): claims of all robots, mine sent every 0.5 s while I hold one
        self.claims, self.claim = {}, None
        self.lock_pub = self.node.create_publisher(String, '/rack_busy', 10)
        self.node.create_subscription(String, '/rack_busy', self.on_claim, 10)
        self.node.create_timer(0.5, self.send_claim)
        urdf = self.description()
        self.kin = Kinematics(urdf)
        self.urdf = urdf
        self.robot_name = ET.fromstring(urdf).get('name', '')       # husky or jackal

    def on_claim(self, msg):
        c = json.loads(msg.data)
        if c['robot'] != self.robot:
            self.claims[c['robot']] = (c, time.time())

    def send_claim(self):
        if self.claim is not None:
            self.lock_pub.publish(String(data=json.dumps(self.claim)))

    @contextlib.contextmanager
    def rack_lock(self, result):
        """Hold the rack around me for the close-in moves: wait while a robot closer than LOCK_DIST claimed it
        earlier (the same moment: by name), then do them; give it up afterwards, also on an error."""
        x, y, _ = self.where()
        self.claim = {'robot': self.robot, 'x': x, 'y': y, 'since': self.fresh_now()}
        self.send_claim()
        self.spin(1.5)                                     # hear the others' claims
        start = self.now()
        mine = (self.claim['since'], self.robot)
        try:
            while True:
                first = [c['robot'] for c, heard in self.claims.values()
                         if time.time() - heard < LOCK_STALE_S and c.get('since') is not None
                         and math.hypot(c['x'] - x, c['y'] - y) < LOCK_DIST and (c['since'], c['robot']) < mine]
                if not first:
                    break
                if self.now() - start > LOCK_WAIT_S:
                    raise NotReachable(f'{", ".join(first)} kept working at this rack for {LOCK_WAIT_S:.0f} s: '
                                       f'try again later')
                result['waited_for'] = first
                self.spin(0.5)
            if self.now() - start > 1.0:
                result['waited_for_rack_s'] = round(self.now() - start, 1)
            yield
        finally:
            self.claim = None
            self.lock_pub.publish(String(data=json.dumps({'robot': self.robot, 'since': None, 'x': x, 'y': y})))

    def description(self):
        cli = self.node.create_client(GetParameters, 'robot_state_publisher/get_parameters')
        if not cli.wait_for_service(timeout_sec=20):
            raise RuntimeError('no robot_state_publisher')
        f = cli.call_async(GetParameters.Request(names=['robot_description']))
        rclpy.spin_until_future_complete(self.node, f, timeout_sec=20)
        return f.result().values[0].string_value

    def on_joints(self, m):
        if JOINTS[0] in m.name:
            self.state['q'] = [m.position[m.name.index(n)] for n in JOINTS]

    def now(self):
        return self.node.get_clock().now().nanoseconds * 1e-9

    def spin(self, seconds):
        """wait `seconds` of simulated time"""
        end = self.fresh_now() + seconds
        while self.now() < end:
            rclpy.spin_once(self.node, timeout_sec=0.05)

    def fresh_now(self):
        """The simulated time now. The node's clock moves only while it spins: after a long stretch without
        (slow gz calls, 25 s with three robots asking at once) it lags, and a timeout counted from it ended at
        once, as soon as the next /clock message came in (an arm move given up 0.4 s before it finished)."""
        for _ in range(300):                              # take in everything waiting, the latest /clock with it
            rclpy.spin_once(self.node, timeout_sec=0.0)
        while self.now() == 0.0:                          # no /clock message yet
            rclpy.spin_once(self.node, timeout_sec=0.05)
        return self.now()

    def wait(self, future, sim_seconds, wall_limit=1800.0):
        """spin until `future` is done, at most `sim_seconds` of simulated time (and wall_limit real seconds)"""
        end, wall_end = self.fresh_now() + sim_seconds, time.time() + wall_limit
        while not future.done() and self.now() < end and time.time() < wall_end:
            rclpy.spin_once(self.node, timeout_sec=0.05)
        return future.result() if future.done() else None

    def holding(self, wait=10.0):
        """True if the gripper holds something: part_present, or at least HOLD_KPA of vacuum (the vacuum dips
        while driving, and part_present only switches at 60 % of full vacuum). Waits up to `wait` simulated
        seconds for the gripper's first message, as a program just started may not have it yet."""
        end = None
        while 'vacuum' not in self.state:
            rclpy.spin_once(self.node, timeout_sec=0.1)
            if self.now() > 0.0:
                end = end or self.now() + wait
                if self.now() > end:
                    return False
        self.spin(0.5)
        return bool(self.state.get('present', False)) or self.state.get('vacuum', 0.0) >= HOLD_KPA

    def joints(self):
        while 'q' not in self.state:
            rclpy.spin_once(self.node, timeout_sec=0.1)
        return list(self.state['q'])

    def move(self, points, min_step=BIG_STEP):
        """Run through joint positions, timing each step by its largest joint change. `min_step`: the shortest
        time of a step (s), one for all or a list with one per point."""
        if not self.traj.wait_for_server(timeout_sec=20):
            raise RuntimeError('no arm_controller')
        steps = min_step if isinstance(min_step, (list, tuple)) else [min_step] * len(points)
        goal = FollowJointTrajectory.Goal()
        goal.trajectory.joint_names = JOINTS
        t, prev = 0.0, self.joints()
        for p, step in zip(points, steps):
            t += max(step, max(abs(a - b) for a, b in zip(p, prev)) / JOINT_SPEED)
            goal.trajectory.points.append(JointTrajectoryPoint(
                positions=[float(v) for v in p], time_from_start=Duration(sec=int(t), nanosec=int((t % 1) * 1e9))))
            prev = p
        h = self.wait(self.traj.send_goal_async(goal), 20)
        if h is None or not h.accepted:
            raise RuntimeError('arm_controller refused the move')
        TIMES['arm_sim_s'] += t
        r = self.wait(h.get_result_async(), t * 2 + 10)
        if r is None or r.result.error_code != FollowJointTrajectory.Result.SUCCESSFUL:
            raise RuntimeError(f'arm did not finish the move ({r.result.error_string if r else "timeout"})')

    def drive(self, distance, forward=True, speed=0.1, wait_s=30):
        """drive straight by `distance` m with Nav2's drive_on_heading (forward) or backup behaviour: slowly, and
        Nav2 stops it before it hits anything"""
        from nav2_msgs.action import BackUp, DriveOnHeading
        action, name = (DriveOnHeading, 'drive_on_heading') if forward else (BackUp, 'backup')
        client = ActionClient(self.node, action, name)
        if not client.wait_for_server(timeout_sec=wait_s):
            raise RuntimeError(f'no Nav2 {name} behaviour (is Nav2 running?) to move away from the box')
        goal = action.Goal()
        goal.target.x, goal.speed = float(distance), float(speed)
        allowance = distance / speed * 3 + 10
        goal.time_allowance = Duration(sec=int(allowance))
        h = self.wait(client.send_goal_async(goal), 30)
        if h is None or not h.accepted:
            raise RuntimeError(f'Nav2 {name} refused to move the robot')
        r = self.wait(h.get_result_async(), allowance + 10)
        if r is None or r.status != 4:                                                   # 4 = SUCCEEDED
            raise RuntimeError(f'Nav2 {name} could not move the robot {distance:.2f} m away from the box')

    def turn(self, angle, wait_s=30):
        """turn on the spot by `angle` rad (+ = left) with Nav2's spin behaviour"""
        from nav2_msgs.action import Spin
        client = ActionClient(self.node, Spin, 'spin')
        if not client.wait_for_server(timeout_sec=wait_s):
            raise RuntimeError('no Nav2 spin behaviour (is Nav2 running?)')
        goal = Spin.Goal()
        goal.target_yaw = float(angle)
        goal.time_allowance = Duration(sec=30)
        h = self.wait(client.send_goal_async(goal), 30)
        if h is None or not h.accepted:
            raise RuntimeError('Nav2 spin refused to turn the robot')
        r = self.wait(h.get_result_async(), 40)
        if r is None or r.status != 4:
            raise RuntimeError(f'Nav2 spin could not turn the robot by {math.degrees(angle):.0f} deg')

    def where(self):
        """(x, y, yaw) of the robot in the world.

        Prefer /gazebo/model_states (same source as shelf box poses). ground_truth/odom can disagree with
        model_states on MiR after spawn/park, which made creep turn the wrong way and zig-zag."""
        t = state_pose(self.robot)
        if t is None:
            t = gz_pose(self.robot)
        return float(t[0, 3]), float(t[1, 3]), float(math.atan2(t[1, 0], t[0, 0]))

    def _run(self, what, step, sim_s):
        """publish step(x, y, yaw) -> (what is left, v, w), None when done, at 20 Hz; stop the wheels at the end.
        Raise if the robot does not get there in sim_s simulated seconds (blocked, or held by another robot's
        traffic guard). Every move is listed in self.moves."""
        end = self.fresh_now() + sim_s
        held, last = 0.0, self.now()                  # s held by the traffic guard (another robot in the way)
        try:
            while True:
                now = self.now()
                if self.state.get('traffic', 'GO').split(' ')[0] in ('STOP', 'YIELD', 'AWAY', 'RETURN') and held < HELD_MAX_S:
                    held += now - last
                    end += now - last                 # waiting for another robot: not this move's fault
                last = now
                x, y, yaw = self.where()
                out = step(x, y, yaw)
                if out is None:
                    self.moves.append(f'{what} (at {x:.2f} {y:.2f} {yaw:.2f})')
                    return
                left, v, w = out
                if self.now() > end:
                    self.moves.append(f'{what}: {left:.3f} left (at {x:.2f} {y:.2f} {yaw:.2f})')
                    raise RuntimeError(f'{what} did not get there in {sim_s:.0f} s ({left:.3f} left; blocked?'
                                       f'{f" held {held:.0f} s by traffic" if held else ""})')
                t = Twist()
                t.linear.x, t.angular.z = float(v), float(w)
                self.cmd.publish(t)
        finally:
            for _ in range(5):
                self.cmd.publish(Twist())
                rclpy.spin_once(self.node, timeout_sec=0.02)
            # parked until the next move: left unbraked, a standing robot slides (a Husky 0.35 m towards the rack
            # while the arm was planned, then pushed its box in); parked, drive commands still move it
            self.brake(True, park=True)
            self.spin(0.5)                    # settle

    def creep(self, distance, speed=0.08):
        """Drive straight by `distance` m (negative: backwards), holding the heading, to within 5 mm. For the
        small moves at a rack: Nav2's drive_on_heading/backup/spin refuse there ("Collision Ahead": the rack is
        close and the arm is marked in the costmap), so the caller checks the room against the rack instead."""
        self.brake(False)   # park holds still but hard brake (left on by callers) blocks all motion
        x0, y0, yaw0 = self.where()
        sign = 1.0 if distance >= 0 else -1.0
        least = CREEP_V.get(self.robot_name, 0.02)
        yaw_gain = CREEP_YAW_GAIN.get(self.robot_name, 1.5)
        drift_lim = PULL_DRIFT.get(self.robot_name, 0.20) if isinstance(PULL_DRIFT, dict) else PULL_DRIFT
        # MiR is slow/noisy: allow more sim time so a short creep is not reported as blocked.
        budget = abs(distance) / (0.015 if self.robot_name == 'mir' else 0.02) + (25 if self.robot_name == 'mir' else 10)

        def step(x, y, yaw):
            along = ((x - x0) * math.cos(yaw0) + (y - y0) * math.sin(yaw0)) * sign
            left = abs(distance) - along
            if left < 0.005:
                return None
            turn = math.atan2(math.sin(yaw0 - yaw), math.cos(yaw0 - yaw))
            side = -(x - x0) * math.sin(yaw0) + (y - y0) * math.cos(yaw0)
            if abs(side) > drift_lim:
                raise RuntimeError(f'drive {distance:+.2f} m pushed {side:+.2f} m sideways: stopped')
            # MiR: no yaw while rolling (casters crab left/right if steered).
            w = 0.0 if self.robot_name == 'mir' else yaw_gain * turn
            return left, sign * max(least, min(speed, 0.8 * max(abs(left), 0.05))), w
        self._run(f'drive {distance:+.2f} m', step, budget)

    def turn_to(self, yaw):
        """turn on the spot to face `yaw` (rad, in the world), measured on the simulator's pose"""
        here = self.where()[2]
        self.rotate(math.atan2(math.sin(yaw - here), math.cos(yaw - here)))

    def yaw_off(self, yaw):
        """how far the robot is turned from `yaw` (rad, world; + = it should turn left)"""
        here = self.where()[2]
        return math.atan2(math.sin(yaw - here), math.cos(yaw - here))

    def rotate(self, angle):
        """Turn on the spot by `angle` rad (+ = left) to within 0.02 rad (see creep). Not slower than ROTATE_W's
        least: a skid-steer robot commanded slower barely turns (its wheels drag sideways)."""
        goal = self.where()[2] + angle
        least, most = ROTATE_W.get(self.robot_name, ROTATE_W['husky'])

        def step(x, y, yaw):
            err = math.atan2(math.sin(goal - yaw), math.cos(goal - yaw))
            if abs(err) < 0.02:
                return None
            return err, 0.0, math.copysign(min(most, max(least, 2.0 * abs(err))), err)
        self._run(f'turn {math.degrees(angle):+.0f} deg', step, abs(angle) / 0.1 + 15)

    def clear_costmaps(self):
        """Forget what Nav2's costmaps marked: the arm reaching behind the robot into the lidar's plane is marked
        as an obstacle, and once the robot drove forward those marks stayed behind it (the arm itself shadows them
        from the lidar), so Nav2 refused to back up and the robot got stuck leaving the rack. The lidar marks the
        real obstacles again within a scan."""
        from nav2_msgs.srv import ClearEntireCostmap
        for name in ('local_costmap/clear_entirely_local_costmap', 'global_costmap/clear_entirely_global_costmap'):
            cli = self.node.create_client(ClearEntireCostmap, name)
            if cli.wait_for_service(timeout_sec=5):
                self.wait(cli.call_async(ClearEntireCostmap.Request()), 10)
            self.node.destroy_client(cli)
        self.spin(1.0)                    # fresh scans in

    def footprint(self, points):
        """tell both of Nav2's costmaps the robot's outline (base_link x, y points); they keep the last one"""
        from geometry_msgs.msg import Point32, Polygon
        if not hasattr(self, 'fp_pubs'):
            self.fp_pubs = [self.node.create_publisher(Polygon, f'{c}/footprint', 10)
                            for c in ('local_costmap', 'global_costmap')]
        msg = Polygon(points=[Point32(x=float(x), y=float(y), z=0.0) for x, y in points])
        for _ in range(10):
            for p in self.fp_pubs:
                p.publish(msg)
            rclpy.spin_once(self.node, timeout_sec=0.1)

    def brake(self, on, park=False):
        """Brake on (hard: nothing moves the robot) or off. park=True: the park brake instead, which holds the robot
        while it stands but lets drive commands through (another robot's traffic guard may ask it to back away)."""
        srv = self.park_srv if park else self.brake_srv
        if not srv.wait_for_service(timeout_sec=10):
            raise RuntimeError('no parking_brake service')
        self.wait(srv.call_async(SetBool.Request(data=on)), 10)

    def vacuum(self, on):
        if not self.valve.wait_for_service(timeout_sec=10):
            raise RuntimeError('no suction/set_vacuum service')
        self.wait(self.valve.call_async(SetBool.Request(data=on)), 10)


def towards(points):
    """step times for a straight line ending at the box or the floor: quick, the last 3 steps slower"""
    return [LINE_STEP] * max(0, len(points) - 3) + [LAST_STEPS] * min(3, len(points))


def planning(f, *args):
    """f(*args), with its time added to TIMES['plan_s']"""
    t0 = time.time()
    try:
        return f(*args)
    finally:
        TIMES['plan_s'] += time.time() - t0


def straight(kin, start_q, frm, to, steps):
    """IK points along the straight line from tool pose `frm` to `to` (only the position changes)."""
    out, q = [], start_q
    for i in range(1, steps + 1):
        t = frm.copy()
        t[:3, 3] = frm[:3, 3] + (to[:3, 3] - frm[:3, 3]) * i / steps
        q = kin.ik(t, q)
        if q is None:
            return None
        out.append(q)
    return out




def wrapped(kin, q, ref):
    """q with each joint moved by whole turns to the angle nearest ref (within the joint limits)"""
    q = np.array(q, float)
    for i in range(6):
        k = np.round((ref[i] - q[i]) / (2 * math.pi))
        if kin.lo[i] <= q[i] + k * 2 * math.pi <= kin.hi[i]:
            q[i] += k * 2 * math.pi
    return q


def solutions(kin, target, ref):
    """IK solutions for the tool pose `target` from several seeds, wrapped near `ref`, nearest first"""
    out = []
    if not kin.within_reach(target):
        return out
    # start guesses: 12 shoulder turns x 3 arm bends (with one bend only, good poses for big boxes were missed)
    for seed_pan in np.linspace(-math.pi, math.pi, 12, endpoint=False):
        for seed in ([-1.2, 1.5, -1.9, -1.57, 0.0], [-1.8, 2.2, -2.0, -1.57, 0.0], [-0.9, 1.0, -1.6, -1.57, 0.0]):
            q = kin.ik(target, [seed_pan] + seed)
            if q is None:
                continue
            q = wrapped(kin, q, ref)        # (compared after wrapping: before, one pose came back many times)
            if not any(np.abs(q - o).max() < 0.05 for o in out):
                out.append(q)
    return sorted(out, key=lambda q: np.abs(q - ref).sum())


class Task:
    """One robot, one box: the geometry shared by picking, carrying and placing (all in base_link)."""

    def __init__(self, arm, box):
        self.arm, self.kin, self.box = arm, arm.kin, box
        self.robot_name = arm.robot_name
        self.world_base = gz_pose(arm.robot) @ self.kin.pose('base_link', base=self.kin.root)
        self.size, self.mass = gz_box_info(box)
        self.long_side, self.short_side, self.height = max(self.size[:2]), min(self.size[:2]), self.size[2]
        self.hx, self.hy = OUTLINE.get(self.robot_name, (0.3, 0.2))
        self.floor = (np.linalg.inv(self.world_base) @ np.append(self.world_base[:3, 3] * [1, 1, 0], 1))[2]
        self.lidar = max(self.kin.pose(l)[2, 3] for l in self.kin.joint_of if 'laser' in l)
        # top of the robot's body where the arm works (the Jackal's lidar stands on a tower at its front)
        self.body_top = min(self.lidar, self.kin.pose('arm_base_link')[2, 3])
        if not hasattr(self, 'grip'):
            self.grip = None     # the held box in the tool frame (centre, half sizes), None: hanging under the plate
        self.read_box()

    def relocate(self):
        """read where the robot and the box are again (after the robot drove); the grip stays"""
        self.world_base = gz_pose(self.arm.robot) @ self.kin.pose('base_link', base=self.kin.root)
        self.read_box()

    def grip_from(self, tool):
        """remember how the box sits on the plate: its centre and half sizes along the tool axes, from the tool
        pose and the box's pose (both in base_link)"""
        g = self.grip_T = np.linalg.inv(tool) @ self.frame
        self.grip = (g[:3, 3].copy(), np.abs(g[:3, :3]) @ (np.array(self.size) / 2))

    def held(self):
        """(centre, half sizes) of the held box along the tool axes"""
        if self.grip is not None:
            return self.grip
        return (np.array([0.0, 0.0, PLATE + self.height / 2]),
                np.array([self.long_side / 2, self.short_side / 2, self.height / 2]))

    def read_box(self):
        """the box now: its frame, the centre of its top face and its longer side"""
        b = self.frame = np.linalg.inv(self.world_base) @ gz_pose(self.box)
        self.top = b[:3, 3] + b[:3, 2] * self.height / 2
        self.long_axis = b[:3, 0] if self.size[0] >= self.size[1] else b[:3, 1]
        return self.top

    def tool_at(self, point, x_axis):
        """arm_tool0 pose with the plate face at `point`, cups down, plate x along `x_axis`"""
        z = np.array([0.0, 0.0, -1.0])
        x = np.asarray(x_axis, float) - z * np.dot(x_axis, z)
        x /= np.linalg.norm(x)
        t = np.eye(4)
        t[:3, :3] = np.column_stack([x, np.cross(z, x), z])
        t[:3, 3] = point - z * PLATE
        return t

    def arm_clear_of_box(self, q, plate=True):
        """no part of the arm (and with plate, of the gripper plate) inside the standing box or CLEARANCE above it"""
        inv = np.linalg.inv(self.frame)
        half = np.array(self.size) / 2 + CLEARANCE
        pts = [self.kin.pose(l, q)[:3, 3] for l in ARM_LINKS]
        pts = [a + (b - a) * s for a, b in zip(pts, pts[1:]) for s in np.linspace(0, 1, 6)]
        if plate:
            m = self.kin.tool(q)
            pts += [(m @ np.array([cx, cy, cz, 1]))[:3] for cx in (-0.15, 0, 0.15) for cy in (-0.2, 0, 0.2)
                    for cz in (0.0, PLATE)]
        return all(not (np.abs((inv @ np.append(p, 1))[:3]) <= half).all() for p in pts)

    def off_racks(self, q, own=None, room=RACK_ROOM):
        """no part of the arm, as thick as it is, inside or within `room` of any rack (racks counted as filled).
        `own`: the rack being worked on, checked for the upper arm and the forearm only (the wrist and the plate
        have to go close to it: Shelf.clear). husky1 swung a box over itself with its wrist 13 cm inside the rack
        across the 2 m aisle: the joints were forced 11 cm apart and, once released, threw the robot onto the
        racks (H08 2026-12-16, H12 2026-12-23: its odometry then read 54 m off). And the elbow swinging in to the
        box dug into the box and its shelf: the box was pushed 6 to 10 cm in."""
        pts, thick, wrist = [], [], []
        ends = {'arm_upper_arm_link': 'arm_forearm_link', 'arm_forearm_link': 'arm_wrist_1_link'}
        for link, r in ARM_THICK.items():
            m, end = self.kin.pose(link, q), self.kin.pose(ends[link], q)[:3, 3]
            side = m[:3, 2] * self.kin.beside[link]
            for s in np.linspace(0, 1, 8):
                pts.append(m[:3, 3] + side + (end - m[:3, 3]) * s)
                thick.append(r)
                wrist.append(False)
        tool = self.kin.tool(q)
        _, half, _ = PLATE_CUPS[PLATE_OF_ARM[self.kin.arm_type()]]
        for p in ([self.kin.pose(l, q)[:3, 3] for l in ARM_LINKS[2:]]
                  + [(tool @ np.array([cx, cy, PLATE, 1]))[:3] for cx in (-0.15, 0.15) for cy in (-half / 2, half / 2)]):
            pts.append(p)
            thick.append(WRIST_THICK if len(pts) <= 19 else 0.0)
            wrist.append(True)
        world = (self.world_base[:3, :3] @ np.array(pts).T).T + self.world_base[:3, 3]
        thick, wrist = np.array(thick), np.array(wrist)
        for name, (lo, hi) in self.racks().items():
            if abs(self.world_base[0, 3] - (lo[0] + hi[0]) / 2) > (hi[0] - lo[0]) / 2 + 2.5 or \
                    abs(self.world_base[1, 3] - (lo[1] + hi[1]) / 2) > (hi[1] - lo[1]) / 2 + 2.5:
                continue                                                  # out of the arm's reach
            gap = np.linalg.norm(np.maximum(np.maximum(np.array(lo) - world, world - np.array(hi)), 0.0), axis=1)
            if (gap < thick + room)[~wrist if name == own else slice(None)].any():
                return False
        return True

    def off_box(self, q, box=None):
        """the upper arm and the forearm, as thick as they are, BOX_ROOM away from the box standing on its shelf
        (`box`: where it stands in base_link, when it is not where it was last measured)"""
        ends = {'arm_upper_arm_link': 'arm_forearm_link', 'arm_forearm_link': 'arm_wrist_1_link'}
        to_box, half = np.linalg.inv(self.frame if box is None else box), np.array(self.size) / 2
        for link, r in ARM_THICK.items():
            m, end = self.kin.pose(link, q), self.kin.pose(ends[link], q)[:3, 3]
            side = m[:3, 2] * self.kin.beside[link]
            pts = np.array([m[:3, 3] + side + (end - m[:3, 3]) * s for s in np.linspace(0, 1, 12)])
            away = np.abs((to_box[:3, :3] @ pts.T).T + to_box[:3, 3]) - half
            if (np.linalg.norm(np.maximum(away, 0.0), axis=1) < r + BOX_ROOM).any():
                return False
        return True

    def off_racks_at(self, q, bases):
        """off_racks with the robot at each of `bases` (base_link in the world)"""
        here = self.world_base
        try:
            for self.world_base in bases:
                if not self.off_racks(q):
                    return False
            return True
        finally:
            self.world_base = here

    def racks(self):
        if not hasattr(self, '_racks'):
            try:
                from warehouse_nav.racks import Racks
                self._racks = Racks().outlines()
            except ImportError:           # no rack model (as in Shelf): nothing to check against
                self._racks = {}
        return self._racks

    def held_box_points(self, q):
        """corners and edge middles of the held box (by default hanging under the plate, its long side along x)"""
        m = self.kin.tool(q)
        c, e = self.held()
        return [(m @ np.append(c + e * [sx, sy, sz], 1))[:3]
                for sx in (-1, 0, 1) for sy in (-1, 0, 1) for sz in (-1, 1)]

    def held_box_clear(self, q, floor_margin=0.03):
        """the carried box is above the floor, not in the robot's body (its outline up to the lidar), and not
        touching the arm's own links (a box pressed against the arm makes its joints push against it)"""
        for p in self.held_box_points(q):
            if p[2] < self.floor + floor_margin:
                return False
            if abs(p[0]) <= self.hx + 0.05 and abs(p[1]) <= self.hy + 0.05 and p[2] <= self.lidar + 0.05:
                return False
        inv = np.linalg.inv(self.kin.tool(q))
        c, e = self.held()
        pts = [self.kin.pose(l, q)[:3, 3] for l in ['arm_base_link', 'arm_shoulder_link'] + ARM_LINKS[:3]]
        for a, b in zip(pts, pts[1:]):
            for s in np.linspace(0, 1, 8):
                p = (inv @ np.append(a + (b - a) * s, 1))[:3]      # in the tool frame
                if (np.abs(p - c) <= e + (CLEARANCE if self.grip is None else SIDE_CLEARANCE)).all():
                    return False
        return True

    def path_clear(self, q0, q1, check, n=21):
        return all(check(np.asarray(q0) + (np.asarray(q1) - q0) * s) for s in np.linspace(0, 1, n))

    def approach(self, q):
        """Joint waypoints from the tuck pose (turned to q's pan) to q that keep arm and plate clear of the box:
        straight there, or in two stages (shoulder and elbow first, then the wrists; or the other way round).
        None if none is clear."""
        start = np.array([q[0]] + TUCK)
        arm_first = np.concatenate([q[:3], start[3:]])
        wrists_first = np.concatenate([start[:3], q[3:]])
        for via in ([], [arm_first], [wrists_first]):
            points = [start] + via + [q]
            if all(self.path_clear(a, b, self.arm_clear_of_box) for a, b in zip(points, points[1:])):
                return [list(p) for p in points[1:]]
        return None

    def carry_behind_targets(self):
        """tool poses holding the box low just behind the robot (for arms that cannot lift it over the robot)"""
        x = -(self.hx + BEHIND_GAP + self.long_side / 2)
        z = self.floor + CARRY_LOW + self.height
        for xa in ([1, 0, 0], [-1, 0, 0]):
            yield self.tool_at(np.array([x, 0.0, z]), xa)

    def on_plate(self, q, tol=0.03):
        """The box hangs on the gripper: the centre of its upper face is at the cup faces (within `tol` along the
        gripper's axis) and under the plate (from the arm's measured joints and the box's true pose in Gazebo).
        Unlike the vacuum, this holds even when some cups have lost their seal but the others carry the box."""
        self.read_box()
        g = np.linalg.inv(self.kin.tool(q)) @ self.frame            # the box in the tool frame (z = towards the cups)
        c, e = g[:3, 3], np.abs(g[:3, :3]) @ (np.array(self.size) / 2)
        self.plate_offset = (f'box face nearest the plate at z {c[2] - e[2]:.3f} in the gripper frame, centre '
                             f'{np.round(c, 3).tolist()}, cup faces at z {PLATE}')
        return abs(c[2] - e[2] - PLATE) < tol and abs(c[0]) < e[0] and abs(c[1]) < e[1]

    def side_grip(self, q):
        """True if the plate stands upright (a box taken from a shelf, held by its front face)"""
        return self.kin.tool(q)[2, 2] > -0.7

    def outside_outline(self, q):
        """the box held at q is entirely outside the robot's outline"""
        return not any(abs(p[0]) <= self.hx and abs(p[1]) <= self.hy for p in self.held_box_points(q))

    def carry_behind_footprint(self, q):
        """the robot's outline, grown by the box hanging at q (with 2 cm to spare)"""
        pts = np.array(self.held_box_points(q))
        x0, x1 = min(-self.hx, pts[:, 0].min() - 0.02), max(self.hx, pts[:, 0].max() + 0.02)
        y0, y1 = min(-self.hy, pts[:, 1].min() - 0.02), max(self.hy, pts[:, 1].max() + 0.02)
        return [(x1, y1), (x1, y0), (x0, y0), (x0, y1)]

    def footprint(self):
        return [(self.hx, self.hy), (self.hx, -self.hy), (-self.hx, -self.hy), (-self.hx, self.hy)]

    def carry_targets(self):
        """tool poses holding the box over the robot: inside its outline, its bottom LIDAR_CLEAR above the lidar"""
        face_z = self.lidar + LIDAR_CLEAR + self.height
        free_x = self.hx - 0.02 - self.long_side / 2
        if free_x < 0 or self.short_side / 2 > self.hy - 0.02:
            raise RuntimeError(f'a {self.long_side:.2f} x {self.short_side:.2f} m box does not fit inside the '
                               f'robot\'s outline ({2 * self.hx:.2f} x {2 * self.hy:.2f} m) to carry it')
        # front first: the arm stands on the rear of the robot
        for cx in sorted(np.arange(-free_x, free_x + 1e-6, max(free_x / 4, 0.01)), reverse=True):
            for xa in ([1, 0, 0], [-1, 0, 0]):
                yield self.tool_at(np.array([cx, 0.0, face_z]), xa)


def note(arm, task, trace, stage, on):
    """where the box is and where the cup faces really are (measured joints), after a move"""
    if not on:
        return
    arm.spin(0.5)
    b = gz_pose(task.box)
    face = (arm.kin.tool(arm.joints()) @ np.array([0, 0, PLATE, 1]))[:3]
    tilt = math.degrees(math.acos(min(1.0, abs(b[2, 2]))))
    r = gz_pose(arm.robot)
    trace.append(f'{stage}: robot x y yaw {r[0, 3]:.3f} {r[1, 3]:.3f} {math.atan2(r[1, 0], r[0, 0]):.3f}; '
                 f'box x y z {b[0, 3]:.3f} {b[1, 3]:.3f} {b[2, 3]:.3f} tilt {tilt:.0f} deg; '
                 f'cup face {np.round(face, 3).tolist()}; vacuum {arm.state.get("vacuum", 0.0):.0f} kPa')


def plan_approach(kin, task):
    """(q_above, plate axis, approach height, joint waypoints there) for picking the box from above, or None:
    every IK solution, shortest move from the tuck pose first; the first one whose joint move from tuck and whose
    straight way down keep the arm (and on the way there the plate) clear of the box"""
    top = task.top
    # the short UR3e reaches its boxes from 0.30 m at most: the higher ones first only cost time (14 s)
    highs = sorted(HIGHS, key=lambda h: h > 0.30) if kin.arm_type() == 'ur3e' else HIGHS
    for high in highs:
        for xa in (task.long_axis, -task.long_axis):
            target = task.tool_at(top + [0, 0, high], xa)
            for q in solutions(kin, target, [0.0] + TUCK):
                way_down = straight(kin, q, target, task.tool_at(top + [0, 0, HOVER], xa), 12)
                if way_down is None or not all(task.arm_clear_of_box(qq, plate=False) for qq in way_down):
                    continue
                way_there = task.approach(q)
                if way_there is not None:
                    return q, xa, high, way_there
    return None


def stand_off_move(task):
    """How far the robot must drive (+ away from the box, - towards it) so the box is at a good distance from it:
    a tall box at TALL_GAP; another box no further than NEAR_GAP (a box the robot put down itself is AWAY_M
    further: too far for the UR3e, and too far for the UR5e to swing it over the robot). 0 if the box is
    already at a good distance, or not in front of or behind the robot."""
    b = task.frame[:3, 3]
    if abs(b[1]) > task.hy:                               # beside the robot: driving along it would not help
        return 0.0
    half = abs(task.frame[0, 0]) * task.size[0] / 2 + abs(task.frame[0, 1]) * task.size[1] / 2   # along the robot
    gap = abs(b[0]) - half - task.hx                    # between the robot's end and the box
    if gap > 0.8 and task.height < TALL_BOX:            # not a box next to the robot: do not drive towards it
        return 0.0
    smallest, largest, wanted = TALL_GAP if task.height >= TALL_BOX else NEAR_GAP
    return 0.0 if smallest <= gap <= largest else wanted - gap


def plan_carry(kin, task, top, xa, up, lift):
    """(moves, where) from the lifted pose `up[-1]` to the carry pose: over the robot (straight up until the box
    clears it, then over it); if the arm does not reach that high (the short UR3e), low behind the robot.
    moves = [(points, min_step), ...]; (None, None) if there is no carry pose."""
    lifted = task.tool_at(top + [0, 0, lift], xa)
    raise_to = max(task.lidar + LIDAR_CLEAR + task.height + 0.05, top[2] + lift)
    raised = straight(kin, up[-1], lifted, task.tool_at(np.append(top[:2], raise_to), xa), 8)
    if raised is not None:
        for target in task.carry_targets():
            q = next((q for q in solutions(kin, target, raised[-1])[:4]
                      if task.path_clear(raised[-1], q, task.held_box_clear)), None)
            if q is not None:
                return [(raised, LINE_STEP), ([list(q)], 1.5)], 'over'
    if task.held_box_clear(up[-1]) and task.outside_outline(up[-1]):
        return [], 'behind'          # already hanging clear behind the robot: carry it as it is
    for target in task.carry_behind_targets():
        q = next((q for q in solutions(kin, target, up[-1])[:4]
                  if task.path_clear(up[-1], q, task.held_box_clear)), None)
        if q is not None:
            return [([list(q)], 1.5)], 'behind'
    return None, None


# ---------------------------------------------------------------- boxes on rack shelves (front-face grip)
class NotReachable(RuntimeError):
    """a box this robot does not pick (status NOT_REACHABLE): another level, too deep, or no arm pose for it"""


def extent(rot, size, u):
    """half the size of a box (rotation `rot`, sizes `size`) along the direction u"""
    return sum(abs(np.dot(u, rot[:3, i])) * size[i] / 2 for i in range(3))


def rot_z(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])


class Shelf:
    """The rack shelf a box stands on, seen from the robot (base_link): the rack face (a point on it and its
    outward normal n, towards the aisle), the shelf top and the underside of the board above."""

    def __init__(self, task, where=None):
        """the shelf the box stands on, or `where` (as Racks.shelf_of gives it: placing a box onto a shelf)"""
        try:
            from warehouse_nav.racks import Racks, from_rack, to_rack
        except ImportError:
            # warehouse_navigation's rack model; not a package dependency (navigation already needs this package)
            raise NotReachable('no rack model (warehouse_navigation not installed)')
        self.task = task
        racks = Racks()
        if where is None:
            w = task.world_base @ task.frame
            where = racks.shelf_of(w[0, 3], w[1, 3], w[2, 3] - task.height / 2)
        self.where = where
        if where is None:
            raise NotReachable(f'{task.box} is not standing on a rack shelf')
        self.racks_rack = racks.racks[where['rack']]
        self.from_rack = from_rack
        self.to_rack = to_rack
        self.update()

    def update(self):
        """the rack in base_link again (after the robot moved)"""
        t, r, where = self.task, self.racks_rack, self.where
        inv = np.linalg.inv(t.world_base)
        # Face the aisle the robot is in. Deep boxes near the rack centre flip shelf_of side with a few cm of
        # slide (C-086 spans almost the full depth), which pointed out_yaw into the rack and made MiR face the
        # wrong way (box_x > 0) while yaw_err looked fine.
        xl_r, _ = self.to_rack(r, float(t.world_base[0, 3]), float(t.world_base[1, 3]))
        self.side = 1 if xl_r >= 0 else -1
        n_w = np.array([math.cos(r['yaw']), math.sin(r['yaw']), 0.0]) * self.side
        fx, fy = self.from_rack(r, self.side * r['depth'] / 2, where['y_in_rack'])
        self.n = inv[:3, :3] @ n_w
        self.n[2] = 0.0
        self.n /= np.linalg.norm(self.n)
        self.face = (inv @ np.array([fx, fy, t.world_base[2, 3], 1.0]))[:3]
        base_z = t.world_base[2, 3]
        self.top = where['shelf_top'] - base_z
        self.ceiling = None if where['clear_above'] is None else self.top + where['clear_above']
        self.depth = 2 * extent(t.frame, t.size, self.n)        # the box, front to back
        self.width = 2 * extent(t.frame, t.size, np.cross([0, 0, 1.0], self.n))

    def out(self, p):
        """how far the point p is in front of the rack face (negative: inside the rack)"""
        return float(np.dot(p[:2] - self.face[:2], self.n[:2]))

    def gap(self):
        """between the robot's rear and the rack face, along the rack's normal"""
        return self.out(np.array([-self.task.hx, 0.0, 0.0]))

    def side_error(self):
        """how far the box is to the robot's left along the rack face (m; negative: to its right)"""
        side = np.cross([0, 0, 1.0], self.n)
        return float(np.dot(self.task.frame[:2, 3], side[:2]))

    def out_yaw(self):
        """the world yaw of facing straight out of the rack (along its outward normal)"""
        r = self.racks_rack
        yaw = r['yaw'] + (0.0 if self.side > 0 else math.pi)
        return math.atan2(math.sin(yaw), math.cos(yaw))

    def yaw_error(self):
        """how far the robot is turned from facing straight out of the rack (rad, + = it should turn left)"""
        return math.atan2(self.n[1], self.n[0])

    def plate_spots(self, plate):
        """(which plate axis is upright, height of the plate centre, cups on the face): the plate clear of the
        board below and the one above, nearest the middle of the box face, at least MIN_CUPS cups on the face"""
        a, b, cups = PLATE_CUPS[plate]
        h, w = self.task.height, self.width
        out = []
        for upright in ('x', 'y'):
            v = (a if upright == 'x' else b) / 2
            lo = self.top + BOARD_MARGIN + v
            hi = (self.ceiling - BOARD_MARGIN - v) if self.ceiling is not None else lo + 1.0
            for zc in sorted(np.arange(lo, hi + 1e-6, 0.01), key=lambda z: abs(z - (self.top + h / 2))):
                on = sum(1 for cx, cy in cups
                         for cv, ch in [(cx, cy) if upright == 'x' else (cy, cx)]
                         if self.top + CUP_R <= zc + cv <= self.top + h - CUP_R and abs(ch) <= w / 2 - CUP_R)
                if on >= MIN_CUPS:
                    out.append((upright, zc, on))
                    break
        return sorted(out, key=lambda o: -o[2])

    def box_face(self):
        """(outward normal of the box's front face, half the box along it): the rack's normal, but the box's own when
        it stands turned (TURNED): square to the rack, the plate then touches a corner only and no cup seals"""
        axes = [self.task.frame[:3, i] * np.sign(self.task.frame[:3, i] @ self.n) for i in (0, 1)]
        i = int(np.argmax([a @ self.n for a in axes]))
        if TURNED[0] < math.acos(min(1.0, axes[i] @ self.n)) < TURNED[1]:
            n = np.array([axes[i][0], axes[i][1], 0.0]) / math.hypot(axes[i][0], axes[i][1])
            return n, self.task.size[i] / 2
        return self.n, self.depth / 2

    def tool_on_face(self, upright, zc, sign, out=0.0):
        """arm_tool0 pose with the cup faces HOVER (+ out) in front of the box's front face, cups into the rack"""
        t = self.task
        n, half = self.box_face()
        z = -n
        x = np.array([0.0, 0.0, sign]) if upright == 'x' else sign * np.cross([0, 0, 1.0], n)
        m = np.eye(4)
        m[:3, :3] = np.column_stack([x, np.cross(z, x), z])
        face = t.frame[:3, 3] + n * (half + HOVER + out)
        m[:3, 3] = np.array([face[0], face[1], zc]) - z * PLATE
        return m

    def pre_out(self, upright, zc, sign):
        """PRE_OUT, or as much more as keeps the whole plate APPROACH_MARGIN in front of the rack: a box pushed in and
        turned had a corner of the plate inside the rack there, so no arm pose was found"""
        m = self.tool_on_face(upright, zc, sign, out=PRE_OUT)
        half = PLATE_CUPS[PLATE_OF_ARM[self.task.kin.arm_type()]][1] / 2
        near = min(self.out((m @ np.array([cx, cy, PLATE, 1]))[:3]) for cx in (-0.15, 0.15) for cy in (-half, half))
        return PRE_OUT + max(0.0, APPROACH_MARGIN + 0.01 - near)

    def clear(self, q, plate=True, margin=0.03, body=True):
        """the arm (and the plate) in front of the rack face by `margin`, above the floor, out of the robot's body"""
        t = self.task
        pts = [t.kin.pose(l, q)[:3, 3] for l in ARM_LINKS] + [t.kin.tool(q)[:3, 3]]
        pts = [a + (b - a) * s for a, b in zip(pts, pts[1:]) for s in np.linspace(0, 1, 6)]
        if plate:
            m = t.kin.tool(q)
            half = PLATE_CUPS[PLATE_OF_ARM[t.kin.arm_type()]][1] / 2
            pts += [(m @ np.array([cx, cy, cz, 1]))[:3] for cx in (-0.15, 0, 0.15) for cy in (-half, 0, half)
                    for cz in (0.0, PLATE)]
        for p in pts:
            if self.out(p) < margin or p[2] < t.floor + 0.05:
                return False
            if body and abs(p[0]) <= t.hx + 0.03 and abs(p[1]) <= t.hy + 0.03 and p[2] < t.body_top + 0.04:
                return False
        return True


def plan_shelf_grip(kin, task, shelf, clean=False):
    """(target, way there from tuck, way in, lift) for the front-face grip, or None. The first one whose swing keeps
    the whole arm off the racks (Task.off_racks), on the way and while it holds the box, and off the box (Task.off_box),
    else off the racks only, else the first one that Shelf.clear allows. clean=True: only the first kind."""
    spare = near_box = leans = None
    for upright, zc, _ in shelf.plate_spots(PLATE_OF_ARM[kin.arm_type()]):
        for sign in (1, -1):
            target = shelf.tool_on_face(upright, zc, sign)
            pre = shelf.tool_on_face(upright, zc, sign, out=shelf.pre_out(upright, zc, sign))
            for q in solutions(kin, pre, [0.0] + TUCK)[:6]:
                if not shelf.clear(q):
                    continue
                way_in = straight(kin, q, pre, target, 6)
                if way_in is None or not all(shelf.clear(qq, plate=False, margin=0.0) for qq in way_in):
                    continue
                up = target.copy()
                up[2, 3] += SHELF_LIFT
                lift = straight(kin, way_in[-1], target, up, 2)
                if lift is None:
                    continue
                # the folded arm turning from forward (FRONT_PAN) to q's pan must stay clear of the rack
                if not all(shelf.clear(np.array([pan] + TUCK), body=False)
                           for pan in np.linspace(FRONT_PAN, q[0], 15)):
                    continue
                # from the tuck pose (turned to q's pan): straight there or in two stages, clear of the rack
                start = np.array([q[0]] + TUCK)
                for via in ([], [np.concatenate([q[:3], start[3:]])], [np.concatenate([start[:3], q[3:]])]):
                    points = [start] + via + [q]
                    if all(task.path_clear(a, b, lambda qq: shelf.clear(qq, body=False, margin=APPROACH_MARGIN),
                                           n=APPROACH_CHECKS)
                           for a, b in zip(points, points[1:])):
                        plan = target, [list(p) for p in points[1:]], way_in, lift
                        if all(task.path_clear(a, b, lambda qq: task.off_racks(qq, shelf.where['rack']), n=31)
                               for a, b in zip(points, points[1:])):
                            # and off the rack while it holds the box: husky1's upper arm leaned on it, and pulling
                            # D-038 out threw the robot onto the racks (H01, 2026-12-24)
                            held = all(task.off_racks(np.array(qq), shelf.where['rack']) for qq in (*way_in, *lift))
                            if held and all(task.path_clear(a, b, task.off_box, n=31)
                                            for a, b in zip(points, points[1:])):
                                return plan
                            if held:
                                near_box = near_box or plan
                            leans = leans or plan
                        spare = spare or plan
    return None if clean else near_box or leans or spare


def reaches_from(kin, task, shelf, gap):
    """is there a clean way to the box (plan_shelf_grip) once the robot has backed up straight to `gap` from the rack?"""
    here = task.world_base
    task.world_base = here.copy()
    task.world_base[:3, 3] += here[:3, :3] @ shelf.n * (gap - shelf.gap())
    try:
        task.read_box()
        shelf.update()
        return plan_shelf_grip(kin, task, shelf, clean=True) is not None
    finally:
        task.world_base = here
        task.read_box()
        shelf.update()


def held_targets(task, centre_of, rotations=(0.0, math.pi / 2, math.pi, -math.pi / 2)):
    """tool poses holding the (side-gripped) box upright, turned about the vertical by each of `rotations`,
    its centre at centre_of(half size along x, along y) (None: skip)"""
    for a in rotations:
        rot = np.eye(4)
        rot[:3, :3] = rot_z(a) @ task.frame[:3, :3]
        ex = extent(rot, task.size, [1.0, 0, 0])
        ey = extent(rot, task.size, [0, 1.0, 0])
        for c in centre_of(ex, ey):
            rot[:3, 3] = c
            yield rot @ np.linalg.inv(task.grip_T)


def plan_side_carry(kin, task, q_now, extra_check=None, own=None, bases=()):
    """(moves, where) to carry a side-gripped box: over the robot, else low behind it; (None, None) if neither. The
    first swing that keeps the arm off every rack (Task.off_racks: the one across the aisle too), else the first.
    With `bases` (where the robot drives next): only one that keeps the arm off every rack there too."""
    spare = None
    h = task.height / 2
    room = 0.0 if bases else RACK_ROOM          # swinging away from a rack may start closer to it than RACK_ROOM

    def over(ex, ey):
        free = task.hx - 0.02 - ex
        if free < 0 or ey > task.hy - 0.02:
            return []
        z_over = max(task.lidar + LIDAR_CLEAR, task.kin.pose('arm_base_link')[2, 3] + 0.28) + h
        return [np.array([cx, 0.0, z_over])
                for cx in sorted(np.arange(-free, free + 1e-6, max(free / 4, 0.01)), reverse=True)]

    def behind(ex, ey):     # as close as the arm brings it (the UR3e holds a box by its face 25 cm behind)
        return [np.array([-(task.hx + gap + ex), 0.0, task.floor + CARRY_LOW + h]) for gap in (BEHIND_GAP, 0.15, 0.25)]

    def ok(q):
        return task.held_box_clear(q) and (extra_check is None or extra_check(q))
    ways = (('over', over), ('behind', behind)) if kin.arm_type() != 'ur3e' else (('behind', behind),)  # too short
    # first straight up (a box just out of a rack is swung back into it otherwise), then to the carry pose
    here = kin.tool(q_now)
    starts = [([], q_now)]
    for rise in (0.10, 0.20):
        top = here.copy()
        top[2, 3] += rise
        way_up = straight(kin, q_now, here, top, 4)
        if way_up is not None and all(ok(qq) for qq in way_up):
            starts.append(([(way_up, LINE_STEP)], np.array(way_up[-1])))
    for where, centre_of in ways:
        for target in held_targets(task, centre_of):
            sols = solutions(kin, target, q_now)          # the slow part: once per target, for every start
            for first, q0 in starts:
                near = sorted((wrapped(kin, q, q0) for q in sols), key=lambda q: np.abs(q - q0).sum())[:4]
                for q in (q for q in near if ok(q) and task.off_racks_at(q, bases) and task.path_clear(q0, q, ok)):
                    plan = first + [([list(q)], 1.5)], where
                    if task.off_racks(q) and task.path_clear(q0, q, lambda qq: task.off_racks(qq, own, room), n=31):
                        return plan
                    spare = spare or (None if bases else plan)
        if spare:                        # over the robot before behind it, as before
            return spare
    if not bases and task.held_box_clear(q_now) and task.outside_outline(q_now):
        return [], 'behind'              # hanging clear behind the robot already: carry it as it is
    return None, None


def pick_shelf(arm, task, args, result, trace):
    """take the box off its rack shelf: grip its front face, lift it 1 cm, drive forward to pull it out, carry"""
    kin = arm.kin
    shelf = Shelf(task)
    w = shelf.where
    result['shelf'] = {'rack': w['rack'], 'level': w['level']}
    if w['level'] not in SHELF_LEVELS[kin.arm_type()]:
        raise NotReachable(f'{task.box} is on level {w["level"]}; the {kin.arm_type()} takes boxes from level '
                           f'{" or ".join(map(str, SHELF_LEVELS[kin.arm_type()]))}')
    if shelf.depth > SHELF_MAX_DEPTH:
        raise NotReachable(f'{task.box} is {shelf.depth:.2f} m deep: too deep to pull off the shelf by its front')
    if shelf.width > SHELF_MAX_WIDTH:
        raise NotReachable(f'{task.box} is {shelf.width:.2f} m wide: too wide to grip from the shelf')
    # Face out of the rack (rear to face). Avoid long prealign creeps: they make MiR casters crab sideways.
    # Turn whenever heading is off OR the box is in front (spawn/Nav2 often leave MiR facing the rack).
    arm.brake(False)
    try:
        if abs(shelf.yaw_error()) > 0.2 or float(task.frame[0, 3]) > 0.2:
            arm.turn_to(shelf.out_yaw())
            task.relocate()
            shelf.update()
        result['prealign'] = {
            'yaw_err': round(shelf.yaw_error(), 3),
            'box_x': round(float(task.frame[0, 3]), 3),
            'out_m': round(shelf.out(np.zeros(3)), 3),
            'pose': [round(v, 3) for v in arm.where()],
            'side': int(shelf.side),
        }
    except RuntimeError as err:
        result['prealign_note'] = str(err)
        task.relocate()
        shelf.update()
    if abs(shelf.yaw_error()) > 1.2 or shelf.out(task.frame[:3, 3]) > 0.05 or task.frame[0, 3] > 0.2:
        x, y, yaw = arm.where()
        raise NotReachable(f'the robot is not standing in front of {task.box} with its rear to the rack '
                           f'(drive to its shelf_ place first; yaw_err={shelf.yaw_error():+.2f} '
                           f'box_x={task.frame[0, 3]:+.2f} pose={x:.2f},{y:.2f},{yaw:.2f})')
    # fold the arm and turn it forward, over the robot, while still out in the aisle
    arm.brake(True)
    arm.move([[arm.joints()[0]] + TUCK, [FRONT_PAN] + TUCK])
    # face straight out of the rack, at SHELF_GAP from it (it arrives up to 0.5 m and 30 degrees off). These
    # small moves are driven directly (creep, rotate), with the room checked against the rack here.
    arm.brake(False)

    def refresh():
        task.relocate()
        shelf.update()
    corners = task.footprint()
    sweep = max(math.hypot(x, y) for x, y in corners)            # turning on the spot, folded arm over the robot
    turn_at = max(TURN_ROOM.get(task.robot_name, 1.0), sweep + 0.10)   # robot centre this far out of the rack
    result['moves'] = arm.moves                                   # filled in as the robot moves

    def room_to_turn():
        out_now = shelf.out(np.zeros(3))
        # MiR: do not fight outward along the rack normal — those creeps roll into the rack.
        if task.robot_name == 'mir':
            return
        if out_now < turn_at:                                     # out to where it can turn without touching
            try:
                arm.creep(turn_at - out_now, speed=0.18)
            except RuntimeError as err:
                result['room_to_turn_note'] = str(err)
            refresh()
    # No move along the rack: the arm reaches a box about 0.3 m to either side. Moving sideways means turning
    # 90 degrees and back, and a robot turning on the spot does not stay in place (its wheels skid; once a Husky
    # moved 0.57 m towards the rack in one turn and pushed a box 0.45 m deep into it). A box the arm cannot
    # reach from here is refused (NOT_REACHABLE: drive to its shelf_ place again).
    result['side_error_on_arrival_m'] = round(shelf.side_error(), 3)
    if abs(arm.yaw_off(shelf.out_yaw())) > SHELF_YAW_TOL / 2:
        room_to_turn()
        arm.turn_to(shelf.out_yaw())
        refresh()
    # Nav2 often stops 0.3-0.45 m short of a shelf_ place (it counts as close enough). Then move along the
    # rack: out to where the robot can turn, turn along the aisle, drive the error, turn back to face out.
    # Turning drifts the robot (see above): a 90 degree turn moved a Jackal ~0.22 m backwards (along its heading
    # before the turn), which undid the drive along the rack. So measure the first turn's backward shift and
    # drive that much further (the turn back shifts it back along the rack about as much); then measure again
    # and repeat. The turn back can lose more (a UR5e Husky lost 0.37-0.6 m each time): measure it, and the next
    # try drives that much further. The side limit below still holds.
    # MiR: skip 90° aisle slides when already within SHELF_SIDE_MAX — those turns make it crab and stall.
    lost = None                                               # m the last turn back lost along the rack
    side_fix_lim = SHELF_SIDE_MAX if task.robot_name == 'mir' else SHELF_SIDE_FIX.get(task.robot_name, 0.15)
    if 'line_up_closer_from_m' in result:
        side_fix_lim = LINE_UP_CLOSER[task.robot_name]
    for _ in range(3):
        e = shelf.side_error()
        if abs(e) <= side_fix_lim:
            break
        if abs(e) <= SIDE_REACH_PICK.get(task.robot_name, 0.0) and 'line_up_after_all' not in result:
            arm.brake(True, park=True)
            clean = planning(reaches_from, kin, task, shelf, SHELF_GAP[kin.arm_type()])
            arm.brake(False)
            if clean:
                result['no_line_up'] = round(e, 3)
                break
        room_to_turn()
        x0, y0, _ = arm.where()
        out = shelf.out_yaw()
        sign = 1.0 if e > 0 else -1.0
        arm.turn_to(out + sign * math.pi / 2)                 # facing along the rack, towards the box
        refresh()
        x1, y1, _ = arm.where()
        shift = -((x1 - x0) * math.cos(out) + (y1 - y0) * math.sin(out))     # backwards from facing out
        shift = min(max(shift if lost is None else lost, 0.0), 0.6)
        try:
            arm.creep(sign * shelf.side_error() + shift, speed=0.22)
        except RuntimeError as err:                           # blocked (another robot): measure where it got to
            result['line_up_note'] = str(err)
        refresh()
        x2, y2, h = arm.where()
        arm.turn_to(shelf.out_yaw())
        refresh()
        x3, y3, _ = arm.where()
        lost = -((x3 - x2) * math.cos(h) + (y3 - y2) * math.sin(h))      # backwards along the drive
        result.setdefault('line_up_lost_m', []).append(round(lost, 3))
    # a box standing deeper than flush with the rack face (pushed in, or put there by place_on_shelf: A-037 13 cm
    # in, H12 handover run 2026-12-23, then 'no arm pose' three times) is gripped from that much closer
    deep = min(max(0.0, -(shelf.out(task.frame[:3, 3]) + shelf.depth / 2) - DEEP_TOL), DEEP_MAX)
    result['box_deep_m'] = round(deep, 3)
    for _ in range(3):                                            # (the Jackal stopped 11 cm off once)
        gap_now = shelf.gap()
        target_gap = SHELF_GAP.get(task.robot_name, SHELF_GAP[kin.arm_type()])
        target_gap = max(target_gap - deep, min(target_gap, DEEP_GAP_MIN))
        move = target_gap - gap_now
        if abs(move) <= GAP_TOL.get(task.robot_name, 0.03):
            break
        # MiR outward creeps (+move) roll the wrong way into the rack — never command them.
        if task.robot_name == 'mir' and move > 0:
            result['gap_accept_close_m'] = round(gap_now, 3)
            break
        # MiR: do not creep closer than ~34 cm; vacuum seals fail when jammed against the face.
        if task.robot_name == 'mir' and move < 0 and gap_now + move < 0.34 - deep:   # (to the box face, not the rack)
            move = 0.34 - deep - gap_now
            if abs(move) <= GAP_TOL.get(task.robot_name, 0.03):
                break
        try:
            arm.creep(move, speed=0.10 if task.robot_name == 'mir' else 0.08)
        except RuntimeError as err:
            result['gap_creep_note'] = str(err)
            break
        refresh()
    result['gap_to_rack_m'] = round(shelf.gap(), 3)
    result['side_error_m'] = round(shelf.side_error(), 3)
    if abs(shelf.side_error()) > SHELF_SIDE_MAX:
        raise NotReachable(f'{task.box} is {shelf.side_error():+.2f} m to the side of the robot (at most '
                           f'{SHELF_SIDE_MAX} m): drive to its shelf_ place again')
    arm.brake(True, park=True)   # held while planning, also when no small move above parked it: husky1 rolled 4.6 cm
    refresh()                    # towards the rack meanwhile, and the arm then pushed the box (A-052, 2026-12-23)
    wake(task.box)
    task.read_box()
    best = planning(plan_shelf_grip, kin, task, shelf)
    if best is None:
        # one more try slightly closer if too far out (e.g. high shelf), else slightly further out.
        # MiR must not creep outward here — those moves roll into the rack and abort the pick.
        delta = -0.06 if shelf.gap() > 0.43 else (0.0 if task.robot_name == 'mir' else 0.06)
        if abs(delta) > 0.01:
            try:
                arm.creep(delta)
            except RuntimeError as err:
                result['replan_creep_note'] = str(err)
        refresh()
        result['gap_to_rack_m'] = round(shelf.gap(), 3)
        wake(task.box)
        task.read_box()
        best = planning(plan_shelf_grip, kin, task, shelf)
    if best is None and 'no_line_up' in result and 'line_up_after_all' not in result:
        result['line_up_after_all'] = True
        refresh()
        return pick_shelf(arm, task, args, result, trace)
    if best is None and 'line_up_closer_from_m' not in result and \
            abs(shelf.side_error()) > LINE_UP_CLOSER.get(task.robot_name, math.inf):
        result['line_up_closer_from_m'] = round(shelf.side_error(), 3)
        return pick_shelf(arm, task, args, result, trace)
    if best is None:
        raise NotReachable(f'no arm pose to grip {task.box} on its front face from here (it is '
                           f'{shelf.side_error():+.2f} m to the side: drive to its shelf_ place again)')
    target, way_there, way_in, lift = best

    arm.brake(True)
    note(arm, task, trace, 'planned', args.trace)
    stood = gz_pose(task.box)[:3, 3]
    arm.move([[way_there[0][0]] + TUCK])                                          # folded, turn to the box
    arm.move(way_there)                                                           # in front of the box
    note(arm, task, trace, 'in front', args.trace)
    pushed = float(np.linalg.norm(gz_pose(task.box)[:3, 3] - stood))
    if pushed > PUSHED and 'second_try' not in result:
        result['second_try'] = f'the arm pushed the box {pushed:.2f} m'
        arm.move(list(reversed(way_there))[1:] + [[way_there[0][0]] + TUCK])
        task.relocate()
        return pick_shelf(arm, task, args, result, trace)
    arm.move(way_in, min_step=towards(way_in))                                    # plate onto its face
    note(arm, task, trace, 'on face', args.trace)
    wake(task.box)                  # a resting box falls asleep again within seconds, and asleep it cannot be gripped
    z0 = gz_pose(task.box)[2, 3]
    arm.vacuum(True)
    arm.spin(VACUUM_S)
    # no seal yet (the stretched arm sags, the cups stop a few mm short): in by CREEP steps until they seal
    q_in = way_in[-1]
    for k in range(CREEP[1]):
        if arm.state.get('vacuum', 0.0) >= HOLD_KPA:
            break
        here = kin.tool(np.array(q_in))
        deeper = here.copy()
        deeper[:3, 3] += here[:3, 2] * CREEP[0]
        step = straight(kin, q_in, here, deeper, 1)
        if step is None:
            break
        wake(task.box)
        arm.move(step, min_step=LAST_STEPS)
        arm.spin(0.4)
        q_in = step[-1]
        result['crept_in_m'] = round((k + 1) * CREEP[0], 3)
    for _ in range(2):
        if arm.state.get('vacuum', 0.0) >= HOLD_KPA:
            break
        # still no seal: the box is further in than planned (it was pushed). In by the measured distance from
        # the cup faces to the box's face, if it is not far.
        task.read_box()
        here = kin.tool(np.array(q_in))
        g = np.linalg.inv(here) @ task.frame
        short = g[2, 3] - (np.abs(g[2, :3]) @ (np.array(task.size) / 2)) - PLATE
        result['plate_short_m'] = round(float(short), 3)
        if 0.0 < short < 0.15:
            deeper = here.copy()
            deeper[:3, 3] += here[:3, 2] * (short + 0.008)
            step = straight(kin, q_in, here, deeper, max(1, int(short / 0.02)))
            if step is not None:
                wake(task.box)
                arm.move(step, min_step=LAST_STEPS)
                arm.spin(VACUUM_S)
                q_in = step[-1]
                result['crept_in_m'] = round(result.get('crept_in_m', 0.0) + short + 0.008, 3)
            else:
                break
        else:
            break
    if q_in is not way_in[-1]:                    # lift from where the plate is now
        here = kin.tool(np.array(q_in))
        up = here.copy()
        up[2, 3] += SHELF_LIFT
        lift = straight(kin, q_in, here, up, 2) or lift
    result['vacuum_kpa_on_contact'] = round(arm.state.get('vacuum', 0.0), 1)
    arm.move(lift, min_step=LAST_STEPS)                                           # 2 cm up off the shelf
    arm.spin(0.3)
    rose = gz_pose(task.box)[2, 3] - z0
    result['box_rose_m'] = round(rose, 3)
    if not (arm.holding() and rose > 0.003):
        arm.move(list(reversed(lift))[1:] + [q_in] + ([way_in[-1]] if q_in is not way_in[-1] else []),
                 min_step=LAST_STEPS)
        arm.vacuum(False)
        arm.spin(RELEASE_S)
        arm.move(list(reversed(way_in))[1:] + [way_there[-1]], min_step=LINE_STEP)
        arm.move([[way_there[-1][0]] + TUCK, [TRAVEL[0]] + TUCK, TRAVEL])
        if 'second_try' not in result:          # again from where the box stands now
            result['second_try'] = 'the cups did not hold the box'
            task.relocate()
            return pick_shelf(arm, task, args, result, trace)
        result['status'] = 'NOT_HELD'
        return
    task.read_box()
    task.grip_from(kin.tool(arm.joints()))
    # pull it out: the robot drives forward, the arm holds still. As far as the box's back is inside the rack
    # (from its true pose: a box can stand deeper than its own depth), plus PULL_EXTRA; again if not out yet.
    def box_out():
        """how far the box's back is in front of the rack face (negative: still inside)"""
        return min(shelf.out((task.frame @ np.array([sx * task.size[0] / 2, sy * task.size[1] / 2, 0.0, 1.0]))[:3])
                   for sx in (-1, 1) for sy in (-1, 1))
    arm.brake(False)
    # Straight pull: face out first. MiR casters yank sideways if the heading is off while the box is loaded.
    if abs(arm.yaw_off(shelf.out_yaw())) > 0.04:
        try:
            arm.turn_to(shelf.out_yaw())
            refresh()
        except RuntimeError as e:
            result['pull_yaw_note'] = str(e)
    pull_speed = 0.06 if task.robot_name == 'mir' else 0.10
    for _ in range(3 if task.robot_name == 'mir' else 2):
        out = box_out()
        if out >= 0.01:
            break
        try:
            arm.creep(min(-out + PULL_EXTRA, 0.55 if task.robot_name == 'mir' else 1.0), speed=pull_speed)
        except RuntimeError as e:          # stopped early: fine if the box is out already
            result['pull_note'] = str(e)
            refresh()
            if box_out() >= 0.01:
                break
        refresh()
    arm.brake(True)
    arm.spin(0.5)
    refresh()                       # the robot's pose now it stands (read while it still rolled, the box looked 3 cm off)
    note(arm, task, trace, 'pulled out', args.trace)
    q = arm.joints()
    out = box_out()
    result['box_out_of_rack_m'] = round(out, 3)
    if out < 0.01:
        raise RuntimeError(f'could not pull the box out of the rack (the robot stopped with it {-out:.2f} m '
                           f'still in; it is still held)')
    if not (arm.holding() or task.on_plate(q)):   # as in place(): held if the vacuum or the box's pose says so
        result['status'] = 'DROPPED'
        result['error'] = f'the box came off the plate while pulling it out ({task.plate_offset})'
        return
    task.grip_from(kin.tool(q))
    up = gz_pose(task.box)[:3, 2]
    # to the carry pose, the box staying in front of the rack
    moves, where = planning(plan_side_carry, kin, task, np.array(q),
                            lambda qq: all(shelf.out(p) > 0.0 for p in task.held_box_points(qq)), shelf.where['rack'])
    if moves is None:
        raise RuntimeError('no carry pose for the box taken off the shelf (it is still held)')
    result['carry_off_racks'] = bool(not moves or task.off_racks(moves[-1][0][-1]))
    for points, step in moves:
        arm.move(points, min_step=max(step, SIDE_SWING_S / len(points)))
    if where == 'behind':
        arm.footprint(task.carry_behind_footprint(arm.joints()))
    arm.spin(0.5)
    note(arm, task, trace, 'carry', args.trace)
    result['carry'] = where
    tipped = math.degrees(math.acos(max(-1.0, min(1.0, float(up @ gz_pose(task.box)[:3, 2])))))
    if tipped > FLAT:
        raise RuntimeError(f'the box tipped over by {tipped:.0f} deg on the way to the carry pose (it is still held)')
    # back to the middle of the aisle, where there is room to turn and drive off (pulling the box out left the
    # robot's front close to the racks across a 2 m aisle; turning there it rubbed them and stalled)
    corners = task.carry_behind_footprint(arm.joints()) if where == 'behind' else task.footprint()
    sweep = max(math.hypot(x, y) for x, y in corners)          # what the robot sweeps turning on the spot
    task.relocate()
    shelf.update()
    # to where it can turn: back towards the rack, or forward when a box hanging behind sweeps far (at most
    # 0.8 m forward: the easy boxes' aisles are 2.5 m or wider)
    back = shelf.out(np.zeros(3)) - max(TURN_ROOM.get(task.robot_name, 1.0), sweep + 0.15)
    arm.clear_costmaps()
    if back > 0.03 or -0.8 <= back < -0.03:
        arm.brake(False)
        try:
            arm.creep(-back, speed=0.18)
            result['backed_to_aisle_m'] = round(back, 2)
        except RuntimeError as e:
            result['back_note'] = str(e)
        arm.brake(True)
    # MiR pull can leave the base on the wrong side of the face: drive out into the aisle before Nav2.
    task.relocate()
    shelf.update()
    room = shelf.out(np.zeros(3))
    if task.robot_name == 'mir' and room < 0.7:
        arm.brake(False)
        try:
            arm.turn_to(shelf.out_yaw())
            refresh()
            arm.creep(max(1.1 - shelf.out(np.zeros(3)), 0.2), speed=0.12)
            result['mir_aisle_recover_m'] = round(shelf.out(np.zeros(3)), 2)
        except RuntimeError as e:
            result['mir_aisle_note'] = str(e)
        arm.brake(True)
        task.relocate()
        shelf.update()
        room = shelf.out(np.zeros(3))
    # face along the aisle. Facing away from the rack, a goal beyond the rack made Nav2 back the robot straight
    # into it (it may drive backwards to get out of tight spots); along the aisle it drives off either way.
    # room to turn, its centre drifting a little. Backing off above stops a few mm short of sweep + 0.15, so allow
    # 4 cm: compared exactly, the Jackal with a box behind never turned, and once Nav2 could not get it going
    # towards a goal behind the rack (STALLED, "Optimizer fail to compute path")
    if room >= sweep + 0.15 - (0.12 if task.robot_name == 'mir' else 0.04):
        arm.brake(False)
        try:
            arm.turn_to(shelf.out_yaw() + math.pi / 2)
            result['turned_along_aisle'] = True
        except RuntimeError as e:
            result['turn_note'] = str(e)
        arm.brake(True)
        arm.clear_costmaps()
    else:
        result['turn_note'] = f'no room to turn along the aisle ({room:.2f} m from the rack, needs {sweep + 0.11:.2f})'
    result['vacuum_kpa_carrying'] = round(arm.state.get('vacuum', 0.0), 1)
    result['status'] = 'CARRYING' if arm.holding() else 'DROPPED'


def plan_side_place(kin, task, q_now):
    """(name, joint pose above the spot, joint points down to it) for putting a side-gripped box on the floor:
    straight down where it hangs if that is behind the robot, else behind, beside or in front of it"""
    h = task.height / 2
    z = task.floor + 0.01 + h                       # its centre when its bottom is 1 cm above the floor
    if task.outside_outline(q_now):
        here = kin.tool(q_now)
        bottom = min(p[2] for p in task.held_box_points(q_now))
        down = here.copy()
        down[2, 3] -= bottom - (task.floor + 0.01)
        way_down = straight(kin, q_now, here, down, 8)
        if way_down is not None:
            return 'where it hung', q_now, way_down
    carry_z = task.lidar + LIDAR_CLEAR + h + 0.05
    for name, spot in (('behind', lambda ex, ey: [-(task.hx + PLACE_GAP + ex), 0.0]),
                       ('left', lambda ex, ey: [0.0, task.hy + PLACE_GAP + ey]),
                       ('right', lambda ex, ey: [0.0, -(task.hy + PLACE_GAP + ey)]),
                       ('in front', lambda ex, ey: [task.hx + PLACE_GAP + ex, 0.0])):
        for floor_t in held_targets(task, lambda ex, ey: [np.array(spot(ex, ey) + [z])]):
            above = floor_t.copy()
            above[2, 3] += max(0.0, carry_z - z)
            for q in solutions(kin, above, q_now)[:4]:
                if not task.path_clear(q_now, q, task.held_box_clear):
                    continue
                way_down = straight(kin, q, above, floor_t, 14)
                if way_down is not None and all(task.held_box_clear(qq, floor_margin=0.0) for qq in way_down[:-1]):
                    return name, q, way_down
    return None


def place_side(arm, task, args, result, trace, q_now):
    """put a side-gripped box (taken from a shelf) down on the floor next to the robot, let go, fold the arm"""
    kin = arm.kin
    task.grip_from(kin.tool(q_now))
    best = planning(plan_side_place, kin, task, q_now)
    if best is None:
        raise RuntimeError('no place on the floor next to the robot the box can be put down without hitting it')
    result['placed'] = best[0]
    _, q_above, way_down = best
    arm.brake(True)
    if best[0] != 'where it hung':
        arm.move([list(q_above)], min_step=SIDE_SWING_S)
    arm.move(way_down, min_step=towards(way_down))
    note(arm, task, trace, 'down', args.trace)
    arm.vacuum(False)
    arm.spin(RELEASE_S)
    # back off the box face, then up, then fold
    here = kin.tool(np.array(way_down[-1]))
    off = here.copy()
    off[:3, 3] -= here[:3, 2] * 0.08
    way_off = planning(straight, kin, way_down[-1], here, off, 4) or []
    if way_off:
        arm.move(way_off, min_step=LINE_STEP)
        up = off.copy()
        up[2, 3] += 0.15
        way_up = planning(straight, kin, way_off[-1], off, up, 6)
        if way_up:
            arm.move(way_up, min_step=LINE_STEP)
            way_off = way_up
    last = way_off[-1] if way_off else way_down[-1]
    b = gz_pose(task.box)
    tilt = math.degrees(math.acos(min(1.0, abs(b[2, 2]))))
    result['box_on_floor'] = bool(abs(b[2, 3] - task.height / 2) < 0.03 and tilt < 5)
    result['box_at'] = [round(b[0, 3], 3), round(b[1, 3], 3), round(b[2, 3], 3)]
    arm.move([[last[0]] + TUCK, [TRAVEL[0]] + TUCK, TRAVEL])
    arm.footprint(task.footprint())
    result['status'] = 'PLACED' if result['box_on_floor'] else 'PLACED_BADLY'
    if result['placed'] in ('behind', 'where it hung'):
        arm.brake(False)
        try:
            arm.drive(AWAY_M, forward=True, wait_s=5)
            result['moved_away_m'] = AWAY_M
        except RuntimeError as e:
            result['moved_away_m'] = 0.0
            result['move_away_note'] = str(e)


# ---------------------------------------------------------------- putting a box onto a shelf
def shelf_behind(task, level):
    """(rack, where) for the shelf at `level` of the rack straight behind the robot (`where` as Racks.shelf_of,
    at the robot's position along the rack), or NotReachable"""
    try:
        from warehouse_nav.racks import Racks, from_rack, to_rack
    except ImportError:
        raise NotReachable('no rack model (warehouse_navigation not installed)')
    racks = Racks()
    wb = task.world_base
    name = None
    best = None                                           # the nearest rack face the robot stands in front of
    for n, r in racks.racks.items():                      # (from its position: it may stand a little turned)
        xl, yl = to_rack(r, wb[0, 3], wb[1, 3])
        d = abs(xl) - r['depth'] / 2 - task.hx            # its rear end to the face, if it faced out
        if abs(yl) <= r['length'] / 2 and -0.05 <= d <= 1.6 and (best is None or d < best[0]):
            best = (d, n)
    name = best[1] if best else None
    if name is None:
        raise NotReachable('no rack behind the robot (drive to a shelf_ place first: rear to the rack)')
    r = racks.racks[name]
    if level > len(r['shelf_tops']):
        raise NotReachable(f'{name} has no level {level}')
    xl, yl = to_rack(r, wb[0, 3], wb[1, 3])
    side = 1 if xl >= 0 else -1
    px, py = from_rack(r, side * (r['depth'] / 2 - 0.2), yl)
    where = racks.shelf_of(px, py, r['shelf_tops'][level - 1])
    if where is None:
        raise NotReachable(f'the robot is not in front of {name} (beyond its end?)')
    return r, where


def semantic_boxes():
    """every box as it stood at the start (maps/semantic.json, warehouse_navigation)"""
    try:
        from ament_index_python.packages import get_package_share_directory
        path = os.path.join(get_package_share_directory('warehouse_navigation'), 'maps', 'semantic.json')
    except Exception:   # noqa: BLE001
        raise NotReachable('no warehouse_navigation maps/semantic.json (which boxes are on the shelves)')
    import yaml
    return yaml.safe_load(open(path))


def shelf_of_spot(task, spot, levels):
    """(rack, where) of the shelf place asked for: where the box `spot` stood at the start. The nearest rack
    (shelf_behind) can be the one across a 2 m aisle: mir1, standing along it, put A-042 there, 'PLACED'."""
    from warehouse_nav.racks import Racks, to_rack
    e = semantic_boxes().get(spot)
    if e is None:
        raise NotReachable(f'no shelf place {spot}')
    p, racks = e['position'], Racks()
    where = racks.shelf_of(p['x'], p['y'], p['z'] - e['physical_dimensions']['height_z'] / 2)
    if where is None or where['level'] not in levels:
        raise NotReachable(f'the place of {spot} is not on a shelf this arm reaches')
    r = racks.racks[where['rack']]
    xl, yl = to_rack(r, task.world_base[0, 3], task.world_base[1, 3])
    out, along = xl * where['side'] - r['depth'] / 2, yl - where['y_in_rack']
    if not (0.0 < out <= 2.0 and abs(along) <= 1.0):
        raise NotReachable(f'the robot is not in front of the place of {spot} ({out:.2f} m from the rack, '
                           f'{along:+.2f} m along it): drive to shelf_{spot} first')
    return r, where


def shelf_boxes(task, rack, where):
    """(lo, hi) along the rack (its frame's y) of every box standing on this shelf, this side, near the robot,
    now: the boxes that stood there at the start (maps/semantic.json), where Gazebo says they are now"""
    from warehouse_nav.racks import to_rack
    db = semantic_boxes()
    wb = task.world_base
    _, y_robot = to_rack(rack, wb[0, 3], wb[1, 3])
    u = np.array([-math.sin(rack['yaw']), math.cos(rack['yaw']), 0.0])        # the rack's y axis in the world
    out = []
    for name, e in db.items():
        if e.get('model_type') != 'labeled_box' or name == task.box:
            continue
        p = e['position']
        xl, yl = to_rack(rack, p['x'], p['y'])
        if abs(xl) > rack['depth'] / 2 or xl * where['side'] < 0 or abs(yl - y_robot) > 1.5:
            continue
        b = gz_pose(name)                                                      # where it is now
        size = [e['physical_dimensions'][k] for k in ('width_x', 'length_y', 'height_z')]
        xl, yl = to_rack(rack, b[0, 3], b[1, 3])
        if abs(xl) > rack['depth'] / 2 or xl * where['side'] < 0 \
                or abs(b[2, 3] - size[2] / 2 - where['shelf_top']) > 0.05:
            continue                                                           # not on this shelf any more
        half = extent(b, size, u)
        out.append((yl - half, yl + half))
    return out


def placed_box(task, shelf, s):
    """(box pose, tool pose, depth, width), base_link, for the held box standing upright on the shelf, SHELF_LIFT
    above it, the face it is held by PLACE_PROUD in front of the rack face (the plate outside), s m along the rack from
    straight behind the robot"""
    a = task.grip_T[:3, 2]                          # the box's up axis, in the tool frame
    ax, ay = a[0] / math.hypot(a[0], a[1]), a[1] / math.hypot(a[0], a[1])
    up, n = np.array([0.0, 0.0, 1.0]), shelf.n
    t = np.cross(up, n)
    tool = np.eye(4)
    tool[:3, :3] = np.column_stack([ax * up - ay * t, ay * up + ax * t, -n])   # its z into the rack, box upright
    box = np.eye(4)
    box[:3, :3] = tool[:3, :3] @ task.grip_T[:3, :3]
    depth, width = 2 * extent(box, task.size, n), 2 * extent(box, task.size, t)
    c = shelf.face + n * (PLACE_PROUD - depth / 2) + t * (np.dot(-shelf.face, t) + s)
    c[2] = shelf.top + SHELF_LIFT + task.height / 2
    box[:3, 3] = c
    tool[:3, 3] = c - tool[:3, :3] @ task.grip_T[:3, 3]
    return box, tool, depth, width


def plan_shelf_place(kin, task, shelf_now, shelf_end, q_now, offsets, free, why):
    """(s, q, way there, down, off, fold) to put the held box onto the shelf, or None (`why` counts the reasons).
    The arm holds still at q while the robot backs up by the difference between shelf_now (where it stands: the
    box at q in front of the rack) and shelf_end (where it ends: the box at q on the shelf); everything after
    that is checked there."""
    def no(reason):
        why[reason] = why.get(reason, 0) + 1

    def before(qq):    # the robot where it stands: box and arm in front of the rack, box clear of the robot
        return (task.held_box_clear(qq) and shelf_now.clear(qq, body=False)
                and all(shelf_now.out(p) > 0.01 for p in task.held_box_points(qq)))
    for s in offsets:
        _, tool, _, width = placed_box(task, shelf_end, s)
        if not free(tool, s, width):
            no('spot taken or across a post')
            continue
        near_box = None                                     # a plan whose arm folds back closer to the box than that
        # (arm pose with the box in front of its spot, way there from the carry pose): straight there, or from
        # 15-35 cm above it straight down
        def tries(tool=tool):
            """(final q, way there): from the carry pose (or 10 / 20 cm straight above it) by one joint move to a
            pose before the spot (the spot itself, 10 cm out from the rack, 10 cm out and up, 15 / 25 cm above),
            then straight to the spot. A single joint move from the carry pose dipped the box into the robot or
            clipped the rack's front."""
            here = kin.tool(q_now)
            starts = [([], q_now)]
            for rise in (0.10, 0.20):
                top = here.copy()
                top[2, 3] += rise
                way_up = straight(kin, q_now, here, top, 4)
                if way_up is not None and all(task.held_box_clear(x) for x in way_up):
                    starts.append(([list(x) for x in way_up], np.array(way_up[-1])))
            for out_, up_ in ((0.0, 0.0), (0.10, 0.0), (0.10, 0.10), (0.0, 0.15), (0.0, 0.25)):
                pre = tool.copy()
                pre[:3, 3] += shelf_now.n * out_
                pre[2, 3] += up_
                sols = solutions(kin, pre, q_now)
                for prefix, q0 in starts:
                    for qp in sorted(sols, key=lambda q: np.abs(q - q0).sum())[:4]:
                        if out_ or up_:
                            seg = straight(kin, qp, pre, tool, 6)
                            if seg is None:
                                continue
                            yield np.array(seg[-1]), prefix + [list(qp)] + [list(x) for x in seg], (q0, qp, seg)
                        else:
                            yield qp, prefix + [list(qp)], (q0, qp, [])
        for q, way, (q0, qp, seg) in tries():
            if not before(q):
                no('before the push: ' + ('box against the robot or the arm' if not task.held_box_clear(q) else
                                          'arm too close to the rack' if not shelf_now.clear(q, body=False) else
                                          'box not out of the rack'))
                continue
            if not shelf_end.clear(q, margin=-0.005):
                no('arm in the rack after the push')
                continue
            if not (task.path_clear(q0, qp, before) and all(before(np.array(x)) for x in seg)):
                no('no clear way from the carry pose')
                continue
            low = kin.tool(q)
            low[2, 3] -= SHELF_LIFT - 0.005                    # its bottom 5 mm above the board
            down = straight(kin, q, kin.tool(q), low, 2)
            if down is None:
                no('cannot lower it')
                continue
            off = low.copy()
            off[:3, 3] += shelf_end.n * 0.10                   # the plate back off the box face
            way_off = straight(kin, down[-1], low, off, 4)
            if way_off is None or not all(shelf_end.clear(qq, margin=-0.005) for qq in way_off):
                no('cannot back the plate off')
                continue
            q_off = np.array(way_off[-1])
            start = np.array([q_off[0]] + TUCK)
            fold, bumps = None, True                           # rather one that keeps off the box just put down: the
            put = low @ task.grip_T                            # elbow pushed A-037 10 cm in and turned it 8 deg
            for via in ([], [np.concatenate([q_off[:3], start[3:]])], [np.concatenate([start[:3], q_off[3:]])]):
                points = [q_off] + via + [start]
                if all(task.path_clear(a, b, lambda qq: shelf_end.clear(qq, body=False))
                       for a, b in zip(points, points[1:])):
                    bumps = not all(task.path_clear(a, b, lambda qq: task.off_box(qq, put), n=31)
                                    for a, b in zip(points, points[1:]))
                    if fold is None or not bumps:
                        fold = [list(p) for p in points[1:]]
                    if not bumps:
                        break
            if fold is None or not all(shelf_end.clear(np.array([pan] + TUCK), body=False)
                                       for pan in np.linspace(q_off[0], FRONT_PAN, 15)):
                no('cannot fold the arm clear of the rack')
                continue
            if not bumps:
                return s, q, way, down, way_off, fold
            near_box = near_box or (s, q, way, down, way_off, fold)
        if near_box is not None:
            return near_box
    return None


def clear_of_rack_across(arm, task, shelf, result, q_now):
    """The arm pose to hold the box in while the robot turns its back to the shelf and stands off from it: q_now, or
    one the arm swings to here if q_now would reach into the rack across the aisle there. A UR10e holding a box over
    a Husky has its wrist 0.17 m ahead of the robot: standing off across a 2 m aisle it hit that rack's post and
    threw husky1 3 m (H05, 2026-12-24; between two posts it had gone well)."""
    kin, stand = arm.kin, SHELF_PLACE_GAP[arm.kin.arm_type()] + placed_box(task, shelf, 0.0)[2] + PUSH_OUT
    yaw, here = shelf.out_yaw(), task.world_base
    turned = here.copy()
    turned[:3, :3] = rot_z(yaw)
    off = turned.copy()                                         # where it stands before the push
    off[:3, 3] += turned[:3, 0] * (stand + task.hx - shelf.out(np.zeros(3)))
    bases = (turned, off)
    if task.off_racks_at(q_now, bases):
        return q_now
    moves, where = planning(plan_side_carry, kin, task, np.array(q_now), None, None, bases)
    if moves is None:
        raise NotReachable(f'the arm would reach into the rack across the aisle in front of {shelf.where["rack"]} '
                           f'(no other way to hold the box from here)')
    arm.brake(True)
    for points, step in moves:
        arm.move(points, min_step=max(step, SIDE_SWING_S / len(points)))
    result['held_clear_of_rack_across'] = where
    if where == 'behind':
        arm.footprint(task.carry_behind_footprint(arm.joints()))
    return arm.joints()


def place_on_shelf(arm, task, args, result, trace, q_now):
    """put the held box (taken from a shelf, held by its face) onto the shelf behind the robot: face the rack,
    hold the box in front of a free spot at shelf height, back up to push it in, lower it, let go, fold"""
    kin = arm.kin
    task.grip_from(kin.tool(q_now))
    if abs(task.grip_T[2, 2]) > 0.2:
        raise NotReachable('the box is not held by a side face: only a box taken from a shelf goes onto one')
    level = SHELF_LEVELS[kin.arm_type()][0]
    if args.spot:
        rack, where = shelf_of_spot(task, args.spot, SHELF_LEVELS[kin.arm_type()])
        level = where['level']
    else:
        rack, where = shelf_behind(task, level)
    shelf = Shelf(task, where)
    result['shelf'] = {'rack': where['rack'], 'level': level}
    if shelf.ceiling is not None and shelf.ceiling - shelf.top < task.height + SHELF_LIFT + 0.03:
        raise NotReachable(f'{task.box} is too tall for level {level} of {where["rack"]}')
    result['moves'] = arm.moves

    def refresh():
        task.relocate()
        shelf.update()
    q_now = clear_of_rack_across(arm, task, shelf, result, q_now)
    corners = task.carry_behind_footprint(q_now) if task.outside_outline(q_now) else task.footprint()
    sweep = max(math.hypot(x, y) for x, y in corners)
    turn_at = max(TURN_ROOM.get(task.robot_name, 1.0), sweep + 0.10)

    def room_to_turn():
        """out to turn_at along the robot's heading: forward when it faces out of the rack, backwards when it
        faces in. H05 (2026-12-23): husky1 stood 2.4 rad off, facing the rack, and a forward creep drove it into
        the rack ('drive +0.39 m did not get there', then 0.6 m left on each retry)."""
        out_now = shelf.out(np.zeros(3))
        along = float(shelf.n[0])              # out gained per m driven forward (the normal in the robot's frame)
        if out_now >= turn_at or abs(along) < 0.3:   # side-on: driving gets it no further out, turn here
            return
        try:
            arm.creep(min((turn_at - out_now) / along, 1.0) if along > 0 else max((turn_at - out_now) / along, -1.0))
        except RuntimeError as err:            # as pick_shelf: a short creep is no reason to give up the place
            result['room_to_turn_note'] = str(err)
        refresh()
    arm.brake(False)
    if abs(arm.yaw_off(shelf.out_yaw())) > SHELF_YAW_TOL / 2:
        room_to_turn()
        arm.turn_to(shelf.out_yaw())
        refresh()
    # the free spots within the arm's reach, nearest straight behind the robot first (no move along the rack,
    # see pick_shelf): between two posts, beside the boxes on the shelf
    from warehouse_nav.racks import to_rack
    boxes = shelf_boxes(task, rack, where)
    posts = rack['posts_y']
    m = rack['post_size'] / 2 + 0.01
    depth = placed_box(task, shelf, 0.0)[2]
    # stand out by the box's depth + PUSH_OUT (and clear of a box carried behind), then plan as from SHELF_PLACE_GAP
    gap = SHELF_PLACE_GAP[kin.arm_type()]
    behind = max(0.0, -min(x for x, _ in corners) - task.hx)
    stand = max(gap + depth + PUSH_OUT, behind + 0.05)
    for _ in range(3):
        if abs(stand - shelf.gap()) <= 0.01:
            break
        arm.creep(stand - shelf.gap())
        refresh()
    if abs(arm.yaw_off(shelf.out_yaw())) > SHELF_YAW_TOL / 2:    # the MiR turns a little while it creeps (it does not
        arm.turn_to(shelf.out_yaw())                             # steer then): its boxes stood up to 8 deg askew
        refresh()
    push = shelf.gap() - gap
    shelf_end = copy.copy(shelf)
    shelf_end.face = shelf.face + np.array([push, 0.0, 0.0])    # the rack once the robot has backed up by push
    def free(tool, s, width):
        """the box at s fits between two posts and next to the boxes on the shelf"""
        c = task.world_base @ np.append(shelf.face + shelf.n * 0.1 + np.cross([0, 0, 1.0], shelf.n)
                                        * (np.dot(-shelf.face, np.cross([0, 0, 1.0], shelf.n)) + s), 1)
        yl = to_rack(rack, c[0], c[1])[1]
        lo, hi = yl - width / 2, yl + width / 2
        if not any(a + m <= lo and hi <= b - m for a, b in zip(posts, posts[1:])):
            return False
        return all(hi + 0.03 <= b0 or lo - 0.03 >= b1 for b0, b1 in boxes)
    # every 5 cm, and the spots that fit it exactly: centred between two posts, or right beside a box (a 0.85 m
    # box has 3 cm to spare in a bay; a 5 cm grid alone missed it)
    width = placed_box(task, shelf, 0.0)[3]
    y0 = to_rack(rack, task.world_base[0, 3], task.world_base[1, 3])[1]
    exact = [(a + b) / 2 for a, b in zip(posts, posts[1:])]
    exact += [y for b0, b1 in boxes for y in (b0 - 0.035 - width / 2, b1 + 0.035 + width / 2)]
    exact += [y for a, b in zip(posts, posts[1:]) for y in (a + m + width / 2 + 0.005, b - m - width / 2 - 0.005)]
    offsets = sorted([float(s) for s in np.arange(-SIDE_REACH, SIDE_REACH + 1e-6, 0.05)]
                     + [where['side'] * (y - y0) for y in exact if abs(y - y0) <= SIDE_REACH], key=abs)
    if args.spot:                       # the place asked for first, then the free spots nearest to it
        wanted = where['side'] * (where['y_in_rack'] - y0)
        offsets = sorted([s for s in offsets if abs(s - wanted) <= SPOT_OFF]
                         + ([wanted] if abs(wanted) <= SIDE_REACH else []), key=lambda s: abs(s - wanted))
    why = {}
    if os.environ.get('PICK_DUMP'):     # for studying the planning without the simulator
        import pickle
        keep = ('world_base', 'frame', 'size', 'mass', 'grip_T', 'grip', 'robot_name', 'hx', 'hy', 'floor', 'lidar',
                'body_top', 'height', 'long_side', 'short_side', 'top', 'box')
        pickle.dump({'urdf': arm.urdf, 'task': {k: getattr(task, k) for k in keep if hasattr(task, k)},
                     'where': where, 'rack': rack, 'q_now': np.array(q_now), 'push': push, 'offsets': offsets,
                     'boxes': boxes}, open(os.environ['PICK_DUMP'], 'wb'))
    best = planning(plan_shelf_place, kin, task, shelf, shelf_end, np.array(q_now), offsets, free, why)
    if best is None:
        result['why_not'] = why
        raise NotReachable(f'no free spot on level {level} of {where["rack"]} the arm reaches from here '
                           f'({len(boxes)} boxes on that shelf nearby; try another shelf_ place)')
    s, q, way, down, way_off, fold = best
    result['along_rack_m'] = round(float(s), 2)
    arm.brake(True)
    arm.move(way, min_step=max(1.5, SIDE_SWING_S / len(way)))                   # in front of its spot
    note(arm, task, trace, 'in front of the shelf', args.trace)
    arm.brake(False)
    arm.creep(-push, speed=0.05)                                                  # back up: push it in
    arm.brake(True)
    refresh()
    note(arm, task, trace, 'pushed in', args.trace)
    arm.move(down, min_step=LAST_STEPS)
    arm.vacuum(False)
    arm.spin(RELEASE_S)
    arm.move(way_off, min_step=LINE_STEP)                                         # plate off the box face
    arm.move(fold)
    arm.move([[FRONT_PAN] + TUCK])                                                # folded, forward
    arm.footprint(task.footprint())
    b = gz_pose(task.box)
    tilt = math.degrees(math.acos(min(1.0, abs(b[2, 2]))))
    from warehouse_nav.racks import Racks
    on = Racks().shelf_of(b[0, 3], b[1, 3], b[2, 3] - task.height / 2)
    result['box_on_shelf'] = bool(on is not None and on['rack'] == where['rack'] and on['level'] == level
                                  and on['side'] == where['side'] and tilt < 5)
    if args.spot and on is not None:
        result['off_spot_m'] = round(on['y_in_rack'] - where['y_in_rack'], 3)
    result['box_at'] = [round(b[0, 3], 3), round(b[1, 3], 3), round(b[2, 3], 3)]
    # out to the middle of the aisle, arm to its travel pose, face along the aisle (as after a shelf pick)
    arm.brake(False)
    try:
        room_to_turn()
        arm.brake(True)
        arm.move([[TRAVEL[0]] + TUCK, TRAVEL])
        arm.brake(False)
        arm.turn_to(shelf.out_yaw() + math.pi / 2)
        result['turned_along_aisle'] = True
    except RuntimeError as e:
        result['leave_note'] = str(e)
    arm.brake(True)
    arm.clear_costmaps()
    result['status'] = 'PLACED' if result['box_on_shelf'] else 'PLACED_BADLY'


def pick(arm, task, args, result, trace):
    """payload check, then pick the box up; with args.test lift it and put it back, else end in the carry pose"""
    kin = arm.kin
    limit = PAYLOAD_KG[kin.arm_type()]
    result.update(arm=kin.arm_type(), payload_limit_kg=limit, box_mass_kg=task.mass)
    if task.mass > limit:
        result['status'] = 'TOO_HEAVY'
        result['error'] = f'{task.box} weighs {task.mass:g} kg, the {kin.arm_type()} carries at most {limit:g} kg'
        return
    if task.frame[2, 3] - task.height / 2 > task.floor + 0.05:     # standing on a shelf, not on the floor
        if args.test:
            raise RuntimeError('--test is for boxes on the floor')
        with arm.rack_lock(result):
            return pick_shelf(arm, task, args, result, trace)
    move = stand_off_move(task)
    if abs(move) > 0.02:
        # at the wrong distance: drive to a good one (slowly; Nav2 checks for obstacles)
        box_behind = task.frame[0, 3] < 0
        arm.drive(abs(move), forward=(move > 0) == box_behind)   # away from a box behind = forward
        result['moved_m'] = round(move, 2)
        task.__init__(arm, task.box)                             # where everything is now
    best = planning(plan_approach, kin, task)
    if best is None:
        pan = math.atan2(task.top[1] - kin.pose('arm_base_link')[1, 3], task.top[0] - kin.pose('arm_base_link')[0, 3])
        if not any(task.arm_clear_of_box(np.array([p] + TUCK)) for p in pan + np.linspace(-1.0, 1.0, 9)):
            raise RuntimeError('box too close to the robot: the folded arm would hit it while turning towards it')
        raise RuntimeError('box out of reach, or no way to get above it and down to it clear of the box')
    top = task.top
    result['box_top_in_base_link'] = [round(v, 3) for v in top]
    q_above, xa, high, way_there = best
    result['approach_height_m'] = high
    result['approach_stages'] = len(way_there)

    z0 = (task.world_base @ task.frame)[2, 3]                                     # box height now (world)
    pan = q_above[0]
    arm.brake(True)                                                               # hold the base still
    arm.move([[arm.joints()[0]] + TUCK, [pan] + TUCK])                            # tuck, then turn
    arm.move(way_there)                                                           # high above the box
    note(arm, task, trace, 'above', args.trace)
    # the box may have been nudged: go down to where it is now
    wake(task.box)
    high_pose = task.tool_at(top + [0, 0, high], xa)
    top = task.read_box()
    down = planning(straight, kin, q_above, high_pose, task.tool_at(top + [0, 0, HOVER], xa), 12)
    up = planning(straight, kin, down[-1], task.tool_at(top + [0, 0, HOVER], xa),
                  task.tool_at(top + [0, 0, args.lift], xa), 6) if down else None
    if up is None:
        raise RuntimeError('cannot go straight down onto the box and lift it (no IK solution)')
    arm.move(down, min_step=towards(down))                                        # down onto the box
    arm.vacuum(True)
    arm.spin(VACUUM_S)
    result['vacuum_kpa_on_contact'] = round(arm.state.get('vacuum', 0.0), 1)
    arm.move(up, min_step=[LAST_STEPS] + [LINE_STEP] * (len(up) - 1))           # lift (gently off the floor)
    arm.spin(0.3)
    rose = gz_pose(task.box)[2, 3] - z0
    result['box_rose_m'] = round(rose, 3)
    held = arm.holding() and rose > args.lift * 0.7
    note(arm, task, trace, 'lifted', args.trace)

    if args.test or not held:
        if args.test:
            arm.spin(args.hold)
            result['vacuum_kpa_lifted'] = round(arm.state.get('vacuum', 0.0), 1)
            held = arm.holding() and gz_pose(task.box)[2, 3] - z0 > args.lift * 0.7
        back_down = list(reversed(up))[1:] + [down[-1]]
        arm.move(back_down, min_step=towards(back_down))                         # back down
        arm.vacuum(False)
        arm.spin(RELEASE_S)
        arm.move(list(reversed(down))[1:] + [list(q_above)], min_step=LINE_STEP) # up off the box
        result['box_after_release_z_change_m'] = round(gz_pose(task.box)[2, 3] - z0, 3)
        arm.move([[pan] + TUCK, [TRAVEL[0]] + TUCK, TRAVEL])                       # tuck, turn, travel
        result['status'] = ('PICKED' if held else 'NOT_HELD')
        return

    # carry: over the robot (straight up until the box clears it, then over it); if the arm does not reach that
    # high (the short UR3e), low behind the robot, with Nav2's footprint made longer to include the box
    moves, where = planning(plan_carry, kin, task, top, xa, up, args.lift)
    if moves is None:
        # put it back where it was and let go, so the robot is not left holding it
        back_down = list(reversed(up))[1:] + [down[-1]]
        arm.move(back_down, min_step=towards(back_down))
        arm.vacuum(False)
        arm.spin(RELEASE_S)
        arm.move(list(reversed(down))[1:] + [list(q_above)], min_step=LINE_STEP)
        arm.move([[pan] + TUCK, [TRAVEL[0]] + TUCK, TRAVEL])
        raise RuntimeError('no carry pose (over or behind the robot) the box can be moved to; put it back')
    for points, step in moves:
        arm.move(points, min_step=step)
    if where == 'behind':
        arm.footprint(task.carry_behind_footprint(arm.joints()))
    arm.spin(0.5)
    note(arm, task, trace, 'carry', args.trace)
    result['carry'] = where
    result['vacuum_kpa_carrying'] = round(arm.state.get('vacuum', 0.0), 1)
    result['status'] = 'CARRYING' if arm.holding() else 'DROPPED'


BELT_DROP_MAX_M = 0.05  # a box whose lowest corner is this far above the belt or more is lowered before release
BELT_DROP_LEAVE_M = 0.03  # it is lowered to this gap: never pressed onto the belt (pressing explodes Gazebo)
# m off the belt's centre, towards the robot, tried only when the arm cannot reach the centre. The Jackal only: its short
# arm put D-129 on the floor when it stopped 0.37 m to the side (H24, 2026-12-25). No more than 0.10, as for
# the belt's sides in plan_belt.
BELT_OFF_M = {'jackal': (0.05, 0.10)}


def lowest_corner_z(task):
    """World z of the held box's lowest corner, from its Gazebo pose and size. A box hanging tilted in the cups is
    lower on one side and higher in the middle than the plan thinks: D-006 (H12 west run 6, 2026-12-23) hung 17 deg,
    was released with its lowest corner about 0.2 m above the belt and fell off it (PLACED_BADLY)."""
    b = gz_pose(task.box)
    half = np.array(task.size, dtype=float) / 2
    signs = [(sx, sy, sz) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    return float(b[2, 3] + min((b[:3, :3] @ (half * np.array(s)))[2] for s in signs))


def lower_to_belt(arm, kin, task, way_down, belt_top, result):
    """way_down, lowered straight down first when the box's lowest corner is still BELT_DROP_MAX_M or more above
    the belt; unchanged otherwise (no IK way down: released as before)."""
    gap = lowest_corner_z(task) - belt_top
    if gap < BELT_DROP_MAX_M:
        return way_down
    here = kin.tool(np.array(way_down[-1]))
    low = here.copy()
    low[2, 3] -= gap - BELT_DROP_LEAVE_M
    way = planning(straight, kin, way_down[-1], here, low, 6)
    result['lowered_to_belt_m'] = round(gap - BELT_DROP_LEAVE_M, 3) if way else 0.0
    if not way:
        return way_down
    arm.move(way, min_step=LINE_STEP)
    return way_down + way


def place_on_conveyor(arm, task, args, result, trace, q_now):
    """Put the carried box onto the moving dock_conveyor belt (belt top z=0.63 m, rails z=0.73 m)."""
    kin = arm.kin
    side_held = task.side_grip(q_now)
    if side_held:
        task.grip_from(kin.tool(q_now))
    cp = gz_pose('dock_conveyor')
    x0, y0 = float(cp[0, 3]), float(cp[1, 3])
    belt_south = y0 - 3.225
    belt_north = y0 + 2.2
    belt_top = 0.63
    rail_top = 0.73
    rail_half_w = 0.53
    h = task.height / 2

    def align_pose():
        wb = task.world_base
        rx, ry = float(wb[0, 3]), float(wb[1, 3])
        if ry < belt_south + 0.15:
            # South end: rear faces +Y toward belt (leave 0.09 m clearance so bumper never clips conveyor frame)
            want_yaw = -math.pi / 2
            want_rx, want_ry = x0, belt_south - (task.hx + 0.09)
            drop_w = np.array([x0, belt_south + 0.28, belt_top + 0.02 + h, 1.0])
            side_name = 'conveyor_south'
        elif rx < x0:
            # West side: rear faces +X toward belt
            want_yaw = math.pi
            want_rx = (x0 - rail_half_w) - (task.hx + 0.14)
            want_ry = max(belt_south + 0.4, min(ry, belt_north))
            drop_w = np.array([x0, want_ry, belt_top + 0.02 + h, 1.0])
            side_name = 'conveyor_west'
        else:
            # East side: rear faces -X toward belt
            want_yaw = 0.0
            want_rx = (x0 + rail_half_w) + (task.hx + 0.14)
            want_ry = max(belt_south + 0.4, min(ry, belt_north))
            drop_w = np.array([x0, want_ry, belt_top + 0.02 + h, 1.0])
            side_name = 'conveyor_east'
        return side_name, want_yaw, want_rx, want_ry, drop_w

    side_name, want_yaw, want_rx, want_ry, drop_w = align_pose()
    wb = task.world_base
    cur_yaw = math.atan2(wb[1, 0], wb[0, 0])
    if abs(math.atan2(math.sin(want_yaw - cur_yaw), math.cos(want_yaw - cur_yaw))) > math.radians(8):
        arm.brake(False)
        try:
            arm.turn_to(want_yaw)
        except RuntimeError:
            pass
        task.relocate()
    # Lift the carried box above conveyor/rail height BEFORE creeping toward the belt so a box
    # carried low behind the robot (MiR, Jackal) never slides under or lifts through the conveyor.
    arm.brake(True)
    box_z_now = float(gz_pose(task.box)[2, 3])
    need_z = (belt_top + 0.06 + h) if side_name == 'conveyor_south' else (rail_top + 0.08 + h)
    if box_z_now < need_z - 0.02:
        here = kin.tool(q_now)
        pre_moved = False
        for extra_z in (need_z - box_z_now + 0.03, need_z - box_z_now):
            for dx_in in (0.0, 0.06, 0.12, 0.18):
                high_t = here.copy()
                high_t[0, 3] += dx_in
                high_t[2, 3] += extra_z
                way_pre = planning(straight, kin, q_now, here, high_t, 6)
                if way_pre is not None:
                    arm.move(way_pre, min_step=LINE_STEP)
                    pre_moved = True
                    break
                qs = solutions(kin, high_t, q_now)[:4]
                if qs:
                    arm.move([list(qs[0])], min_step=SIDE_SWING_S)
                    pre_moved = True
                    break
            if pre_moved:
                break
        if pre_moved:
            q_now = np.array(arm.joints())
            result['pre_lifted_m'] = round(float(gz_pose(task.box)[2, 3]) - box_z_now, 3)

    # Creep forward/backward along robot X to ideal standoff from the conveyor edge
    side_name, want_yaw, want_rx, want_ry, drop_w = align_pose()
    wb = task.world_base
    dx_w = want_rx - float(wb[0, 3])
    dy_w = want_ry - float(wb[1, 3])
    fwd = dx_w * math.cos(want_yaw) + dy_w * math.sin(want_yaw)
    if 0.04 < abs(fwd) < 2.2:
        arm.brake(False)
        try:
            arm.creep(fwd, speed=0.15)
        except RuntimeError:
            pass
        task.relocate()
    arm.brake(True)
    side_name, want_yaw, want_rx, want_ry, drop_w = align_pose()
    inv_wb = np.linalg.inv(task.world_base)
    drop_b = (inv_wb @ drop_w)[:3]
    if side_name == 'conveyor_south':
        # South end has no side rail; keep clearance low so Jackal's shorter UR3e easily reaches over the belt
        z_clear = drop_b[2] + 0.03
    else:
        z_clear = max(rail_top + 0.12 + h - float(task.world_base[2, 3]), drop_b[2] + 0.14)

    def plan_belt(kin, task, q_now):
        # Try slight offsets along the robot's rear axis (+X pulls closer to robot) in case exact center is near reach limit.
        # Keep side approaches strictly within ±0.10 m of belt center so boxes never clip the side rails (±0.45 m).
        pulls = (0.0, 0.06, 0.12, -0.06) if side_name == 'conveyor_south' else (0.0, 0.06, -0.06, 0.10, -0.10)
        for pull in pulls:
            c = np.array([drop_b[0] + pull, drop_b[1], drop_b[2]])
            if side_held:
                targets = list(held_targets(task, lambda ex, ey: [c]))
            else:
                targets = [task.tool_at(np.array([c[0], c[1], c[2] + h]), [1, 0, 0]),
                           task.tool_at(np.array([c[0], c[1], c[2] + h]), [-1, 0, 0])]
            for belt_t in targets:
                above = belt_t.copy()
                above[2, 3] = belt_t[2, 3] + max(0.03, z_clear - drop_b[2])
                for q in solutions(kin, above, q_now)[:6]:
                    if side_name != 'conveyor_south' and not task.path_clear(q_now, q, task.held_box_clear):
                        continue
                    way_down = straight(kin, q, above, belt_t, 8)
                    if way_down is not None:
                        return side_name, q, way_down
        return None

    best = planning(plan_belt, kin, task, q_now)
    if best is None and side_name == 'conveyor_south':
        for off in BELT_OFF_M.get(task.robot_name, ()):
            off = math.copysign(off, float(task.world_base[0, 3]) - x0)
            drop_b = (inv_wb @ (drop_w + np.array([off, 0.0, 0.0, 0.0])))[:3]
            best = planning(plan_belt, kin, task, q_now)
            if best is not None:
                result['box_off_centre_m'] = round(off, 2)
                break
    if best is None:
        # Fallback to normal floor place so mission still completes if belt is unreachable
        result['conveyor_fallback'] = 'could not plan arm reach onto conveyor; placed on floor'
        return place_side(arm, task, args, result, trace, q_now) if side_held else None
    result['placed'] = best[0]
    _, q_above, way_down = best
    arm.move([list(q_above)], min_step=SIDE_SWING_S)
    arm.move(way_down, min_step=towards(way_down))
    way_down = lower_to_belt(arm, kin, task, way_down, belt_top, result)
    note(arm, task, trace, 'down', args.trace)
    arm.vacuum(False)
    arm.spin(RELEASE_S)
    # Lift straight up off the belt before folding so arm clears the conveyor rails
    here = kin.tool(np.array(way_down[-1]))
    up = here.copy()
    up[2, 3] += 0.22
    way_up = planning(straight, kin, way_down[-1], here, up, 8)
    if way_up:
        arm.move(way_up, min_step=LINE_STEP)
        last = way_up[-1]
    else:
        last = way_down[-1]
    b = gz_pose(task.box)
    result['box_on_conveyor'] = bool(
        abs(b[0, 3] - x0) <= 0.65
        and (belt_south - 0.3) <= b[1, 3] <= 33.0
        and (belt_top - 0.05) <= b[2, 3] <= (belt_top + 0.60)
    )
    result['box_at'] = [round(b[0, 3], 3), round(b[1, 3], 3), round(b[2, 3], 3)]
    arm.move([[last[0]] + TUCK, [TRAVEL[0]] + TUCK, TRAVEL])
    arm.footprint(task.footprint())
    result['status'] = 'PLACED_ON_CONVEYOR' if result['box_on_conveyor'] else 'PLACED_BADLY'
    arm.brake(False)
    try:
        arm.drive(AWAY_M, forward=True, wait_s=5)
        result['moved_away_m'] = AWAY_M
    except RuntimeError as e:
        result['moved_away_m'] = 0.0
        result['move_away_note'] = str(e)


def place(arm, task, args, result, trace):
    """put the carried box down on the floor behind the robot, let go, fold the arm"""
    kin = arm.kin
    by_vacuum = arm.holding()               # vacuum >= HOLD_KPA or part_present
    by_position = task.on_plate(arm.joints())
    result['vacuum_kpa_before'] = arm.state.get('vacuum')
    if by_vacuum != by_position:
        result['held_check'] = f'vacuum says {by_vacuum}, position says {by_position} ({task.plate_offset})'
    # held if either says so: the vacuum can dip while driving although the box is still held, and the position
    # check needs the box's pose from Gazebo
    if not (by_vacuum or by_position):
        raise RuntimeError('the box is not on the gripper (vacuum %s kPa, its top not at the cup faces: %s)'
                           % (arm.state.get('vacuum', 'no message'), task.plate_offset))
    q_now = np.array(arm.joints())
    if args.onto_shelf:
        if not task.side_grip(q_now):
            raise NotReachable('the box is not held by a side face: only a box taken from a shelf goes onto one')
        with arm.rack_lock(result):
            return place_on_shelf(arm, task, args, result, trace, q_now)
    if args.on_conveyor:
        return place_on_conveyor(arm, task, args, result, trace, q_now)
    if task.side_grip(q_now):              # held by its front face (taken from a shelf)
        return place_side(arm, task, args, result, trace, q_now)
    best = planning(plan_place, kin, task, q_now)
    if best is None:
        raise RuntimeError('no place on the floor next to the robot the box can be put down without hitting it')
    result['placed'] = best[0]
    _, q_above, way_down = best
    arm.brake(True)
    arm.move([list(q_above)], min_step=1.5)
    arm.move(way_down, min_step=towards(way_down))
    note(arm, task, trace, 'down', args.trace)
    arm.vacuum(False)
    arm.spin(RELEASE_S)
    arm.move(list(reversed(way_down))[1:] + [list(q_above)], min_step=LINE_STEP)
    b = gz_pose(task.box)
    tilt = math.degrees(math.acos(min(1.0, abs(b[2, 2]))))
    result['box_on_floor'] = bool(abs(b[2, 3] - task.height / 2) < 0.03 and tilt < 5)
    result['box_at'] = [round(b[0, 3], 3), round(b[1, 3], 3), round(b[2, 3], 3)]
    # straight up off the box first, so folding the arm does not sweep through it
    here = kin.tool(np.array(q_above))
    for rise in (0.25, 0.15):
        clear = here.copy()
        clear[2, 3] += rise
        way_up = planning(straight, kin, q_above, here, clear, 6)
        if way_up is not None:
            arm.move(way_up, min_step=LINE_STEP)
            q_above = way_up[-1]
            break
    pan = q_above[0]
    arm.move([[pan] + TUCK, [TRAVEL[0]] + TUCK, TRAVEL])                           # tuck, turn, travel
    arm.footprint(task.footprint())        # back to the robot's own outline
    result['status'] = 'PLACED' if result['box_on_floor'] else 'PLACED_BADLY'
    # move away from the box (behind the robot) before anything else; Nav2 checks there is room in front
    if result['placed'] in ('behind', 'where it hung'):
        arm.brake(False)
        try:
            arm.drive(AWAY_M, forward=True, wait_s=5)
            result['moved_away_m'] = AWAY_M
        except RuntimeError as e:      # no Nav2 running, or no room: it stays where it is
            result['moved_away_m'] = 0.0
            result['move_away_note'] = str(e)


def plan_place(kin, task, q_now):
    """(name, joint pose above the spot, joint points down to it) for putting the box held at q_now on the
    floor, or None. On the floor PLACE_GAP from the robot: behind it, else beside it, else in front. The box is
    first carried over the spot at carry height (so it clears the robot), then lowered straight down. A box
    carried behind the robot goes straight down where it hangs."""
    z = task.floor + 0.01 + task.height                 # cup faces when the box stands 1 cm above the floor
    carry_z = task.lidar + LIDAR_CLEAR + task.height + 0.05
    back = task.hx + PLACE_GAP + task.long_side / 2
    side = task.hy + PLACE_GAP + task.short_side / 2
    spots = [('behind', [-back, 0.0, z], [1, 0, 0]), ('left', [0.0, side, z], [1, 0, 0]),
             ('right', [0.0, -side, z], [1, 0, 0]), ('in front', [back, 0.0, z], [1, 0, 0])]
    best = None
    if task.outside_outline(q_now):
        # carried behind the robot: straight down where it hangs
        here = kin.tool(q_now)
        floor_pose = here.copy()
        floor_pose[2, 3] = z - here[2, 2] * PLATE      # cup faces at z (the tool's z axis points down)
        way_down = straight(kin, q_now, here, floor_pose, 8)
        if way_down is not None:
            best = ('where it hung', q_now, way_down)
    for name, spot, xa in ([] if best else spots):
        spot = np.array(spot)
        for xa2 in (xa, [-v for v in xa]):
            above = task.tool_at(np.append(spot[:2], max(carry_z, spot[2])), xa2)
            for q in solutions(kin, above, q_now)[:4]:
                if not task.path_clear(q_now, q, task.held_box_clear):
                    continue
                way_down = straight(kin, q, above, task.tool_at(spot, xa2), 14)
                if way_down is not None and all(task.held_box_clear(qq, floor_margin=0.0) for qq in way_down[:-1]):
                    best = (name, q, way_down)
                    break
            if best:
                break
        if best:
            break
    return best


def main():
    ap = argparse.ArgumentParser(description='Pick up, carry and place a box with the suction gripper')
    ap.add_argument('box', help='Gazebo model name of the box, e.g. box_A_001')
    ap.add_argument('--robot', default='husky1')
    ap.add_argument('--place', action='store_true', help='put the carried box down on the floor behind the robot')
    ap.add_argument('--onto-shelf', action='store_true',
                    help='with --place: onto the shelf behind the robot (a box taken from a shelf; stand at a shelf_ place)')
    ap.add_argument('--spot', help='with --onto-shelf: onto the shelf place where this box stood at the start, e.g. '
                    'box_A_037 (default: the shelf straight behind the robot)')
    ap.add_argument('--on-conveyor', action='store_true',
                    help='with --place: drop the carried box onto the moving dock_conveyor belt')
    ap.add_argument('--test', action='store_true', help='only lift it, hold it and put it back')
    ap.add_argument('--lift', type=float, default=0.15, help='how high to lift it off its place, m')
    ap.add_argument('--hold', type=float, default=3.0, help='with --test, seconds to hold it up')
    ap.add_argument('--trace', action='store_true', help='report the box and the cups after the main moves')
    args, _ = ap.parse_known_args()

    wall0 = time.time()
    rclpy.init()
    arm = Arm(args.robot)
    arm.spin(0.0)                     # until the simulation clock is known
    sim0 = arm.now()
    result = {'robot': args.robot, 'box': args.box, 'action': ('place_on_shelf' if args.onto_shelf else 'place') if args.place else 'pick'}
    trace = []
    try:
        task = Task(arm, args.box)
        (place if args.place else pick)(arm, task, args, result, trace)
    except NotReachable as e:
        result['status'] = 'NOT_REACHABLE'
        result['error'] = str(e)
    except Exception as e:   # noqa: BLE001 - report every failure as a result
        result['status'] = 'ERROR'
        result['error'] = str(e)
    # A robot left holding a box stays parked: standing still with a box, a robot slides away on its own,
    # wheels not turning (the Jackal 3 m while waiting its turn, the Husky with the UR10e 10 m: the wheels are
    # driven by setting their speed, outside Gazebo's physics, and with a heavy arm holding a load that leaks
    # motion into the robot). Parked, not braked: it still drives when told to (traffic guard backing away);
    # go_to.py releases it while it drives.
    keep_parked = result.get('status') == 'CARRYING'
    try:
        arm.brake(keep_parked, park=keep_parked)
    except Exception:   # noqa: BLE001
        pass
    if trace:
        result['trace'] = trace
    # where the time went: real seconds in all, deciding (inverse kinematics and collision checks) and asking
    # Gazebo (gz), and simulated seconds in all and of planned arm motion
    result['time'] = {'real_s': round(time.time() - wall0, 1), 'deciding_s': round(TIMES['plan_s'], 1),
                      'gz_s': round(TIMES['gz_s'], 1), 'gz_calls': TIMES['gz_calls'],
                      'state_reads': TIMES['state_reads'],
                      'sim_s': round(arm.now() - sim0, 1), 'arm_moving_sim_s': round(TIMES['arm_sim_s'], 1)}
    print(json.dumps(result))
    arm.node.destroy_node()
    rclpy.try_shutdown()
    return 0 if result.get('status') in ('PICKED', 'CARRYING', 'PLACED', 'PLACED_ON_CONVEYOR') else 1


if __name__ == '__main__':
    sys.exit(main())
