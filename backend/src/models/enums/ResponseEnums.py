from enum import Enum


class ResponseSignal(str, Enum):
    SUCCESS = "success"
    FAILED = "failed"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    UNAUTHORIZED = "unauthorized"
    FORBIDDEN = "forbidden"
    UNPROCESSABLE = "unprocessable_entity"
    SERVICE_UNAVAILABLE = "service_unavailable"
