class ProcessingError(Exception):
    """Non-retryable failure with a stable error code."""
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code
