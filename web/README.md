# Warehouse Missions

A page where you write a mission and watch the three robots carry it out: a moving map of the warehouse (flat or 3D), and a flowchart that shows how the work is planned, checked and handed to the robots.

```
python3 web/server.py
```

Then open http://127.0.0.1:8080. It needs only Python 3.10 or newer and a browser with WebGL 2. Nothing is downloaded.

## Three ways to watch

| | Where it comes from | What is real |
|---|---|---|
| **Preview** | Rules built into the page | The map, boxes, lanes and robot limits. The driving is an estimate, not Gazebo physics. |
| **Recorded runs** | Logs of ten Gazebo runs, 16 to 25 December 2026 | Plans, robot positions, decisions and camera pictures |
| **Live** | Gazebo on this computer | Everything the backend reports, asked for once a second |

The page opens on a start screen with the mission box; the name at the top left brings you back to it. A link ending in `#run=two-swaps` or `#mission=Take A-037 to the dock` goes straight to that run.

In all three, the arm movements are drawn by the page: the logs hold no joint angles. A robot carries its box on its deck in the drawing. In recorded runs, the size of an obstacle is assumed (1.4 m), the box changes hands at a fixed share of each pick or put-down, and a step whose goal was changed on the way shows its last goal from the start.

## Missions in Gazebo

Write a mission and press **Run in Gazebo**. If Gazebo is closed, the page opens it, waits for the three robots and then sends your mission. This takes about a minute (a minute and a half the first time, when it also builds the robots' code). Later missions go straight to the same Gazebo.

```
python3 web/server.py                    with the Gazebo window
python3 web/server.py --no-window        without it, lighter
python3 web/server.py --code FOLDER      another checkout of the project
```

- **Which code runs:** `peter-merge` next to this checkout if it is there, else this one. It is only read: `Sim` and `backend` are copied to `web/.gazebo` at every start and run from there.
- **Planner:** Claude Sonnet on Amazon Bedrock when that checkout's `backend/.env` has AWS keys. Each mission costs a few cents on that account; a robot that gets stuck asks the model again. `--planner rules` is free, but it only understands "move X from A to B" and "go to A".
- **An unclear mission:** when the text does not say which box, how many or where ("Take the box there"), a chat with Claude opens on the map. Talk as you would in any chat, and ask it things too ("what boxes are in zone D?"). The robots start by themselves once it is clear which box goes where.
- **Boxes stay where the robots leave them.** Close Gazebo and open it again to put them all back.
- **Closing:** "Gazebo" at the top right, or Ctrl+C. Only containers this page started are stopped.
- One Gazebo at a time fits on a computer. If another one is open (a test, for example), the page says so and starts nothing.
- When something goes wrong, look in `web/.gazebo/logs`. Pictures the robots took when stuck are in `web/.gazebo/pictures`.
- It needs Docker with the project's images (`cyberscape/ros-humble:bridge`, `cyberscape/backend-tests`, `postgres:16-alpine`, `redis:7-alpine`) and `rsync`.

To use a backend that is already running instead: `python3 web/server.py --backend http://127.0.0.1:8000 --env-file path/to/backend/.env`. Only `AUTH_API_KEY` and `DATABASE_URL` are read from that file.

The API key stays in `server.py`; the browser never gets it. The page server listens on this computer only. The database is only read, for what the API does not give: which robot has a task, what a task waits for, the plan. `--no-database` turns that off.

The setup is the one of the project's own Gazebo runs, with one difference: the robots' heartbeat check is on, with longer limits (15 s and 120 s instead of 3 s and 10 s).

## Limits

- The preview planner is not the project's LLM. It knows English and Egyptian Arabic words for moving, swapping, ordering, choosing and inspecting. It says when it left out part of an English mission; it does not do this for Arabic.
- If a mission says "if the way is closed, go to ...", the preview shows the second choice as a note. It does not close the way.
- Robots in a preview keep their centres at least 1.3 m apart almost always. In about 2,000 random missions, 3 had a moment at 0.96 to 1.16 m.
- The preview does put a box from the floor back on a shelf. The arms in Gazebo cannot yet (hard mission H03), and the page says so.

## Checks

Open http://127.0.0.1:8080/tests/run.html. It plans and drives the 40 hard missions and 36 more. The rules were written while looking at these missions, so a full score does not say how well they do on new ones.

`tests/replay.py` plays a recorded run into the database of a **throwaway** backend, to try the live view without Gazebo.

## Files

- `server.py`, `tools/pg.py`: the local server and its small read-only Postgres client
- `tools/gazebo.py`, `tools/robots_api.py`: open and close Gazebo, and run the project's backend for it
- `tools/build_data.py`: rebuilds `public/data` from a checkout: `python3 web/tools/build_data.py path/to/checkout`
- `public/js/plan`, `public/js/sim`: preview planner and driving
- `public/js/timeline.js`: a run as "what was happening at second t"; map, flowchart and story all draw from it
- `public/js/scene`: the map, drawn with three.js
- `public/js/film/`: the animated film look. `cast.js` the robots as characters, `set.js` and `film.js` the start screen, `lens.js` its camera effects, `scenes.js` the live pictures in the left and right panels
- `public/js/ui`: flowchart, story, playback

three.js is under the MIT License (`public/vendor/three/LICENSE`). Barlow and IBM Plex Sans Arabic are under the SIL Open Font License.
