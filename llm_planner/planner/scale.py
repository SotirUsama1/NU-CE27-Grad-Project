"""Scenario 7, setup A (GP I report): the same mission with 2, 3, 5, 8 and 12 robots, every extra robot added
by configuration only (no planner code changes).

scale_fleet(fleet, n) returns a copy of the fleet with n robots:
    2: husky1, jackal1          3: + mir1 (the real fleet)          5: + husky2, mir2
    8: + jackal2, husky3, mir3  12: + jackal3, husky4, mir4, jackal4
A clone is its type's robot with another name: the same capabilities, size, arm and limits, and its own start
place home_<name> (a planner-only place, 2 m apart in a row west of the homes). The rules that name robots
("husky1 and mir1 from level 2", "only husky1 lifts tall boxes", "jackal1 at most 45 m") are rewritten to
name every robot of that type. MOCK ROBOTS ONLY: the clones do not exist in Gazebo.
"""
from __future__ import annotations

import copy

ORDER = ['husky1', 'jackal1', 'mir1', 'husky2', 'mir2', 'jackal2', 'husky3', 'mir3', 'jackal3', 'husky4', 'mir4',
         'jackal4']
BASE = {'husky': 'husky1', 'mir': 'mir1', 'jackal': 'jackal1'}
SIZES = (2, 3, 5, 8, 12)


def _type(name: str) -> str:
    return name.rstrip('0123456789')


def _join(names: list[str], word: str = 'and') -> str:
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + f' {word} ' + names[-1]


def scale_fleet(fleet, n: int):
    """A new FleetConfig with the first n robots of ORDER (the base fleet must have husky1, mir1, jackal1)."""
    if not 2 <= n <= len(ORDER):
        raise ValueError(f'fleet size {n}: 2..{len(ORDER)}')
    names = ORDER[:n]
    f = copy.deepcopy(fleet)
    for block in ('robot_capabilities', 'robot_morphology', 'robot_states', 'robot_specs'):
        src = getattr(fleet, block)
        out = {}
        for r in names:
            base = BASE[_type(r)]
            v = copy.deepcopy(src[base])
            if block == 'robot_specs':
                v.nav2_namespace = r
            if block == 'robot_states':
                v = {**v, 'location': f'home_{r}' if r != base else v['location']}
            out[r] = v
        setattr(f, block, out)
    f.robot_names = names
    k = 0
    for r in names:
        if f'home_{r}' not in f.locations:
            f.locations[f'home_{r}'] = {'x': -9.5 - 2.0 * k, 'y': 4.0, 'yaw': 0.0, 'kind': 'home', 'clearance': 1.0,
                                        'distance_to_target': 0.0, 'description': f'start place of {r} (virtual)'}
            k += 1
    by_type = {t: [r for r in names if _type(r) == t] for t in BASE}
    level2 = [r for r in names if f.robot_specs[r].shelf_group == 'huskies_level_2']
    rules = []
    for rule in f.task_specific_rules:
        rule = rule.replace('husky1 and mir1 from level 2', f'{_join(level2)} from level 2')
        if by_type['jackal']:
            rule = rule.replace('jackal1 from level 1', f'{_join(by_type["jackal"])} from level 1')
            rule = rule.replace('jackal1 can drive at most', f'{_join(by_type["jackal"])} can each drive at most')
        if by_type['husky']:
            rule = rule.replace('can only be lifted by husky1', f'can only be lifted by {_join(by_type["husky"], "or")}')
        rules.append(rule)
    f.task_specific_rules = rules
    if len(by_type['husky']) > 1:
        for r in by_type['husky']:
            f.robot_capabilities[r] = f.robot_capabilities[r].replace(
                'The only robot that can lift the tall 8 kg boxes',
                f'Like every Husky ({_join(by_type["husky"])}), one of the only robots that can lift the tall 8 kg boxes')
    return f
