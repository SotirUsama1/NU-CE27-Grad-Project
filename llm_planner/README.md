# llm_planner: how to run it

Type a plain sentence ("Bring the box from shelf A1 to Packing Station 1"). A cloud LLM turns it into a
checked plan for the robots husky1, mir1 and jackal1, and the robots carry it out, either as mock robots in
Python or as the real robots in the Gazebo warehouse (branch `llm-hetro`).

Developer notes (files, checker rules, prompt, deviations from CoMuRoS) are in [NOTES.md](NOTES.md).

## 1. One-time setup

On Ubuntu, from the repository root:

```bash
cd llm_planner
python3 -m venv ~/llm-venv && source ~/llm-venv/bin/activate      # optional, but keeps things clean
pip install "pydantic>=2" pytest pyyaml numpy scipy pillow
cp .env.example .env
```

Open `llm_planner/.env` and paste your key after `GROQ_API_KEY=`. A free key comes from
https://console.groq.com/keys. `GEMINI_API_KEY` is optional (a second, slower backend).
**Never commit `.env` or paste the key anywhere else**; git already ignores the file.

Check that everything works (no key or network needed):

```bash
python3 -m pytest -q          # all tests should pass
```

## 2. The console with mock robots (no Gazebo)

The quickest way to try commands. The robots are simulated in Python, about 5 times faster than real time.

```bash
cd llm_planner
python3 tools/web_console.py --provider groq
```

When the terminal prints `open http://localhost:8765`, open that address in a browser.

1. Type a sentence, or click one of the example commands, and press **Send** (or Enter).
2. The plan appears with its type (**independent**, **sequential** or **infeasible**). Check it, then press
   **Run this plan**, or **Cancel**.
3. Watch the robot cards: where each robot is, what it holds, what it is doing.
4. While the robots work you can type a change ("take it to the Receiving Dock instead"); the plan is redone.

Stop the console with **Ctrl+C** in its terminal. The terminal version takes the same options:
`python3 tools/operator_console.py --provider groq` (type `status`, `help` or `quit`).

## 3. Gazebo

### 3a. Start the Hetro world with the three robots

Seven terminals, opened in this order. Terminal 1 starts the container and Gazebo with husky1; terminals 2 to 6 each
start one launch inside the same container and stay open; terminal 7 is for checks. Copy each block as it is.

**Terminal 1, on the host: start the container `nu_llm_hetro`.** It mounts the repo's `Sim/models`, `Sim/worlds`
and `Sim/ros_ws`, the same mounts as `Sim/gzScripts/runGzClassic-Robots`, plus a fixed name so the planner can find it.

```bash
cd ~/NU-CE27-Grad-Project && git checkout llm-hetro && cd Sim
xhost +local:docker
docker run -it --rm --name nu_llm_hetro --net=host --privileged --gpus all \
  -e DISPLAY=$DISPLAY -e QT_X11_NO_MITSHM=1 -e NVIDIA_DRIVER_CAPABILITIES=all \
  -e HOST_UID=$(id -u) -e HOST_GID=$(id -g) \
  -v /tmp/.X11-unix:/tmp/.X11-unix:rw -v "${XAUTHORITY:-$HOME/.Xauthority}:/root/.Xauthority:rw" \
  -v $PWD/models:/main/models:rw -v $PWD/worlds:/main/worlds:rw -v $PWD/ros_ws:/main/ros_ws:rw \
  sotirusama/gzclassic:devvv bash
```

**Terminal 1, now inside the container: write the environment file, build, start the world with husky1.** The
file `/root/env.sh` is used by every other terminal. Wait until the Gazebo window shows the warehouse and the
Husky at home (about 50 s) before you go on.

```bash
cat > /root/env.sh <<'ENV'
source /usr/share/gazebo/setup.sh
source /opt/ros/humble/setup.bash
source /opt/ros2_robots/install/setup.bash
export GAZEBO_MODEL_PATH="$GAZEBO_MODEL_PATH:/main/models"
export GAZEBO_RESOURCE_PATH="$GAZEBO_RESOURCE_PATH:/main/worlds"
[ -f /main/ros_ws/install/setup.bash ] && source /main/ros_ws/install/setup.bash
cd /main
ENV
source /root/env.sh
cd /main/ros_ws && colcon build --symlink-install && chown -hR "$HOST_UID:$HOST_GID" build install log && cd /main
source /root/env.sh
ros2 launch warehouse_husky husky.launch.py world_path:=Our_Structured_Warehouse/Our_Structured_Warehouse.world \
  namespace:=husky1 arm:=ur10e x:=-1.5 y:=2.0
```

**Terminal 2, on the host: mir1** (no second Gazebo: `gazebo:=false`). Wait about 30 s until it stands in the world.

```bash
docker exec -it nu_llm_hetro bash -c "source /root/env.sh && ros2 launch warehouse_mir mir.launch.py gazebo:=false \
  namespace:=mir1 arm:=ur10e x:=-1.5 y:=4.0"
```

**Terminal 3, on the host: jackal1.** Wait about 30 s.

```bash
docker exec -it nu_llm_hetro bash -c "source /root/env.sh && ros2 launch warehouse_jackal jackal.launch.py gazebo:=false \
  namespace:=jackal1 arm:=ur3e x:=-5.5 y:=4.0"
```

**Terminals 4, 5 and 6, on the host: Nav2 for each robot**, one terminal each, about 10 s apart. Each one is told
the other two robots' names, so the robots see each other.

```bash
# Terminal 4
docker exec -it nu_llm_hetro bash -c "source /root/env.sh && ros2 launch warehouse_navigation navigation.launch.py \
  namespace:=husky1 robot_type:=husky other_namespace:=mir1 third_namespace:=jackal1 x:=-1.5 y:=2.0 rviz:=false"
```

```bash
# Terminal 5
docker exec -it nu_llm_hetro bash -c "source /root/env.sh && ros2 launch warehouse_navigation navigation.launch.py \
  namespace:=mir1 robot_type:=mir other_namespace:=husky1 third_namespace:=jackal1 x:=-1.5 y:=4.0 rviz:=false"
```

```bash
# Terminal 6
docker exec -it nu_llm_hetro bash -c "source /root/env.sh && ros2 launch warehouse_navigation navigation.launch.py \
  namespace:=jackal1 robot_type:=jackal other_namespace:=husky1 third_namespace:=mir1 x:=-5.5 y:=4.0 rviz:=false"
```

**Terminal 7, on the host: check, about a minute after the last launch.** Three `ekf_filter_node` lines (one per
robot; two for one robot means it was launched twice), and the three robots in `/gazebo/model_states`:

```bash
docker exec nu_llm_hetro bash -c "source /root/env.sh && ros2 node list | grep ekf_filter_node"
docker exec nu_llm_hetro bash -c "source /root/env.sh && ros2 topic echo --once --full-length /gazebo/model_states" \
  | grep -E '^- (husky1|mir1|jackal1)$'
```

The world is ready when both print three lines. Terminal 1 prints `[ERROR] ... Parameter 'hold_joints' has already been declared`
once per robot; that one is harmless. Leave terminals 1 to 6 open while you use the robots; closing
terminal 1 stops the container and everything in it.

**A fresh world later:** press Ctrl+C in terminals 6, 5, 4, 3, 2 and then 1's launch (not the container), wait until
they have stopped, and start the launches again from `ros2 launch warehouse_husky ...` in terminal 1.

You need: the Docker image `sotirusama/gzclassic:devvv`, the container started from `~/NU-CE27-Grad-Project`
on branch `llm-hetro`, the Hetro world, and husky1, mir1 and jackal1 launched once each with their Nav2.

Rules that matter:

- **Always start a fresh world.** Never use Gazebo's *Reset World*: it leaves robots and boxes in a state the
  planner does not expect.
- **Launch each robot once.** A robot launched twice gets two pose estimates and drives badly.
- Gazebo runs at about 0.28× real time, so a 5-minute mission takes about 15–20 minutes.

Check that Gazebo is up (the container name is in the last column of `docker ps`):

```bash
docker ps
docker exec nu_llm_hetro bash -c "source /opt/ros/humble/setup.bash && ros2 topic echo --once /gazebo/model_states" | head -5
```

### 3b. The console with the Gazebo robots

```bash
cd llm_planner
python3 tools/web_console.py --provider groq --container nu_llm_hetro --robots husky1 mir1 jackal1
```

It first checks Gazebo (`checking Gazebo...`). Then open http://localhost:8765 as in section 2; the header says
**Gazebo robots**. If it prints `NOT READY`, read the reasons:

| Message | What to do |
|---|---|
| `no answer on /gazebo/model_states` | Gazebo is not running in the container: start the world (3a). |
| a robot is not near its start place, or a box is not on its shelf | The world was used before: start a fresh one. |
| a robot launched twice (two EKF nodes) | Restart the world and launch each robot once. |

### 3c. One scenario in Gazebo, without the console

```bash
python3 tools/run_gazebo_mission.py S1 --provider groq --container nu_llm_hetro --robots husky1 mir1
```

S1 = two robots in parallel, S2 = jackal1 to the conveyor, S1H = three robots, S3 = two zones, S2H = handoff.
`--dry-run` prints the commands without moving anything.

## 4. What you can ask

Shelves with boxes the robots can pick: **A1–A5, D1, D2, D5**. Zones B and C have none on their shelves
(the planner answers "Cannot be done" and says why). The tall box **C-107** stands on the floor; only husky1
can lift it.

Places: Packing Station 1, the Receiving Dock, the truck, the west / east / south conveyor, Zones A–D, each
robot's home.

- "Bring the box from shelf A1 to Packing Station 1"
- "Bring the box from shelf A1 to Packing Station 1 and the box from shelf D1 to the Receiving Dock"
- "Bring the big box C-107 to Packing Station 1, the box from shelf D1 to the Receiving Dock and the small box
  from the bottom shelf of rack A5 to the south conveyor"
- "Send one robot to Zone A and another to Zone D"
- "Bring the box from shelf C1 to Packing Station 1" (refused: tall boxes on a shelf)

## 5. Problems

| Problem | Cause and fix |
|---|---|
| `Address already in use` | Another console is still running: Ctrl+C it, or `pkill -f tools/web_console.py`, or add `--port 8766`. |
| `HTTP 413 ... tokens per minute (TPM)` | The request was too big for Groq's free tier (8,000 tokens a minute): use a shorter command. |
| `... tokens per day (TPD)` | Groq's daily free limit is used up; it resets at about 08:40 Cairo time. Or use `--provider gemini`. |
| `HTTP 401` | The key in `.env` is wrong or missing. |
| A mission is very slow | Normal in Gazebo (0.28× real time). Robots sometimes stall; the planner retries a drive once by itself. |

## 6. The benchmark (optional)

```bash
python3 tools/run_benchmark.py --provider groq --runs 20      # every scenario, resumable; results in logs/bench/
python3 tools/run_scaling.py --provider groq --runs 3          # fleets of 2 to 12 robots
python3 tools/metrics.py                                       # tables from the logs
```

The free tier allows about 200,000 tokens a day (about 30 plans), so a full benchmark takes several days.
