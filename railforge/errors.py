"""Railforge error types."""


class RailforgeError(Exception):
    """Structured error with a stable code for CLI handling."""

    def __init__(self, code, message=None, exit_code=1):
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.exit_code = exit_code

    def __str__(self):
        if self.message == self.code:
            return self.code
        return f"{self.code}: {self.message}"
