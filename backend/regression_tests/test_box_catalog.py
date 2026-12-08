"""C2b: the committed box catalog is what the simulation files say (drift check) and spot facts hold."""

import importlib.util
import json
import shutil

import pytest
from test_stress_failures import BACKEND

REPO = BACKEND.parent
SIM = REPO / "Sim"
CATALOG = BACKEND / "data/box_catalog.json"

# the generator reads the Sim YAML; the backend runtime reads only the JSON
pytest.importorskip("yaml")
_spec = importlib.util.spec_from_file_location(
    "build_box_catalog", BACKEND / "scripts/build_box_catalog.py"
)
assert _spec is not None and _spec.loader is not None
generator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(generator)

pytestmark = pytest.mark.skipif(not SIM.is_dir(), reason="needs the Sim sources")


@pytest.fixture(scope="module")
def catalog():
    return json.loads(CATALOG.read_text())


def test_committed_catalog_equals_a_fresh_generation():
    assert generator.render(generator.build(SIM)) == CATALOG.read_text()
    assert generator.main(["--check"]) == 0


@pytest.mark.parametrize(
    "mutate",
    [
        lambda c: c["boxes"]["box_a_037"].update(mass_kg=3.0),
        lambda c: c["boxes"]["box_a_037"]["shelf"].update(level=3),
        lambda c: c["boxes"]["box_a_037"]["approach"].update(approach_id="rack_a2_1/-/0,0"),
        lambda c: c["sources"].update({next(iter(c["sources"])): "0" * 64}),
    ],
)
def test_drift_check_fails_on_any_single_change(tmp_path, catalog, mutate):
    changed = json.loads(json.dumps(catalog))
    mutate(changed)
    stale = tmp_path / "box_catalog.json"
    stale.write_text(generator.render(changed))
    assert generator.main(["--check", "--out", str(stale)]) == 1


def test_generator_refuses_sources_that_disagree(tmp_path):
    sim = tmp_path / "Sim"
    for path in generator.SOURCES.values():
        (sim / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(SIM / path, sim / path)
    waypoints = sim / generator.SOURCES["waypoints"]
    fact = "in front of box A-037 (rack_a2_1, level 2)', rack: rack_a2_1, level: 2,"
    text = waypoints.read_text()
    assert text.count(fact) == 1
    waypoints.write_text(text.replace(fact, fact.replace("level: 2,", "level: 4,")))
    assert generator.main(["--sim-root", str(sim), "--out", str(tmp_path / "out.json")]) == 2


def test_catalog_covers_every_box(catalog):
    boxes = catalog["boxes"]
    assert len(boxes) == 575
    assert sum(entry["shelf"] is not None for entry in boxes.values()) == 533
    assert sum(entry["approach"] is not None for entry in boxes.values()) == 519
    assert {entry["mass_kg"] for entry in boxes.values()} == {2.0, 4.0, 8.0}
    assert all(entry["approach"] is None for entry in boxes.values() if entry["shelf"] is None)
    topo = json.loads((BACKEND / "data/topo_graph.json").read_text())["nodes"]
    assert set(boxes) == {node for node, attrs in topo.items() if attrs["type"] == "box"}
    assert set(catalog["sources"]) == {f"Sim/{path}" for path in generator.SOURCES.values()}


def test_spot_facts_and_shared_approaches(catalog):
    boxes = catalog["boxes"]
    a032, a034 = boxes["box_a_032"], boxes["box_a_034"]
    assert (a032["shelf"]["rack"], a032["shelf"]["side"], a032["shelf"]["level"]) == (
        "rack_a2_1",
        -1,
        2,
    )
    assert (a032["approach"]["x"], a032["approach"]["y"]) == (-0.66, 0.36)
    assert (a034["shelf"]["rack"], a034["shelf"]["side"]) == ("rack_a2_1", 1)
    shared = {boxes[f"box_a_03{i}"]["approach"]["approach_id"] for i in (1, 2, 3)}
    assert shared == {"rack_a2_1/-/-0.66,0.36"}
    assert a034["approach"]["approach_id"] not in shared
    assert boxes["box_a_147"]["shelf"] is None and boxes["box_a_147"]["approach"] is None
    assert boxes["box_a_007"]["shelf"]["level"] == 1 and boxes["box_a_007"]["approach"] is None
    # rack-frame size: a box turned 90 degrees on its rack swaps depth and width
    d004 = boxes["box_d_004"]
    assert (d004["shelf"]["depth_m"], d004["shelf"]["width_m"]) == (0.4, 0.85)
    assert boxes["box_c_012"]["shelf"]["depth_m"] == 0.78


def test_rack_facts_agree_with_the_waypoints(catalog):
    yaml = pytest.importorskip("yaml")
    places = yaml.safe_load((SIM / generator.SOURCES["waypoints"]).read_text())["places"]
    for box_id, entry in catalog["boxes"].items():
        stand = places.get(f"shelf_{box_id}")
        if entry["approach"] is None:
            assert stand is None or entry["shelf"] is None, box_id
            continue
        shelf = entry["shelf"]
        assert (stand["rack"], stand["level"], stand["side"]) == (
            shelf["rack"],
            shelf["level"],
            shelf["side"],
        ), box_id


def test_generator_reports_a_box_without_size_as_a_source_error(tmp_path):
    sim = tmp_path / "Sim"
    for path in generator.SOURCES.values():
        (sim / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(SIM / path, sim / path)
    semantic = sim / generator.SOURCES["semantic"]
    boxes = json.loads(semantic.read_text())
    del boxes["box_A_037"]["physical_dimensions"]
    semantic.write_text(json.dumps(boxes))
    out = tmp_path / "out.json"
    assert generator.main(["--sim-root", str(sim), "--out", str(out), "--check"]) == 2
