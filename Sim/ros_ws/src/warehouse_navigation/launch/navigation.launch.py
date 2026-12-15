"""Full Nav2 navigation for the Husky in the warehouse: one command, then click a goal in RViz.

Starts localization.launch.py (map_server, AMCL, RViz) and the navigation servers:
  planner_server     global costmap + planner (NavFn): plans the route
  controller_server  local costmap + controller (MPPI): drives along the route on cmd_vel_raw
                     (the Jackal's and the MiR's on cmd_vel_turn, through scripts/turn_boost.py)
  collision_monitor  passes cmd_vel_raw on to cmd_vel_nav (twist_mux -> wheels), 0.8 -> 0.5 m/s while
                     something is less than 25 cm from the robot
  behavior_server    recovery moves (spin, back up, wait) for when the robot is stuck
  bt_navigator       takes a goal and runs the behavior tree that uses the three servers above

Start the Husky first (warehouse_husky husky.launch.py), then:
  ros2 launch warehouse_navigation navigation.launch.py
  ros2 launch warehouse_navigation navigation.launch.py x:=2.0 y:=1.0 yaw:=1.57   (same as the spawn pose)

Give a goal with RViz's "2D Goal Pose" button (click the spot, drag for the direction), or:
  ros2 action send_goal /husky1/navigate_to_pose nav2_msgs/action/NavigateToPose \\
    "{pose: {header: {frame_id: map}, pose: {position: {x: 28.0, y: 25.6}, orientation: {w: 1.0}}}}"

Everything runs under the robot's namespace (argument namespace, default husky1) with the robot's own
TF tree (/husky1/tf), like the robot itself (warehouse_husky husky.launch.py). A second robot:
  ros2 launch warehouse_navigation navigation.launch.py namespace:=husky2 other_namespace:=husky1 x:=-1.5 y:=4.0
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, GroupAction, IncludeLaunchDescription,
                            SetEnvironmentVariable)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration, PythonExpression
from launch_ros.actions import ComposableNodeContainer, Node, PushRosNamespace
from launch_ros.descriptions import ComposableNode
from warehouse_nav.nav2_launch import TF_REMAPS, nav2_params


def generate_launch_description():
    pkg_share = get_package_share_directory('warehouse_navigation')
    params = nav2_params(pkg_share, LaunchConfiguration('namespace'), LaunchConfiguration('robot_type'))
    # The Jackal and the MiR need a higher command to turn on the spot (scripts/turn_boost.py): their controller
    # and behaviors drive cmd_vel_turn, which turn_boost passes on to cmd_vel_raw
    robot_type = LaunchConfiguration('robot_type')
    boosted = ["'", robot_type, "' in ('jackal', 'mir')"]
    drive = PythonExpression(["'cmd_vel_turn' if "] + boosted + [" else 'cmd_vel_raw'"])

    localization = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(pkg_share, 'launch', 'localization.launch.py')),
        launch_arguments={name: LaunchConfiguration(name) for name in (
            'x', 'y', 'yaw', 'rviz', 'namespace', 'other_namespace', 'third_namespace', 'robot_type',
            'localization')}.items(),
    )

    # The servers and their lifecycle manager run in one process, for the same reason as in
    # localization.launch.py. All of them read their settings from nav2_params.yaml.
    container = ComposableNodeContainer(
        name='navigation_container',
        namespace='',
        package='rclcpp_components',
        executable='component_container_isolated',
        # the settings file is also given to the whole process: the costmaps and the navigator's
        # helper nodes are extra nodes created inside the servers, and only process-wide settings reach them
        parameters=[params],
        remappings=TF_REMAPS,
        output='screen',
        composable_node_descriptions=[
            ComposableNode(
                package='nav2_controller',
                plugin='nav2_controller::ControllerServer',
                name='controller_server',
                parameters=[params, {'use_sim_time': True}],
                remappings=TF_REMAPS + [('cmd_vel', drive)],
            ),
            ComposableNode(
                package='nav2_planner',
                plugin='nav2_planner::PlannerServer',
                name='planner_server',
                parameters=[params, {'use_sim_time': True}],
                remappings=TF_REMAPS,
            ),
            ComposableNode(
                package='nav2_behaviors',
                plugin='behavior_server::BehaviorServer',
                name='behavior_server',
                parameters=[params, {'use_sim_time': True}],
                remappings=TF_REMAPS + [('cmd_vel', drive)],
            ),
            # Passes cmd_vel_raw on to cmd_vel_nav (twist_mux), slower while something is close
            ComposableNode(
                package='nav2_collision_monitor',
                plugin='nav2_collision_monitor::CollisionMonitor',
                name='collision_monitor',
                parameters=[params, {'use_sim_time': True}],
                remappings=TF_REMAPS,
            ),
            ComposableNode(
                package='nav2_bt_navigator',
                plugin='nav2_bt_navigator::BtNavigator',
                name='bt_navigator',
                parameters=[params, {'use_sim_time': True}],
                remappings=TF_REMAPS,
            ),
            # Switches the servers on in this order; the navigator last, once everything it calls is ready
            ComposableNode(
                package='nav2_lifecycle_manager',
                plugin='nav2_lifecycle_manager::LifecycleManager',
                name='lifecycle_manager_navigation',
                parameters=[{'node_names': ['controller_server', 'planner_server', 'behavior_server', 'collision_monitor',
                                            'bt_navigator'],
                             'autostart': True, 'use_sim_time': True}],
            ),
        ],
    )

    # Fast DDS settings for every process started here (warehouse_husky config/fastdds_profile.xml explains
    # why): without them, the answer to "load this node" was sometimes lost and start-up hung
    fastdds_profile = SetEnvironmentVariable(
        'FASTRTPS_DEFAULT_PROFILES_FILE',
        os.path.join(get_package_share_directory('warehouse_husky'), 'config', 'fastdds_profile.xml'))

    # The real scan plus the outlines of the other robots, for the costmaps (see scripts/other_robots.py)
    other_robots = Node(
        package='warehouse_navigation',
        executable='other_robots.py',
        name='other_robots',
        parameters=[{'use_sim_time': True}],
        remappings=TF_REMAPS,
        output='screen',
    )

    # Stops this robot before it drives into another one (see scripts/traffic_guard.py)
    traffic_guard = Node(
        package='warehouse_navigation',
        executable='traffic_guard.py',
        name='traffic_guard',
        parameters=[{'use_sim_time': True}],
        remappings=TF_REMAPS,
        output='screen',
    )

    turn_boost = Node(
        package='warehouse_navigation',
        executable='turn_boost.py',
        name='turn_boost',
        parameters=[{'use_sim_time': True,
                     'min_turn': PythonExpression(["0.35 if '", robot_type, "' == 'mir' else 0.8"]),
                     'min_command': PythonExpression(["0.04 if '", robot_type, "' == 'mir' else 0.1"])}],
        condition=IfCondition(PythonExpression(boosted)),
        output='screen',
    )

    return LaunchDescription([
        fastdds_profile,
        DeclareLaunchArgument('x', default_value='-1.5', description='Robot spawn x (same as husky.launch.py)'),
        DeclareLaunchArgument('y', default_value='2.0', description='Robot spawn y'),
        DeclareLaunchArgument('yaw', default_value='0.0', description='Robot spawn yaw (rad)'),
        DeclareLaunchArgument('rviz', default_value='true', description='Open RViz'),
        DeclareLaunchArgument('localization', default_value='ground_truth',
                              description='ground_truth (exact position from Gazebo) or amcl'),
        DeclareLaunchArgument('robot_type', default_value='husky',
                              description='husky, jackal, or mir: sets the robot outline in the costmaps'),
        DeclareLaunchArgument('namespace', default_value='husky1', description='Robot to navigate (its namespace)'),
        DeclareLaunchArgument('other_namespace', default_value='husky2',
                              description='Other robot whose pose and route RViz also shows'),
        DeclareLaunchArgument('third_namespace', default_value='jackal1',
                              description='Third robot whose pose and route RViz shows (purple)'),
        localization,   # puts its own nodes under the namespace
        GroupAction([PushRosNamespace(LaunchConfiguration('namespace')), container, other_robots, traffic_guard,
                     turn_boost]),
    ])
