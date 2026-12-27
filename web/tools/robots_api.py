"""The project's backend for the web page, in one process: the API, the dispatcher and the mission planner.

tools/gazebo.py runs this inside the backend image, next to a running Gazebo fleet. It changes nothing in the backend.
It only sets it up the way the project's own Gazebo runs do (benchmarks/runtime.py): the three robots registered with
their real arms and limits, the compact planner prompt, and the robots' traffic messages switched on.
"""

import asyncio
import contextlib
import logging
import sys

import uvicorn
from helpers.fleet import fleet_catalog
from main import app
from models import Database
from stores.agents.graph import build_graph
from stores.agents.worker import MissionWorker
from stores.llm import build_llm
from stores.redis.RedisStore import RedisStore
from stores.topo.TopoGraphStore import TopoGraphStore


class Worker(MissionWorker):
    """One mission or failure at a time per id.

    The worker hears of each one twice, from the message and from its own sweep. Only one answer is ever used, but
    without this the model could be asked, and paid, twice for the same thing.
    """

    def __init__(self, *args, **more):
        super().__init__(*args, **more)
        self.busy = {}

    async def alone(self, handle, data, name):
        async with self.busy.setdefault(data.get(name), asyncio.Lock()):
            return await handle(data)  # it first looks in the database whether there is still something to do

    async def _handle_mission(self, data):
        return await self.alone(super()._handle_mission, data, "mission_id")

    async def _handle_failure(self, data):
        return await self.alone(super()._handle_failure, data, "task_id")


async def main(port):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    db, redis, topo = Database(), RedisStore(), TopoGraphStore()
    await db.connect()
    await redis.connect()
    fleet = fleet_catalog()
    for robot, has in fleet.items():  # before the API starts: it listens to the robots it finds in the database
        await db.register_robot(robot, "home", has["robot_type"], has["capabilities"], has["specs"])

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="info", access_log=False))
    serving = asyncio.create_task(server.serve())
    while not server.started and not serving.done():
        await asyncio.sleep(0.1)
    if serving.done():
        return
    for robot in fleet:
        await app.state.rosbridge.subscribe_robot(robot, traffic=True)

    graph = build_graph(
        db=db, topo=topo, llm=build_llm(), redis_client=redis, enable_closed_loop_patch=True,
        validator_max_retries=2, targeted_retrieval=True, box_facts=True, planner_prompt="compact",
    )  # fmt: skip
    planning = asyncio.create_task(Worker(db=db, topo=topo, redis_client=redis, graph=graph).run_forever())
    await asyncio.wait([serving, planning], return_when=asyncio.FIRST_COMPLETED)
    server.should_exit = True
    planning.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await planning
    await serving


asyncio.run(main(int(sys.argv[1])))
