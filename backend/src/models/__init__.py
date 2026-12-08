from .BaseDataModel import BaseDataModel
from .MissionModel import MissionModel
from .RobotModel import RobotModel
from .TaskModel import TaskModel


class Database(RobotModel, MissionModel, TaskModel):
    """Expose the three model APIs through a single shared connection pool."""


__all__ = ["BaseDataModel", "Database", "MissionModel", "RobotModel", "TaskModel"]
