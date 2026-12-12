"""MiR-250 in Gazebo Classic, ready for Nav2 and multi-robot fleet coordination alongside Husky and Jackal.

Follows the exact same architecture as warehouse_husky husky.launch.py and warehouse_jackal jackal.launch.py:
  * uses urdf/mir.urdf.xacro: MiR-250 base, 2D lidar at the Husky/Jackal scan height (0.417 m), IMU,
    contact sensor, ground truth (ground_truth/odom), and optional UR arm + suction gripper + parking brake
  * publishes odom -> base_link from an EKF (config/ekf.yaml) fusing wheel odometry + IMU gyroscope
  * routes Nav2 (cmd_vel_nav) through twist_mux below keyboard teleop (cmd_vel) and traffic_stop lock
  * puts every topic, node, and Gazebo plugin under its namespace (default mir1) with its own TF tree
    (/mir1/tf, /mir1/tf_static) so other_robots.py and traffic_guard.py discover and coordinate it automatically

Usage (inside the container), alone or joining a running Gazebo (gazebo:=false):
  ros2 launch warehouse_mir mir.launch.py world_path:=Our_Structured_Warehouse/Our_Structured_Warehouse.world
  ros2 launch warehouse_mir mir.launch.py gazebo:=false namespace:=mir1 x:=0.0 y:=6.0 arm:=ur10e
Then launch Nav2 + fleet coordination:
  ros2 launch warehouse_navigation navigation.launch.py namespace:=mir1 robot_type:=mir x:=0.0 y:=6.0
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


def generate_launch_description():
    pkg_share = get_package_share_directory('warehouse_mir')
    control_config = os.path.join(pkg_share, 'config', 'control.yaml')
    twist_mux_config = os.path.join(pkg_share, 'config', 'twist_mux.yaml')
    ekf_config = os.path.join(pkg_share, 'config', 'ekf.yaml')
    namespace = LaunchConfiguration('namespace')

    robot_description = ParameterValue(Command([
        FindExecutable(name='xacro'), ' ',
        os.path.join(pkg_share, 'urdf', 'mir.urdf.xacro'),
        ' gazebo_controllers:=', control_config,
        ' namespace:=', namespace,
        ' arm:=', LaunchConfiguration('arm'),
    ]), value_type=str)

    fastdds_profile = SetEnvironmentVariable(
        'FASTRTPS_DEFAULT_PROFILES_FILE',
        os.path.join(get_package_share_directory('warehouse_husky'), 'config', 'fastdds_profile.xml'))

    # Resolve model://warehouse_mir, husky_description, and jackal_description meshes in Gazebo
    gz_model_path = SetEnvironmentVariable('GAZEBO_MODEL_PATH', [
        EnvironmentVariable('GAZEBO_MODEL_PATH', default_value=''),
        ':/usr/share/gazebo-11/models/:',
        os.path.dirname(pkg_share), ':',
        os.path.dirname(get_package_share_directory('husky_description')), ':',
        os.path.dirname(get_package_share_directory('jackal_description')),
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
        name='spawn_mir',
        namespace=namespace,
        arguments=['-entity', namespace, '-topic', 'robot_description',
                   '-x', LaunchConfiguration('x'), '-y', LaunchConfiguration('y'),
                   '-z', '0.05', '-Y', LaunchConfiguration('yaw')],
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
        arguments=['mir_velocity_controller', '-c', ['/', namespace, '/controller_manager']],
        output='screen',
    )

    spawn_arm_controller = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['arm_controller', '-c', ['/', namespace, '/controller_manager']],
        output='screen',
        condition=IfCondition(PythonExpression(["'", LaunchConfiguration('arm'), "' != 'none'"])),
    )
    fold_arm = Node(
        package='warehouse_husky',
        executable='arm_pose.py',
        name='fold_arm',
        arguments=['travel', '--robot', namespace],
        output='screen',
    )

    twist_mux = Node(
        package='twist_mux',
        executable='twist_mux',
        namespace=namespace,
        parameters=[twist_mux_config, {'use_sim_time': True}],
        remappings=[('cmd_vel_out', 'mir_velocity_controller/cmd_vel_unstamped')],
        output='screen',
    )

    ekf = Node(
        package='robot_localization',
        executable='ekf_node',
        name='ekf_filter_node',
        namespace=namespace,
        parameters=[ekf_config],
        remappings=TF_REMAPS,
        output='screen',
    )

    return LaunchDescription([
        DeclareLaunchArgument('world_path', default_value='',
                              description='World file, relative to Sim/worlds or absolute; empty world if unset'),
        DeclareLaunchArgument('gui', default_value='true', description='Open the Gazebo window'),
        DeclareLaunchArgument('physics_hz', default_value='500',
                              description='Physics steps per simulated second (500: up to 2x faster; 0 = world default)'),
        DeclareLaunchArgument('gazebo', default_value='true',
                              description='Start Gazebo; false to add this robot to a Gazebo that is already running'),
        DeclareLaunchArgument('namespace', default_value='mir1',
                              description='Robot name: namespace of its topics and nodes, and its Gazebo model name'),
        DeclareLaunchArgument('arm', default_value='none',
                              description='Optional UR arm on top deck: none, ur3e, ur5e, or ur10e'),
        DeclareLaunchArgument('x', default_value='0.0'),
        DeclareLaunchArgument('y', default_value='6.0'),
        DeclareLaunchArgument('yaw', default_value='0.0'),
        fastdds_profile,
        gz_model_path,
        gzserver,
        gzclient,
        robot_state_publisher,
        spawn_robot,
        spawn_joint_state_broadcaster,
        RegisterEventHandler(OnProcessExit(target_action=spawn_joint_state_broadcaster,
                                           on_exit=[spawn_velocity_controller])),
        RegisterEventHandler(OnProcessExit(target_action=spawn_velocity_controller,
                                           on_exit=[spawn_arm_controller])),
        RegisterEventHandler(OnProcessExit(target_action=spawn_arm_controller, on_exit=[fold_arm])),
        twist_mux,
        ekf,
    ])
