"""Human-readable mappings for ArduPilot MAVLink enums."""

# ArduCopter flight modes
COPTER_MODES = {
    0: "STABILIZE",
    1: "ACRO",
    2: "ALT_HOLD",
    3: "AUTO",
    4: "GUIDED",
    5: "LOITER",
    6: "RTL",
    7: "CIRCLE",
    9: "LAND",
    11: "DRIFT",
    13: "SPORT",
    14: "FLIP",
    15: "AUTOTUNE",
    16: "POSHOLD",
    17: "BRAKE",
    18: "THROW",
    19: "AVOID_ADSB",
    20: "GUIDED_NOGPS",
    21: "SMART_RTL",
    22: "FLOWHOLD",
    23: "FOLLOW",
    24: "ZIGZAG",
    25: "SYSTEMID",
    26: "AUTOROTATE",
    27: "AUTO_RTL",
}

# Reverse lookup: name → number
COPTER_MODE_NUMBERS = {v: k for k, v in COPTER_MODES.items()}

# GPS fix types
GPS_FIX_TYPES = {
    0: "No GPS",
    1: "No Fix",
    2: "2D Fix",
    3: "3D Fix",
    4: "DGPS",
    5: "RTK Float",
    6: "RTK Fixed",
}

# MAV_TYPE
VEHICLE_TYPES = {
    0: "Generic",
    1: "Fixed Wing",
    2: "Quadrotor",
    3: "Coaxial",
    4: "Helicopter",
    13: "Hexarotor",
    14: "Octorotor",
    15: "Tricopter",
    20: "Ground Rover",
    21: "Boat",
    22: "Submarine",
}

# Fence actions
FENCE_ACTIONS = {
    0: "Report Only",
    1: "Guided",
    2: "Report Only",
    3: "RTL",
    4: "Land",
}

# Fence types (bitmask)
FENCE_TYPES = {
    1: "ALT_MAX",
    2: "CIRCLE",
    4: "POLYGON",
    8: "ALT_MIN",
}

# STATUSTEXT severity
SEVERITY_NAMES = {
    0: "EMERGENCY",
    1: "ALERT",
    2: "CRITICAL",
    3: "ERROR",
    4: "WARNING",
    5: "NOTICE",
    6: "INFO",
    7: "DEBUG",
}
