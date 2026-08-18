from enum import Enum


class SeverityEnum(str, Enum):
    alert = "alert"
    detection = "detection"
    intrusion = "intrusion"
    loitering = "loitering"
    abandoned = "abandoned"
    theft = "theft"
