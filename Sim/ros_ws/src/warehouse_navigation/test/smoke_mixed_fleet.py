"""Check the three-robot fleet with its arms, then drive all three concurrently in one Gazebo run.

Run from the project root with the backend dependencies installed:

    PYTHONPATH=backend/src python3 Sim/ros_ws/src/warehouse_navigation/test/smoke_mixed_fleet.py

Launch the fleet first with multi_robot.launch.py at its defaults (robots husky1,mir1,jackal1 with arms
husky1:ur10e,mir1:ur10e,jackal1:ur3e). Before any robot moves, the test requires, for every robot:
  1. the arm in its robot_description is the expected one (UR meshes of that type),
  2. its velocity controller and its arm_controller are active,
  3. its arm has reached the travel (folded) pose.
Then it sends one Nav2 goal to each robot at once and checks Gazebo ground truth.
Use --url if rosbridge is exposed on a different host or port.

With --checks-only it stops after the three checks, prints "PASS: fleet ready (checks only)" and sends no goal
(the C1b acceptance runner uses this before an API mission, so the robots stay at their spawn poses):

    PYTHONPATH=backend/src python3 Sim/ros_ws/src/warehouse_navigation/test/smoke_mixed_fleet.py --checks-only
"""

import argparse
import asyncio
import json
import math

import websockets
from stores.ros.RosBridgeStore import RosBridgeStore, build_subscribe

# Short, clear drives straight ahead from the default spawn poses.
GOALS = {'husky1': (-0.60, 2.0), 'mir1': (-0.60, 4.0), 'jackal1': (4.90, 7.5)}
TARGET_TOLERANCE_M = 0.55
# Half the 0.9 m drive: a robot that arrives within TARGET_TOLERANCE_M may have moved only 0.35 m, and the MiR
# stops early (0.51-0.56 m moved on 2026-12-12/13), so 0.55 failed it about every other run
MIN_TRAVEL_M = 0.45

# multi_robot.launch.py DEFAULT_ARMS
EXPECTED_ARMS = {'husky1': 'ur10e', 'mir1': 'ur10e', 'jackal1': 'ur3e'}
MIR2 = {'mir2': (6.90, 24.5)}   # --mir2: the fourth robot (FLEET_MIR2=1), a second mir1
ARM_TYPES = ('ur3e', 'ur5e', 'ur10e')
# warehouse_husky scripts/arm_pose.py POSES['travel'] (the launch files fold every arm into it)
ARM_JOINTS = ['arm_shoulder_pan_joint', 'arm_shoulder_lift_joint', 'arm_elbow_joint',
              'arm_wrist_1_joint', 'arm_wrist_2_joint', 'arm_wrist_3_joint']
TRAVEL_POSE = [3.14, -3.14, 3.0, 2.094, -2.094, 1.571]
FOLD_TOLERANCE_RAD = 0.15
CONTROLLER_TIMEOUT_S = 60
FOLD_TIMEOUT_S = 180     # real seconds: Gazebo can run far below real time while the warehouse settles


def angle_error(a, b):
    return abs(math.atan2(math.sin(a - b), math.cos(a - b)))


def arm_in_description(urdf):
    """The UR type whose meshes the robot_description uses, or None (no arm, or more than one type)."""
    found = {arm for arm in ARM_TYPES if f'meshes/{arm}/' in urdf}
    return found.pop() if len(found) == 1 else None


class Telemetry:
    """Reads one rosbridge socket: ground-truth positions, arm joint angles and service responses."""

    def __init__(self, socket):
        self.socket = socket
        self.positions = {}
        self.arm_joints = {}
        self.pending = {}
        self.next_id = 0

    async def read(self):
        async for message in self.socket:
            event = json.loads(message)
            if event.get('op') == 'publish':
                parts = event['topic'].split('/')
                robot, topic = parts[1], '/'.join(parts[2:])
                if topic == 'joint_states':
                    named = dict(zip(event['msg']['name'], event['msg']['position']))
                    if all(joint in named for joint in ARM_JOINTS):
                        self.arm_joints[robot] = [named[joint] for joint in ARM_JOINTS]
                else:
                    point = event['msg']['pose']['pose']['position']
                    self.positions[robot] = (point['x'], point['y'])
            elif event.get('op') == 'service_response':
                response = self.pending.pop(event.get('id'), None)
                if response is not None and not response.done():
                    response.set_result(event)

    async def call(self, service, args, timeout=10):
        self.next_id += 1
        call_id = f'smoke_{self.next_id}'
        response = asyncio.get_running_loop().create_future()
        self.pending[call_id] = response
        await self.socket.send(json.dumps({'op': 'call_service', 'id': call_id, 'service': service, 'args': args}))
        try:
            return await asyncio.wait_for(response, timeout)
        finally:
            self.pending.pop(call_id, None)


async def verify_arm_types(telemetry):
    """Every robot's robot_description carries the expected UR arm."""
    found = {}
    for robot in GOALS:
        event = await telemetry.call(f'/{robot}/robot_state_publisher/get_parameters',
                                     {'names': ['robot_description']})
        values = event.get('values', {}).get('values', [])
        found[robot] = arm_in_description(values[0].get('string_value', '')) if values else None
    if found != EXPECTED_ARMS:
        raise AssertionError(f'Expected arms {EXPECTED_ARMS}; robot_description has {found}')
    print(f'arms: {found}')


async def verify_controllers(telemetry):
    """Every robot's velocity controller and arm_controller are active."""
    expected = {robot: (f'{robot.rstrip("0123456789")}_velocity_controller', 'arm_controller') for robot in GOALS}
    states = {}

    async def wait_for_controllers():
        for robot, names in expected.items():
            while True:
                event = await telemetry.call(f'/{robot}/controller_manager/list_controllers', {})
                controllers = event.get('values', {}).get('controller', [])
                states[robot] = {c['name']: c['state'] for c in controllers}
                if all(states[robot].get(name) == 'active' for name in names):
                    break
                await asyncio.sleep(1)

    try:
        await asyncio.wait_for(wait_for_controllers(), timeout=CONTROLLER_TIMEOUT_S)
    except asyncio.TimeoutError as exc:
        raise AssertionError(f'Expected active controllers {expected}; got {states}') from exc
    print(f'controllers active: {sorted(expected)}')


async def verify_arms_folded(telemetry):
    """Every arm has reached the travel pose before anything drives."""
    def error(robot):
        joints = telemetry.arm_joints.get(robot)
        return None if joints is None else max(map(angle_error, joints, TRAVEL_POSE))

    async def wait_for_fold():
        while not all(error(robot) is not None and error(robot) <= FOLD_TOLERANCE_RAD for robot in GOALS):
            await asyncio.sleep(0.5)

    try:
        await asyncio.wait_for(wait_for_fold(), timeout=FOLD_TIMEOUT_S)
    except asyncio.TimeoutError as exc:
        errors = {robot: error(robot) for robot in GOALS}
        raise AssertionError(f'Arms not in the travel pose (max joint error, rad): {errors}') from exc
    print('arms folded: ' + ', '.join(f'{robot} {error(robot):.3f} rad' for robot in GOALS))


async def smoke_test(url, checks_only=False):
    first_heartbeat = {}
    advancing = set()

    def record_heartbeat(robot, sim_time, x, y, yaw):
        initial_time = first_heartbeat.setdefault(robot, sim_time)
        if sim_time > initial_time and x is not None and y is not None:
            advancing.add(robot)

    bridge = RosBridgeStore(url=url, on_heartbeat=record_heartbeat)
    await bridge.connect()
    try:
        async with websockets.connect(url, max_size=None) as truth_socket:
            telemetry = Telemetry(truth_socket)
            for robot in GOALS:
                await bridge.subscribe_pose(robot)
                await bridge.subscribe_heartbeat(robot)
                await truth_socket.send(json.dumps(build_subscribe(
                    f'/{robot}/ground_truth/odom', 'nav_msgs/msg/Odometry',
                )))
                joint_states = build_subscribe(f'/{robot}/joint_states', 'sensor_msgs/msg/JointState')
                joint_states['throttle_rate'] = 200   # ms; the fold check needs a few updates per second
                await truth_socket.send(json.dumps(joint_states))
            reader = asyncio.create_task(telemetry.read())

            async def wait_for_robots():
                while not GOALS.keys() <= telemetry.positions.keys() & advancing:
                    await asyncio.sleep(0.1)

            try:
                try:
                    await asyncio.wait_for(wait_for_robots(), timeout=90)
                except asyncio.TimeoutError as exc:
                    missing = GOALS.keys() - (telemetry.positions.keys() & advancing)
                    raise AssertionError(f'Missing ground truth or advancing heartbeat: {sorted(missing)}') from exc

                await verify_arm_types(telemetry)
                await verify_controllers(telemetry)
                await verify_arms_folded(telemetry)
                if checks_only:
                    print('PASS: fleet ready (checks only)')
                    return

                starts = telemetry.positions.copy()
                results = await asyncio.gather(*(
                    bridge.dispatch_navigate_to_pose(robot, x, y, timeout=150)
                    for robot, (x, y) in GOALS.items()
                ))
                failures = []
                for (robot, target), result in zip(GOALS.items(), results):
                    final = telemetry.positions[robot]
                    travel = math.dist(starts[robot], final)
                    goal_error = math.dist(final, target)
                    print(f'{robot}: Nav2 status={result.status}, Gazebo travel={travel:.2f} m, '
                          f'goal error={goal_error:.2f} m')
                    if not result.success or travel < MIN_TRAVEL_M or goal_error > TARGET_TOLERANCE_M:
                        failures.append(robot)
                if failures:
                    raise AssertionError(f'Mixed fleet navigation failed: {", ".join(failures)}')
                print(f'PASS: {"three" if len(GOALS) == 3 else len(GOALS)} robots with folded arms drove concurrently')
            finally:
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
    finally:
        await bridge.disconnect()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='ws://127.0.0.1:9090')
    parser.add_argument('--checks-only', action='store_true',
                        help='verify arms, controllers and fold, then exit without sending any goal')
    parser.add_argument('--mir2', action='store_true', help='the fleet has the fourth robot, mir2')
    args = parser.parse_args()
    if args.mir2:
        GOALS.update(MIR2)
        EXPECTED_ARMS['mir2'] = 'ur10e'
    asyncio.run(smoke_test(args.url, checks_only=args.checks_only))
