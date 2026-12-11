"""Application exceptions - used across all layers."""


class CipherError(Exception):
    """Base exception for all application errors."""

    pass


class EntityAlreadyExistsError(CipherError):
    """Raised when an entity with a unique constraint already exists."""

    def __init__(self, entity_name: str, field: str, value: str):
        self.entity_name = entity_name
        self.field = field
        self.value = value
        self.message = f"{entity_name} with {field} '{value}' already exists."
        super().__init__(self.message)


class EntityNotFoundError(CipherError):
    """Raised when a requested entity is missing."""

    def __init__(self, entity_name: str, identifier: str):
        self.entity_name = entity_name
        self.identifier = identifier
        self.message = f"{entity_name} with ID '{identifier}' not found."
        super().__init__(self.message)


class ValidationError(CipherError):
    """Raised when data validation fails."""

    def __init__(self, field: str, reason: str):
        self.field = field
        self.reason = reason
        self.message = f"Validation error on '{field}': {reason}"
        super().__init__(self.message)


class MergeConflictError(CipherError):
    """Two entities being merged hold different values for a one-value field (date of birth, sex).

    `conflicts` is `[{"field", "target_value", "source_value"}]`; the caller resends with a choice per field.
    """

    def __init__(self, conflicts: list[dict]):
        self.conflicts = conflicts
        self.message = "Choose a value for: " + ", ".join(c["field"].replace("_", " ") for c in conflicts)
        super().__init__(self.message)


class UnauthorizedError(CipherError):
    """Raised when user is not authorized."""

    pass


class ConfigurationError(CipherError):
    """Raised when configuration is invalid."""

    pass


class BackendNotImplementedError(CipherError):
    """A repository, or one of its methods, is not implemented on the configured backend.

    `support` is `planned` (will exist, not built yet) or `unsupported` (deliberately never).
    """

    def __init__(
        self, *, repository: str, backend: str, support: str, method: str | None = None, reason: str | None = None
    ):
        self.repository = repository
        self.backend = backend
        self.method = method
        self.support = support
        self.reason = reason
        target = f"{repository}.{method}" if method else repository
        self.message = f"{target} is {support} on {backend}, not implemented" + (f": {reason}" if reason else "")
        super().__init__(self.message)
