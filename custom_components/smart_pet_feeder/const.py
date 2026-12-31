"""Constants."""

DOMAIN = "smart_pet_feeder"
CONF_LOCAL_KEY = "local_key"
CONF_UUID = "uuid"
CONF_USER_CODE = "user_code"
CONF_MEALS = "meals"
CONF_MEALS_BY = "meals_by"
CONF_BATTERY_LIMIT = "battery_limit"
CONF_LATE_MEALS = "late_meals"
# Minutes.
LATE_MEALS = ["0", "15", "30", "60"]
DEFAULT_LATE_MEALS = "30"
BATTERY_LIMITS = ["10", "20", "30", "40", "50"]
DEFAULT_BATTERY_LIMIT = "20"
MEALS_BY_AUTO = "auto"
MEALS_BY_FEEDER = "feeder"
MEALS_BY_HOME_ASSISTANT = "home_assistant"
# Jobs the user is reminded of. The setting is the job with "_days"; 0 is off.
UPKEEP = ("desiccant", "cleaning")
UPKEEP_DAYS = ["0", "7", "14", "30", "60", "90"]
DEFAULT_UPKEEP_DAYS = "30"
SUBENTRY_MEAL = "meal"
