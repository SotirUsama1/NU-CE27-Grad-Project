"""Drive two Huskies and a Jackal concurrently in the running warehouse world.

Run from the project root with the backend dependencies installed:

    PYTHONPATH=backend/src python3 Sim/ros_ws/src/warehouse_navigation/test/smoke_mixed_fleet.py

Launch the fleet with robots:=husky1,husky2,jackal1 at its default spawn poses.
Use --url if rosbridge is exposed on a different host or port.
"""

import argparse
import asyncio
import json
import math

import websockets
from stores.ros.RosBridgeStore import RosBridgeStore, build_subscribe

# Short, clear drives straight ahead from the default spawn poses.
GOALS = {'husky1': (-0.60, 2.0), 'husky2': (-0.60, 4.0), 'jackal1': (-1.60, 3.0)}
TARGET_TOLERANCE_M = 0.55
MIN_TRAVEL_M = 0.55


async def record_telemetry(socket, positions, controller_responses):
    async for message in socket:
        event = json.loads(message)
        if event.get('op') == 'publish':
            robot = event['topic'].split('/')[1]
            point = event['msg']['pose']['pose']['position']
            positions[robot] = (point['x'], point['y'])
        elif event.get('op') == 'service_response':
            robot = event.get('id')
            response = controller_responses.pop(robot, None)
            if response is not None and not response.done():
                response.set_result(event)


async def verify_controllers(socket, controller_responses):
    async def wait_for_controllers():
        for robot, expected in waiting.items():
            while True:
                response = asyncio.get_running_loop().create_future()
                controller_responses[robot] = response
                await socket.send(json.dumps({
                    'op': 'call_service',
                    'id': robot,
                    'service': f'/{robot}/controller_manager/list_controllers',
                    'args': {},
                }))
                event = await response
                controllers = event.get('values', {}).get('controller', [])
                controller_states[robot] = {c['name']: c['state'] for c in controllers}
                if controller_states[robot].get(expected) == 'active':
                    break
                await asyncio.sleep(1)

    waiting = {
        robot: f'{robot.rstrip("0123456789")}_velocity_controller' for robot in GOALS
    }
    controller_states = {}
    try:
        await asyncio.wait_for(wait_for_controllers(), timeout=30)
    except asyncio.TimeoutError as exc:
        raise AssertionError(f'Expected active controllers {waiting}; got {controller_states}') from exc


async def smoke_test(url):
    positions = {}
    first_heartbeat = {}
    advancing = set()
    controller_responses = {}

    def record_heartbeat(robot, sim_time, x, y, yaw):
        initial_time = first_heartbeat.setdefault(robot, sim_time)
        if sim_time > initial_time and x is not None and y is not None:
            advancing.add(robot)

    async def wait_for_robots():
        while not GOALS.keys() <= positions.keys() & advancing:
            await asyncio.sleep(0.1)

    bridge = RosBridgeStore(url=url, on_heartbeat=record_heartbeat)
    await bridge.connect()
    try:
        async with websockets.connect(url) as truth_socket:
            for robot in GOALS:
                await bridge.subscribe_pose(robot)
                await bridge.subscribe_heartbeat(robot)
                await truth_socket.send(json.dumps(build_subscribe(
                    f'/{robot}/ground_truth/odom', 'nav_msgs/msg/Odometry',
                )))
            reader = asyncio.create_task(record_telemetry(truth_socket, positions, controller_responses))
            try:
                try:
                    await asyncio.wait_for(wait_for_robots(), timeout=90)
                except asyncio.TimeoutError as exc:
                    missing = GOALS.keys() - (positions.keys() & advancing)
                    raise AssertionError(f'Missing ground truth or advancing heartbeat: {sorted(missing)}') from exc

                await verify_controllers(truth_socket, controller_responses)
                starts = positions.copy()
                results = await asyncio.gather(*(
                    bridge.dispatch_navigate_to_pose(robot, x, y, timeout=150)
                    for robot, (x, y) in GOALS.items()
                ))
                failures = []
                for (robot, target), result in zip(GOALS.items(), results):
                    final = positions[robot]
                    travel = math.dist(starts[robot], final)
                    error = math.dist(final, target)
                    print(f'{robot}: Nav2 status={result.status}, Gazebo travel={travel:.2f} m, '
                          f'goal error={error:.2f} m')
                    if not result.success or travel < MIN_TRAVEL_M or error > TARGET_TOLERANCE_M:
                        failures.append(robot)
                if failures:
                    raise AssertionError(f'Mixed fleet navigation failed: {", ".join(failures)}')
            finally:
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
    finally:
        await bridge.disconnect()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='ws://127.0.0.1:9090')
    asyncio.run(smoke_test(parser.parse_args().url))
