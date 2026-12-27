"""The pre-mission Gazebo check (planner/preflight.py) on canned `ros2` output."""
from benchmark.scenario import load_scenario
from planner import preflight
from planner.preflight import SEP

NODES = '/husky1/ekf_filter_node\n/husky1/robot_state_publisher\n/mir1/ekf_filter_node\n'
ACTIONS = '/husky1/navigate_to_pose\n/mir1/navigate_to_pose\n'


def model_states(models):
    names = ''.join(f'- {n}\n' for n in models)
    poses = ''.join(f'- position:\n    x: {x}\n    y: {y}\n    z: {z}\n  orientation:\n    x: 0.0\n    y: 0.0\n'
                    f'    z: 0.0\n    w: 1.0\n' for x, y, z in models.values())
    return f'name:\n{names}pose:\n{poses}twist: []\n---\n'


def good_world(sc, fleet):
    L = fleet.locations
    models = {'ground_plane': (0, 0, 0),
              'husky1': (L['home_husky1']['x'] + 0.2, L['home_husky1']['y'], 0.1),
              'mir1': (L['home_mir1']['x'], L['home_mir1']['y'] - 0.3, 0.1)}
    for name, b in sc.items.items():
        p = L[b['pick_location']]
        models[preflight.gz_name(name)] = (p['x'] + 1.2, p['y'], b['z_bottom_m'] + b['size_m'][2] / 2)
    return models


def run(models, nodes=NODES, actions=ACTIONS):
    sc = load_scenario('S1')
    fleet = sc.fleet_config()
    out = nodes + SEP + '\n' + actions + SEP + '\n' + model_states(models)
    return preflight.check(out, fleet, ['husky1', 'mir1'], sc.states(fleet), sc.items)


def test_fresh_world_is_ready():
    sc = load_scenario('S1')
    assert run(good_world(sc, sc.fleet_config())) == []


def test_the_two_broken_runs_of_2026_12_12_are_caught():
    sc = load_scenario('S1')
    fleet = sc.fleet_config()
    # 1: husky1 launched twice
    problems = run(good_world(sc, fleet), nodes=NODES + '/husky1/ekf_filter_node\n')
    assert len(problems) == 1 and 'launched twice' in problems[0]
    # 2: world not restarted: box_D_006 on the floor at the receiving dock, mir1 there too
    m = good_world(sc, fleet)
    dock = fleet.locations['receiving_dock']
    m['box_D_006'] = (dock['x'], dock['y'], 0.15)
    m['mir1'] = (dock['x'] + 1, dock['y'], 0.1)
    problems = run(m)
    assert any('box_d_006 is not on its shelf' in p for p in problems)
    assert any('mir1 stands' in p and 'home_mir1' in p for p in problems)


def test_navigation_or_gazebo_missing():
    sc = load_scenario('S1')
    m = good_world(sc, sc.fleet_config())
    assert any('no /mir1/navigate_to_pose' in p for p in run(m, actions='/husky1/navigate_to_pose\n'))
    assert run({}) == ['no answer on /gazebo/model_states (is Gazebo running?)']
    sc_ = load_scenario('S1')
    assert preflight.check('garbage', sc_.fleet_config(), ['husky1'], {}, {})[0].startswith('could not read ROS')
    del m['mir1']
    assert 'mir1 is not in Gazebo' in run(m)


def test_humble_repr_format():
    """`ros2 topic echo --once /gazebo/model_states` on Humble prints the poses as reprs (2026-12-17)."""
    text = ("name:\n- ground_plane\n- husky1\npose:\n"
            "- geometry_msgs.msg.Pose(position=geometry_msgs.msg.Point(x=0.0, y=0.0, z=0.0), "
            "orientation=geometry_msgs.msg.Quaternion(x=0.0, y=0.0, z=0.0, w=1.0))\n"
            "- geometry_msgs.msg.Pose(position=geometry_msgs.msg.Point(x=-1.4987, y=2.0013, z=0.1323), "
            "orientation=geometry_msgs.msg.Quaternion(x=0.0, y=0.0, z=1.2e-05, w=1.0))\n"
            "twist:\n- geometry_msgs.msg.Twist(linear=geometry_msgs.msg.Vector3(x=0.0, y=0.0, z=0.0))\n---\n")
    m = preflight.parse_model_states(text)
    assert m['husky1'] == (-1.4987, 2.0013, 0.1323) and m['ground_plane'] == (0.0, 0.0, 0.0)
    assert preflight.parse_model_states('not: [yaml') == {}


def test_cut_list_does_not_crash_and_the_flag_is_used():
    """Without --full-length the list ends in '...' (2026-12-17: the first check crashed on it)."""
    text = "name:\n- ground_plane\n- '...'\npose:\n- position:\n    x: 1.0\n    y: 2.0\n    z: 0.0\n- '...'\n---\n"
    assert preflight.parse_model_states(text) == {'ground_plane': (1.0, 2.0, 0.0)}
    assert '--full-length' in preflight.SCRIPT


def test_a_box_fixed_in_this_world_is_named():
    """S1H was written for llm-hetro's world, where box_C_107 can be lifted; in this one it is static."""
    sc = load_scenario('S1H')
    fleet = sc.fleet_config()
    assert fleet.items['box_c_107'].get('fixed')
    models = "name:\n- box_C_107\npose:\n- position: {x: 22.461, y: 14.236, z: 0.5542}\n"
    out = f'{SEP}\n{SEP}\n{models}'
    problems = preflight.check(out, fleet, [], {}, {'box_c_107': sc.items['box_c_107']})
    assert len(problems) == 1 and 'fixed in place in this world' in problems[0], problems
