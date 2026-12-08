"""Jackal in Gazebo Classic, ready for Nav2: the same setup as warehouse_husky husky.launch.py, for a Jackal.

Compared with jackal_gazebo/launch/gazebo.launch.py it:
  * uses our urdf/jackal.urdf.xacro: upstream body, a 2D lidar on a tower at the Husky lidar's height (topic scan),
    contact sensors and ground truth
  * publishes odom -> base_link from an EKF (config/ekf.yaml) that fuses the wheel speed with the IMU
    gyroscope, because the skid-steer wheels misjudge turns
  * runs every node on simulation time
  * routes Nav2 (cmd_vel_nav) through twist_mux, below keyboard teleop (cmd_vel)
  * puts every topic, node and Gazebo plugin of the robot under its namespace (default jackal1):
    /jackal1/scan, /jackal1/odometry/filtered... The Gazebo model has the same name.
  * gives each robot its own TF tree: /tf and /tf_static are remapped to /jackal1/tf and /jackal1/tf_static,
    so frame names stay plain (map, odom, base_link) and two robots do not overwrite each other

Usage (inside the container), alone or joining a running Gazebo (gazebo:=false), e.g. next to the Huskies:
  ros2 launch warehouse_jackal jackal.launch.py world_path:=Our_Structured_Warehouse/Our_Structured_Warehouse.world
  ros2 launch warehouse_jackal jackal.launch.py gazebo:=false namespace:=jackal1 x:=-2.5 y:=3.0
With a UR3e arm on the rear mount (warehouse_husky urdf/ur_arm.urdf.xacro), folded once it is up:
  ros2 launch warehouse_jackal jackal.launch.py gazebo:=false namespace:=jackal1 x:=-5.5 y:=4.0 arm:=ur3e
"""
import importlib.util
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, ExecuteProcess, OpaqueFunction, RegisterEventHandler,
                            SetEnvironmentVariable)
from launch.conditions import IfCondition
from launch.event_handlers import OnProcessExit
from launch.substitutions import (Command, EnvironmentVariable, FindExecutable, LaunchConfiguration,
                                  PythonExpression)
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue

# Each robot has its own TF tree, /<namespace>/tf, with plain frame names (the usual Nav2 multi-robot setup).
# Every node that publishes or reads TF gets these remappings.
TF_REMAPS = [('/tf', 'tf'), ('/tf_static', 'tf_static')]


def start_gzserver(context):
    """gzserver with the world at physics_hz steps per second (warehouse_husky husky.launch.py world_at_rate)"""
    spec = importlib.util.spec_from_file_location('husky_launch', os.path.join(
        get_package_share_directory('warehouse_husky'), 'launch', 'husky.launch.py'))
    husky_launch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(husky_launch)
    world = husky_launch.world_at_rate(LaunchConfiguration('world_path').perform(context),
                                       LaunchConfiguration('physics_hz').perform(context))
    return [ExecuteProcess(cmd=['gzserver', '-s', 'libgazebo_ros_init.so', '-s', 'libgazebo_ros_factory.so', world],
                           output='screen')]


def _robot_actions(context):
    description_share = get_package_share_directory('jackal_description')
    pkg_share = get_package_share_directory('warehouse_jackal')
    control_config = os.path.join(pkg_share, 'config', 'control.yaml')
    twist_mux_config = os.path.join(pkg_share, 'config', 'twist_mux.yaml')
    ekf_config = os.path.join(pkg_share, 'config', 'ekf.yaml')
    # Controller event handlers run after the other robots' launch arguments may have changed.
    namespace = LaunchConfiguration('namespace').perform(context)
    arm = LaunchConfiguration('arm').perform(context)

    # Our own top-level xacro (urdf/jackal.urdf.xacro): the upstream Jackal body plus our lidar and contact sensors,
    # with every Gazebo plugin in the robot's namespace
    robot_description = ParameterValue(Command([
        FindExecutable(name='xacro'), ' ',
        os.path.join(pkg_share, 'urdf', 'jackal.urdf.xacro'),
        ' gazebo_controllers:=', control_config,
        ' namespace:=', namespace,
        ' arm:=', arm,
    ]), value_type=str)

    # Fast DDS settings for every process started here (warehouse_husky config/fastdds_profile.xml explains why):
    # without them, service answers were sometimes lost while several robots started, and start-up hung
    fastdds_profile = SetEnvironmentVariable(
        'FASTRTPS_DEFAULT_PROFILES_FILE',
        os.path.join(get_package_share_directory('warehouse_husky'), 'config', 'fastdds_profile.xml'))

    # Lets Gazebo resolve model://jackal_description/... and model://husky_description/... meshes (Huskies may join
    # this Gazebo later); without it, Gazebo tries to download them and stalls for about 100 s.
    gz_model_path = SetEnvironmentVariable('GAZEBO_MODEL_PATH', [
        EnvironmentVariable('GAZEBO_MODEL_PATH', default_value=''),
        ':/usr/share/gazebo-11/models/:',
        os.path.dirname(description_share), ':',
        os.path.dirname(get_package_share_directory('husky_description')),
    ])

    gzserver = OpaqueFunction(function=start_gzserver, condition=IfCondition(LaunchConfiguration('gazebo')))
    gzclient = ExecuteProcess(cmd=['gzclient'], output='screen', condition=IfCondition(PythonExpression([
        "'", LaunchConfiguration('gazebo'), "' == 'true' and '", LaunchConfiguration('gui'), "' == 'true'"])))

    robot_state_publisher = Node(
        package='robot_state_publisher',
        executable='robot_state_publisher',
        namespace=namespace,
        parameters=[{'robot_description': robot_description, 'use_sim_time': True}],
        remappings=TF_REMAPS,
        output='screen',
    )

    spawn_robot = Node(
        package='gazebo_ros',
        executable='spawn_entity.py',
        name='spawn_jackal',
        namespace=namespace,
        # The Gazebo model is named after the namespace (two models cannot share a name). The plugins' namespace
        # is already in the robot description (no -robot_namespace: see warehouse_husky urdf/husky.urdf.xacro)
        # The full warehouse can take more than Gazebo's 30 s default on a cold start.
        arguments=['-entity', namespace, '-topic', 'robot_description', '-timeout', '120',
                   '-x', LaunchConfiguration('x'), '-y', LaunchConfiguration('y'),
                   '-z', '0.1', '-Y', LaunchConfiguration('yaw')],
        output='screen',
    )

    spawn_joint_state_broadcaster = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['joint_state_broadcaster', '-c', ['/', namespace, '/controller_manager']],
        output='screen',
    )
    spawn_velocity_controller = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['jackal_velocity_controller', '-c', ['/', namespace, '/controller_manager'],
                   '--param-file', control_config],
        output='screen',
    )

    # The arm's controller, only when the robot has an arm; then the arm is folded into its travel pose
    spawn_arm_controller = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['arm_controller', '-c', ['/', namespace, '/controller_manager']],
        output='screen',
        condition=IfCondition(PythonExpression(["'", arm, "' != 'none'"])),
    )
    fold_arm = Node(
        package='warehouse_husky',
        executable='arm_pose.py',
        name='fold_arm',
        arguments=['travel', '--robot', namespace],
        output='screen',
    )

    # cmd_vel sources (keyboard on /cmd_vel, Nav2 on /cmd_vel_nav) -> wheel controller
    twist_mux = Node(
        package='twist_mux',
        executable='twist_mux',
        namespace=namespace,
        parameters=[twist_mux_config, {'use_sim_time': True}],
        remappings=[('cmd_vel_out', 'jackal_velocity_controller/cmd_vel_unstamped')],
        output='screen',
    )

    # wheels + gyroscope -> odom -> base_link (on the robot's own tf) and odometry/filtered
    ekf = Node(
        package='robot_localization',
        executable='ekf_node',
        name='ekf_filter_node',
        namespace=namespace,
        parameters=[ekf_config],
        remappings=TF_REMAPS,
        output='screen',
    )

    return [
        fastdds_profile,
        gz_model_path,
        gzserver,
        gzclient,
        robot_state_publisher,
        RegisterEventHandler(OnProcessExit(
            target_action=spawn_robot,
            on_exit=lambda event, _: [spawn_joint_state_broadcaster] if event.returncode == 0 else [],
        )),
        RegisterEventHandler(OnProcessExit(target_action=spawn_joint_state_broadcaster,
                                           on_exit=[spawn_velocity_controller, spawn_arm_controller])),
        RegisterEventHandler(OnProcessExit(target_action=spawn_arm_controller, on_exit=[fold_arm])),
        spawn_robot,
        twist_mux,
        ekf,
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('world_path', default_value='',
                              description='World file, relative to Sim/worlds or absolute; empty world if unset'),
        DeclareLaunchArgument('gui', default_value='true', description='Open the Gazebo window'),
        DeclareLaunchArgument('physics_hz', default_value='500',
                              description='Physics steps per simulated second (500: up to 2x faster than the '
                                          "world's own 1000; 0 = as in the world file)"),
        DeclareLaunchArgument('gazebo', default_value='true',
                              description='Start Gazebo; false to add this robot to a Gazebo that is already running'),
        DeclareLaunchArgument('namespace', default_value='jackal1',
                              description='Robot name: namespace of its topics and nodes, and its Gazebo model name'),
        DeclareLaunchArgument('arm', default_value='none', description='Arm on the rear mount: none or ur3e'),
        DeclareLaunchArgument('x', default_value='-2.5'),
        DeclareLaunchArgument('y', default_value='3.0'),
        DeclareLaunchArgument('yaw', default_value='0.0'),
        OpaqueFunction(function=_robot_actions),
    ])
