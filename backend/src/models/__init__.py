from .BaseDataModel import BaseDataModel
from .box_moves import BoxMoveModel
from .handover import HandoverModel
from .mission_cancellation import MissionCancellationModel
from .mission_completion import MissionCompletionModel
from .mission_plan import MissionPlanModel
from .mission_questions import MissionQuestionModel
from .MissionModel import MissionModel
from .person_questions import PersonQuestionModel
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
    MissionQuestionModel,
    MissionCompletionModel,
    TaskModel,
    TaskFailureModel,
    HandoverModel,
    PersonQuestionModel,
    TaskQueryModel,
    BoxMoveModel,
    RobotWorkModel,
):
    """Expose the model APIs through a single shared connection pool."""


__all__ = [
    "BaseDataModel",
    "BoxMoveModel",
    "Database",
    "HandoverModel",
    "MissionCancellationModel",
    "MissionCompletionModel",
    "MissionModel",
    "MissionPlanModel",
    "MissionQuestionModel",
    "PersonQuestionModel",
    "RobotModel",
    "RobotStatusModel",
    "RobotTelemetryModel",
    "RobotWorkModel",
    "TaskFailureModel",
    "TaskModel",
    "TaskQueryModel",
]
