"""Fehler mit verständlicher Meldung für Menschen."""


class ToolError(Exception):
    """Ein Fehler, dessen Text direkt angezeigt werden kann.

    `hint` ist ein optionaler Tipp, was man tun kann.
    """

    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        if self.hint:
            return f"{self.message}\n→ {self.hint}"
        return self.message


class ConfigError(ToolError):
    pass


class SpeakerError(ToolError):
    pass


class SpeakerUnreachable(SpeakerError):
    """Lautsprecher antwortet nicht (aus, andere IP, anderes Netz)."""


class BridgeError(ToolError):
    pass
