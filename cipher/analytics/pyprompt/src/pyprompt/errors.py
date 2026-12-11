"""pyprompt error types."""


class PromptError(Exception):
    """Base class for pyprompt failures."""


class PromptPackNotFoundError(PromptError):
    """Requested a task/prompt pack that is not in the registry."""


class StructuredOutputError(PromptError):
    """The model did not return output matching the requested schema after all retries.

    `partial` holds what a cut-off output parsed to before anything was dropped, when there is any.
    """

    def __init__(self, message: str, *, partial: dict | None = None):
        super().__init__(message)
        self.partial = partial
