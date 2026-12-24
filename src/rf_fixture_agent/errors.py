from __future__ import annotations


class RfAgentError(RuntimeError):
    """Base error carrying a stable machine-readable code."""

    code = "RF_AGENT_ERROR"

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "message": self.message,
            "details": self.details,
        }


class ConfigError(RfAgentError):
    code = "CONFIG_ERROR"


class CliUnavailableError(RfAgentError):
    code = "CLI_UNAVAILABLE"


class CliCommandError(RfAgentError):
    code = "CLI_COMMAND_FAILED"


class ProjectValidationError(RfAgentError):
    code = "PROJECT_VALIDATION_FAILED"


class ProjectNotFoundError(ProjectValidationError):
    """The user supplied project path does not exist."""

    code = "PROJECT_NOT_FOUND"


class ProjectInvalidError(ProjectValidationError):
    """The .eprj3 entry file or one of its source documents is malformed."""

    code = "PROJECT_INVALID"


class ProjectOpenError(RfAgentError):
    code = "PROJECT_OPEN_FAILED"


class ProjectLoadError(RfAgentError):
    code = "PROJECT_LOAD_FAILED"


class IntentError(RfAgentError):
    code = "INTENT_UNSUPPORTED"


class ParameterValidationError(RfAgentError):
    code = "PARAM_INVALID"


class PrecheckError(RfAgentError):
    code = "PRECHECK_FAILED"


class ActionExecutionError(RfAgentError):
    code = "ACTION_FAILED"


class SaveVerificationError(RfAgentError):
    code = "SAVE_NOT_PERSISTED"


class ReadbackMismatchError(RfAgentError):
    code = "READBACK_MISMATCH"


class DrcRegressionError(RfAgentError):
    code = "DRC_REGRESSION"
