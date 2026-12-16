from types import MappingProxyType
from typing import Final

from sqlalchemy.exc import IntegrityError, SQLAlchemyError


class DomainError(Exception):
    """
    Generic exception type for domain-related errors
    """

    ...


class GenericDatabaseError(DomainError):
    pass


class UniquenessViolationError(GenericDatabaseError):
    pass


class ResourceNotFoundError(DomainError):
    pass


class ResourceDeletedError(DomainError):
    pass


class OperationUnderwayError(DomainError):
    pass


class CacheCoherenceError(DomainError):
    pass


class DuplicateRequestError(DomainError):
    pass


class ConflictingIntentError(DomainError):
    pass


DATABASE_EXCEPTION_MAPPING: Final[
    MappingProxyType[type[SQLAlchemyError], type[DomainError]]
] = MappingProxyType({IntegrityError: UniquenessViolationError})
