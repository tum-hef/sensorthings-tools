from enum import Enum


class EntitySet(str, Enum):
    """SensorThings API entity set names as used in URL paths."""

    THINGS = "Things"
    LOCATIONS = "Locations"
    DATASTREAMS = "Datastreams"
    SENSORS = "Sensors"
    OBSERVED_PROPERTIES = "ObservedProperties"
    OBSERVATIONS = "Observations"
