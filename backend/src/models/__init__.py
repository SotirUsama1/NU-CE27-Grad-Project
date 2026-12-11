from .BaseDataModel import BaseDataModel
from .box_moves import BoxMoveModel
from .MissionModel import MissionModel
from .robot_work import RobotWorkModel
from .RobotModel import RobotModel
from .TaskModel import TaskModel


class Database(RobotModel, MissionModel, TaskModel, BoxMoveModel, RobotWorkModel):
    """Expose the model APIs through a single shared connection pool."""


__all__ = [
    "BaseDataModel",
    "BoxMoveModel",
    "Database",
    "MissionModel",
    "RobotModel",
    "RobotWorkModel",
    "TaskModel",
]
