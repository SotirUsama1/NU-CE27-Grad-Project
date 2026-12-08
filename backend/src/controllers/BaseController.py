from fastapi import HTTPException, status

from models.enums import ResponseSignal

_ERROR_STATUS = {
    ResponseSignal.FAILED: status.HTTP_500_INTERNAL_SERVER_ERROR,
    ResponseSignal.NOT_FOUND: status.HTTP_404_NOT_FOUND,
    ResponseSignal.CONFLICT: status.HTTP_409_CONFLICT,
    ResponseSignal.UNAUTHORIZED: status.HTTP_401_UNAUTHORIZED,
    ResponseSignal.FORBIDDEN: status.HTTP_403_FORBIDDEN,
    ResponseSignal.UNPROCESSABLE: 422,
    ResponseSignal.SERVICE_UNAVAILABLE: status.HTTP_503_SERVICE_UNAVAILABLE,
}


class BaseController:
    @staticmethod
    def error(signal: ResponseSignal, *, detail: str) -> HTTPException:
        return HTTPException(status_code=_ERROR_STATUS[signal], detail=detail)
