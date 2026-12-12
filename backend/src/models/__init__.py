from .BaseDataModel import BaseDataModel
from .box_moves import BoxMoveModel
from .mission_cancellation import MissionCancellationModel
from .mission_completion import MissionCompletionModel
from .mission_plan import MissionPlanModel
from .MissionModel import MissionModel
from .robot_status import RobotStatusModel
from .robot_telemetry import RobotTelemetryModel
from .robot_work import RobotWorkModel
from .RobotModel import RobotModel
from .task_failures import TaskFailureModel
from .task_queries import TaskQueryModel
from .TaskModel import TaskModel


class Database(
    RobotModel,
    RobotStatusModel,
    RobotTelemetryModel,
    MissionModel,
    MissionCancellationModel,
    MissionPlanModel,
    MissionCompletionModel,
    TaskModel,
    TaskFailureModel,
    TaskQueryModel,
    BoxMoveModel,
    RobotWorkModel,
):
    """Expose the model APIs through a single shared connection pool."""


__all__ = [
    "BaseDataModel",
    "BoxMoveModel",
    "Database",
    "MissionCancellationModel",
    "MissionCompletionModel",
    "MissionModel",
    "MissionPlanModel",
    "RobotModel",
    "RobotStatusModel",
    "RobotTelemetryModel",
    "RobotWorkModel",
    "TaskFailureModel",
    "TaskModel",
    "TaskQueryModel",
]
