"""Pieces shared by localization.launch.py and navigation.launch.py to run Nav2 for one robot of several."""
import os

import yaml
from launch.substitutions import PythonExpression
from nav2_common.launch import RewrittenYaml

# Each robot has its own TF tree, /<namespace>/tf, with plain frame names (the usual Nav2 multi-robot setup).
# Give these to the container (for the extra nodes created inside the servers, such as the costmaps) and to
# each composable node (composable nodes do not see the container's command-line remappings).
TF_REMAPS = [('/tf', 'tf'), ('/tf_static', 'tf_static')]

# Outline of each robot type around its base_link, for both costmaps (nav2_params.yaml has the Husky's).
#   husky   body 0.99 m long, wheels 0.69 m wide
#   jackal  0.52 x 0.44 m over the wheels and fenders (jackal_description)
#   mir     MiR-250 0.80 x 0.58 m chassis (warehouse_mir)
FOOTPRINTS = {
    'husky': '[[0.50, 0.345], [0.50, -0.345], [-0.50, -0.345], [-0.50, 0.345]]',
    'jackal': '[[0.26, 0.22], [0.26, -0.22], [-0.26, -0.22], [-0.26, 0.22]]',
    'mir': '[[0.40, 0.29], [0.40, -0.29], [-0.40, -0.29], [-0.40, 0.29]]',
}

# Turning settings of the controller (FollowPath) for robot types that need other values than nav2_params.yaml.
#   jackal  its wheels drag when it turns on the spot: measured in Gazebo, it stands still below about 0.55 rad/s
#           and turns at 0.45 when asked for 0.8. With the file's values (wz_std 0.16, wz_max 0.85) the controller asked
#           for 0.35 and waited for it to turn: 3-4 recoveries, 105-129 s from home to shelf_box_a_117. With these
#           it tries faster turns: no recovery, 43 s.
TURNING = {
    'jackal': {'wz_std': 0.4, 'wz_max': 1.5},   # rad/s
}


def nav2_params(pkg_share, namespace, robot_type='husky'):
    """nav2_params.yaml for the robot `namespace` (a launch substitution):
      * everything moved under '<namespace>:', so the node names in the file match the namespaced nodes
        (/husky1/amcl, /husky1/global_costmap/global_costmap...);
      * the costmaps' lidar topic set to /<namespace>/scan_costmap: the real scan plus the outlines of the other
        robots (scripts/other_robots.py), which the lidar beam passes over. In Humble a costmap resolves a relative
        topic inside its own namespace (/husky1/global_costmap/scan), so it must be written out in full;
      * both costmaps' footprint set to the outline of `robot_type` (a launch substitution, see FOOTPRINTS);
      * the collision monitor's slowdown zone of `robot_type` switched on, the other one off;
      * the controller's turning settings of `robot_type` (TURNING; the other types keep the file's values);
      * the behavior tree: config/navigate_wait_recovery.xml of this package (full path)."""
    scan = ['/', namespace, '/scan_costmap']
    footprint = PythonExpression([repr(FOOTPRINTS), "['", robot_type, "']"])

    def zone_on(zone_type):   # 'true' if the robot is of this type
        return PythonExpression(["'true' if '", robot_type, f"' == '{zone_type}' else 'false'"])

    source_file = os.path.join(pkg_share, 'config', 'nav2_params.yaml')
    with open(source_file) as f:
        follow_path = yaml.safe_load(f)['controller_server']['ros__parameters']['FollowPath']

    def turning(key):   # the value for the robot's type, or the one in the file
        values = {robot: own[key] for robot, own in TURNING.items()}
        return PythonExpression([repr(values), ".get('", robot_type, f"', {follow_path[key]})"])

    return RewrittenYaml(
        source_file=source_file,
        root_key=namespace,
        convert_types=True,
        param_rewrites={
            'global_costmap.global_costmap.ros__parameters.obstacle_layer.scan.topic': scan,
            'local_costmap.local_costmap.ros__parameters.obstacle_layer.scan.topic': scan,
            'global_costmap.global_costmap.ros__parameters.footprint': footprint,
            'local_costmap.local_costmap.ros__parameters.footprint': footprint,
            'collision_monitor.ros__parameters.slowdown_husky.enabled': zone_on('husky'),
            'collision_monitor.ros__parameters.slowdown_jackal.enabled': zone_on('jackal'),
            'collision_monitor.ros__parameters.slowdown_mir.enabled': zone_on('mir'),
            'controller_server.ros__parameters.FollowPath.wz_std': turning('wz_std'),
            'controller_server.ros__parameters.FollowPath.wz_max': turning('wz_max'),
            'bt_navigator.ros__parameters.default_nav_to_pose_bt_xml':
                os.path.join(pkg_share, 'config', 'navigate_wait_recovery.xml'),
        })
