"""After a pick that ended in the planner's keep-out zone the bridge drives the robot out before it answers, and it tells
the backend what unstick.py did (H12, 2026-12-26). No robot and no Gazebo: pick.py and unstick.py are played by a stub.
Run with python3 in the ROS image (warehouse_navigation built)."""
import json
import os
import subprocess
import sys
from types import SimpleNamespace

sys.path.insert(0, os.environ.get('PICK_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
import pick_bridge as bridge  # noqa: E402

OUT = {'status': 'RECOVERED', 'cleared': ['global_costmap'], 'escaped': True, 'moved_m': 0.27, 'error': ''}
H12 = 'turn +89 deg (at 2.66 4.34 1.52)'         # husky1 with A-042: 0.60 m from the rack across
FREE = 'turn +91 deg (at -0.63 2.34 -1.57)'      # husky1 with A-037, the pick before


def run(mode, picked, unstick=OUT):
    """(programs started, the bridge's answer, the recorded result) of one request"""
    started, said, kept = [], [], []

    def program(cmd, **_):
        started.append(cmd[3])
        if cmd[3] == 'unstick.py' and unstick is None:
            raise subprocess.TimeoutExpired(cmd, bridge.LEAVE_S)
        out = {'go_to.py': {'success': True}, 'unstick.py': unstick}.get(cmd[3], picked)
        return SimpleNamespace(returncode=0, stdout=json.dumps(out), stderr='')

    node = bridge.PickBridge.__new__(bridge.PickBridge)
    node.busy, node.lock = {'husky1'}, bridge.threading.Lock()
    node.pub = SimpleNamespace(publish=lambda msg: said.append(json.loads(msg.data)))
    node.park = lambda robot: None
    node.record = lambda request, drive, result, stderr='': kept.append(result)
    real, bridge.subprocess.run = bridge.subprocess.run, program
    try:
        node.run({'id': '1', 'robot': 'husky1', 'box': '' if mode == 'unstick' else 'box_a_042', 'mode': mode})
    finally:
        bridge.subprocess.run = real
    assert len(said) == 1 and not node.busy
    return started, said[0], kept[0]


def carrying(*moves):
    return {'status': 'CARRYING', 'moves': list(moves)}


started, said, kept = run('pick', carrying(FREE, H12))
assert started == ['go_to.py', 'pick.py', 'unstick.py'] and said['status'] == 'CARRYING', (started, said)
assert kept['left_rack'] == OUT and 'escaped' not in said
for moves in ((H12, FREE), ()):                                        # free at the end, or no move known
    started, said, kept = run('pick', carrying(*moves))
    assert started == ['go_to.py', 'pick.py'] and said['status'] == 'CARRYING' and 'left_rack' not in kept, moves
started, said, _ = run('pick', {'status': 'NOT_HELD', 'moves': [H12]})      # no box: as before
assert started == ['go_to.py', 'pick.py'] and said['status'] == 'NOT_HELD'
started, said, kept = run('pick', carrying(H12), unstick=None)              # too long: the box is picked all the same
assert said['status'] == 'CARRYING' and kept['left_rack']['status'] == 'NOT_RECOVERED'
started, said, kept = run('conveyor', {'status': 'PLACED_ON_CONVEYOR', 'moves': []})
assert started == ['go_to.py', 'pick.py', 'unstick.py'] and kept['left_belt'] == OUT and 'escaped' not in said
started, said, _ = run('shelf', {'status': 'PLACED', 'moves': [H12]})       # a put on a shelf: as before
assert 'unstick.py' not in started
started, said, _ = run('unstick', None)
assert started == ['unstick.py'] and (said['status'], said['escaped'], said['moved_m']) == ('RECOVERED', True, 0.27)
print('ok')
