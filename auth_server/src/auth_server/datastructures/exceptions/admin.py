class AdminOperationalError(Exception):
    """
    Base class for all admin operational errors,
    including all session-related errors
    """

    ...


class AdminSessionError(AdminOperationalError): ...


class InvalidaSessionError(AdminSessionError): ...


class MissingSessionError(AdminSessionError): ...


class AdminPendingDeletionError(AdminOperationalError): ...


class AdminPendingLockError(AdminOperationalError): ...
