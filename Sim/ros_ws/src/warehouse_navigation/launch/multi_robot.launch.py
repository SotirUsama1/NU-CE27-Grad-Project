"""The whole simulated fleet plus the ROSBridge the CyberScape orchestrator talks to.

One command brings up, in order:
  * Gazebo Classic (gzserver, gzclient only with gui:=true) with the warehouse world,
  * one robot per entry of the robots argument, each in its own namespace and TF
    tree. Names starting with jackal select a Jackal, names starting with mir a
    MiR-250 (warehouse_mir); other names select a Husky.
    Only the first robot starts Gazebo, and the others join it.
    Each robot gets the arm the arms argument names for it (default, Peter's fleet of
    runFleetConveyorDemo.sh: husky1 UR10e, mir1 UR10e, jackal1 UR3e; a robot not
    listed gets none). The arm is folded
    into its travel pose once its arm_controller is active.
  * an isolated Nav2 stack per robot (warehouse_navigation navigation.launch.py:
    its own map_server, AMCL, planner, controller, behaviors, bt_navigator and
    lifecycle managers under /<robot>/...),
  * the Phase 5 heartbeat publisher per robot (/{robot}/heartbeat at 1 Hz: sim-time
    Header + nearest topological node),
  * the rosbridge_server WebSocket bridge on port 9090 (rosbridge_port) - the
    orchestrator's ROSBridge store connects to ws://localhost:9090 to subscribe
    to /{robot}/amcl_pose and /{robot}/heartbeat and dispatch NavigateToPose goals
    on /{robot}/navigate_to_pose.

RobotNavigator instances (warehouse_nav/navigator.py) attach to any robot's
namespace without further setup: their action clients resolve to the robot's own
Nav2 servers, e.g. `ros2 run warehouse_navigation go_to.py --robot husky2 dock`
drives husky2 with the full recovery logic (unstick, escape_to_free_space, stall
detection, collision counting) on top of that robot's Nav2 stack.

Usage (inside the container):
  ros2 launch warehouse_navigation multi_robot.launch.py
  ros2 launch warehouse_navigation multi_robot.launch.py gui:=true rviz:=true
  ros2 launch warehouse_navigation multi_robot.launch.py robots:=husky1,husky2
  ros2 launch warehouse_navigation multi_robot.launch.py arms:=husky1:ur10e,husky2:none,jackal1:ur3e
  ros2 launch warehouse_navigation multi_robot.launch.py rosbridge_port:=9091
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchContext, LaunchDescription
from launch.actions import (DeclareLaunchArgument, ExecuteProcess, IncludeLaunchDescription, OpaqueFunction,
                            RegisterEventHandler, Shutdown)
from launch.event_handlers import OnProcessExit
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.logging import get_logger
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

NAV_SHARE = get_package_share_directory('warehouse_navigation')

# Spawn poses per robot: husky1 is husky.launch.py / localization.launch.py's default,
# husky2 the pose navigation.launch.py's docs use for the second robot.
ROBOT_SPAWNS = {
    'husky1': {'x': -1.5, 'y': 2.0, 'yaw': 0.0},
    'husky2': {'x': -1.5, 'y': 4.0, 'yaw': 0.0},
    'jackal1': {'x': 4.0, 'y': 7.5, 'yaw': 0.0},   # Peter's runFleetConveyorDemo.sh
    'jackal2': {'x': -2.5, 'y': 5.0, 'yaw': 0.0},
    'mir1': {'x': -1.5, 'y': 4.0, 'yaw': 0.0},   # Peter's runFleetConveyorDemo.sh (husky2's place)
    'mir2': {'x': 6.0, 'y': 24.5, 'yaw': 0.0},   # open floor in zone D, 20 m from husky1 and mir1 (topo wait_mir2)
}
FALLBACK_SPREAD_M = 2.0   # extra robots line up along +y behind the defaults

# The fleet's arms, matched to payload (warehouse_gripper pick.py: UR10e 10 kg, UR5e 5 kg, UR3e 3 kg).
DEFAULT_ARMS = 'husky1:ur10e,mir1:ur10e,jackal1:ur3e'
ARMS_BY_TYPE = {'husky': {'none', 'ur3e', 'ur5e', 'ur10e'}, 'jackal': {'none', 'ur3e'},
                'mir': {'none', 'ur3e', 'ur5e', 'ur10e'}}


def _robot_type(name: str) -> str:
    """jackal1 -> jackal, mir1 -> mir, anything else -> husky."""
    return next((t for t in ('jackal', 'mir') if name.startswith(t)), 'husky')


def _parse_arms(text: str) -> dict:
    """'husky1:ur10e,jackal1:ur3e' -> {'husky1': 'ur10e', 'jackal1': 'ur3e'}."""
    arms = {}
    for entry in filter(None, (e.strip() for e in text.split(','))):
        name, sep, arm = entry.partition(':')
        if not sep or not name.strip() or not arm.strip():
            raise ValueError(f'arms entry {entry!r} is not robot:arm')
        arms[name.strip()] = arm.strip().lower()
    return arms


def _robot_spawn(name: str, index: int) -> dict:
    return ROBOT_SPAWNS.get(name) or {
        'x': -1.5, 'y': 2.0 + FALLBACK_SPREAD_M * index, 'yaw': 0.0,
    }


def _start_next_robot(name, robot_type, next_actions):
    """Wait for this robot's controller before another Gazebo plugin changes global ROS arguments."""
    manager = f'/{name}/controller_manager'
    controller = f'{robot_type}_velocity_controller'

    def on_exit(event, context):
        if context.is_shutdown:
            return None
        executable = os.path.basename(event.cmd[0])
        if executable == 'spawner' and controller in event.cmd and manager in event.cmd:
            if event.returncode == 0:
                return next_actions
        elif executable != 'spawn_entity.py' or name not in event.cmd or event.returncode == 0:
            return None
        reason = f'{name} could not start; stopping fleet bring-up'
        get_logger('warehouse_navigation').error(reason)
        return [Shutdown(reason=reason)]

    return RegisterEventHandler(OnProcessExit(on_exit=on_exit))


def _peter_mir(name, arm, spawn):
    """Peter's MiR as his runFleetConveyorDemo.sh starts it: its own `ros2 launch warehouse_mir mir.launch.py`
    process (mir.launch.py unchanged; inside this launch its controller handlers would read the next robot's
    namespace), then his wait_arm: the arm controller is up and the arm fold has finished. The waiter's exit starts
    the next robot."""
    robot = ExecuteProcess(cmd=[
        'ros2', 'launch', 'warehouse_mir', 'mir.launch.py', 'gazebo:=false', f'namespace:={name}', f'arm:={arm}',
        f"x:={spawn['x']}", f"y:={spawn['y']}", f"yaw:={spawn['yaw']}"], output='screen')
    ready = (f'until ros2 action list 2>/dev/null | grep -qx /{name}/arm_controller/follow_joint_trajectory; '
             f'do sleep 1; done; sleep 2; for i in $(seq 60); do '
             f"pgrep -f 'arm_pose[.]py.*--robot {name}' > /dev/null || break; sleep 1; done; sleep 2")
    if arm == 'none':
        ready = (f'until ros2 control list_controllers -c /{name}/controller_manager 2>/dev/null '
                 f"| grep -q 'mir_velocity_controller.*active'; do sleep 1; done")
    waiter = ExecuteProcess(cmd=['bash', '-c', ready], name=f'{name}_ready', output='screen')
    return robot, waiter


def _fleet(context: LaunchContext) -> list:
    """Build the per-robot includes and the heartbeat nodes from the arguments."""
    robots = [r.strip() for r in LaunchConfiguration('robots').perform(context).split(',') if r.strip()]
    gazebo = LaunchConfiguration('gazebo').perform(context).lower() == 'true'
    rviz = LaunchConfiguration('rviz').perform(context).lower() == 'true'
    topo_graph_path = LaunchConfiguration('topo_graph_path').perform(context)
    peer_names = dict(zip(('other_namespace', 'third_namespace'), robots[1:3]))
    arms = _parse_arms(LaunchConfiguration('arms').perform(context))

    fleet = []
    robot_types = []
    waiters = {}
    for index, name in enumerate(robots):
        spawn = _robot_spawn(name, index)
        robot_type = _robot_type(name)
        robot_types.append(robot_type)
        arm = arms.get(name, 'none')
        if arm not in ARMS_BY_TYPE[robot_type]:
            raise ValueError(f'{name} ({robot_type}) cannot carry arm {arm!r}; '
                             f'choose one of {sorted(ARMS_BY_TYPE[robot_type])}')
        robot_share = get_package_share_directory(f'warehouse_{robot_type}')
        actions = []
        if robot_type == 'mir' and index > 0:   # Peter's MiR joins the Gazebo the first robot started
            actions.extend(_peter_mir(name, arm, spawn))
            waiters[name] = actions[-1]
        else:   # Robot + Gazebo (only the first robot starts Gazebo; the rest join it)
            actions.append(IncludeLaunchDescription(
                PythonLaunchDescriptionSource(os.path.join(robot_share, 'launch', f'{robot_type}.launch.py')),
                launch_arguments={
                    'namespace': name,
                    'world_path': LaunchConfiguration('world_path'),
                    'gazebo': 'true' if (gazebo and index == 0) else 'false',
                    'gui': LaunchConfiguration('gui'),
                    'arm': arm,
                    'x': str(spawn['x']), 'y': str(spawn['y']), 'yaw': str(spawn['yaw']),
                }.items(),
            ))
        # Isolated Nav2 stack for this robot (its own map, AMCL, servers, bt_navigator)
        actions.append(IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(NAV_SHARE, 'launch', 'navigation.launch.py')),
            launch_arguments={
                'namespace': name,
                'x': str(spawn['x']), 'y': str(spawn['y']), 'yaw': str(spawn['yaw']),
                'robot_type': robot_type,
                'rviz': 'true' if (rviz and index == 0) else 'false',
                **peer_names,
            }.items(),
        ))
        # Phase 5 heartbeat: /<name>/heartbeat at 1 Hz (sim-time Header + nearest node)
        actions.append(Node(
            package='warehouse_navigation',
            executable='heartbeat_publisher.py',
            name='heartbeat_publisher',
            namespace=name,
            parameters=[{
                'use_sim_time': True,
                'rate': 1.0,
                'topo_graph_path': topo_graph_path,
            }],
            output='screen',
        ))
        fleet.append(actions)

    if not fleet:
        return []
    handlers = [
        RegisterEventHandler(OnProcessExit(target_action=waiters[name], on_exit=next_actions))
        if name in waiters else _start_next_robot(name, robot_type, next_actions)
        for name, robot_type, next_actions in zip(robots, robot_types, [*fleet[1:], []])
        if next_actions or name not in waiters   # a MiR that is last starts nobody: OnProcessExit fails on []
    ]
    return [*handlers, *fleet[0]]


def generate_launch_description() -> LaunchDescription:
    rosbridge = Node(
        package='warehouse_navigation',
        executable='fleet_rosbridge.py',
        name='rosbridge_websocket',
        # The orchestrator's fixed entry point (plan 5.4: ws://localhost:9090).
        # Goals must be sent in new threads: with the default (False) each
        # NavigateToPose blocks the protocol thread, so robots could not be
        # dispatched concurrently.
        parameters=[{'port': LaunchConfiguration('rosbridge_port'),
                     'send_action_goals_in_new_thread': True}],
        output='screen',
    )
    # C6 T021: the backend's PICK / PLACE reach pick.py through rosbridge (/pick_request, /pick_result)
    pick_bridge = Node(package='warehouse_gripper', executable='pick_bridge.py', name='pick_bridge',
                       output='screen')

    return LaunchDescription([
        DeclareLaunchArgument('robots', default_value='husky1,mir1,jackal1',
                              description='Comma-separated namespaces (jackal* a Jackal, mir* a MiR-250)'),
        DeclareLaunchArgument('arms', default_value=DEFAULT_ARMS,
                              description='Comma-separated robot:arm (none, ur3e, ur5e, ur10e; '
                                          'a Jackal takes none or ur3e); unlisted robots get none'),
        DeclareLaunchArgument('world_path',
                              default_value='Our_Structured_Warehouse/Our_Structured_Warehouse.world',
                              description='World file, relative to Sim/worlds or absolute'),
        DeclareLaunchArgument('gui', default_value='false',
                              description='Open the Gazebo window (the fleet runs headless by default)'),
        DeclareLaunchArgument('gazebo', default_value='true',
                              description='Start Gazebo from the first robot (false joins a running Gazebo)'),
        DeclareLaunchArgument('rviz', default_value='false', description='Open RViz for the first robot'),
        DeclareLaunchArgument('rosbridge_port', default_value='9090',
                              description='rosbridge_server WebSocket port'),
        DeclareLaunchArgument('topo_graph_path', default_value='/main/topo_graph.json',
                              description='Absolute path of topo_graph.json for the heartbeat nodes '
                                          '(default: /main/topo_graph.json)'),
        rosbridge,
        pick_bridge,
        OpaqueFunction(function=_fleet),
    ])
