"""Setup: by QR code, or by hand."""

from __future__ import annotations

import logging
from typing import Any

import tinytuya
import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_DEVICE_ID, CONF_HOST, CONF_MODEL
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    ObjectSelector,
    ObjectSelectorConfig,
    QrCodeSelector,
    QrCodeSelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .client import CannotConnect, InvalidKey, check
from .cloud import CloudError, CloudFeeder, CloudLogin
from .const import (
    BATTERY_LIMITS,
    CONF_BATTERY_LIMIT,
    CONF_LATE_MEALS,
    CONF_LOCAL_KEY,
    CONF_MEALS,
    CONF_MEALS_BY,
    CONF_USER_CODE,
    CONF_UUID,
    DEFAULT_BATTERY_LIMIT,
    DEFAULT_LATE_MEALS,
    DEFAULT_UPKEEP_DAYS,
    DOMAIN,
    LATE_MEALS,
    MEALS_BY_AUTO,
    MEALS_BY_FEEDER,
    MEALS_BY_HOME_ASSISTANT,
    SUBENTRY_MEAL,
    UPKEEP,
    UPKEEP_DAYS,
)
from .feeder import FeederConfigEntry
from .models import MODELS, find_model
from .nearby import async_find_uuid
from .plan import DAYS, Meal

_LOGGER = logging.getLogger(__name__)
PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

MODEL_FIELD = {
    vol.Required(CONF_MODEL, default=next(iter(MODELS))): SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(value=m.key, label=f"{m.manufacturer} {m.model}")
                for m in MODELS.values()
            ]
        )
    )
}


def find_address(device_id: str) -> str:
    """Listen for the feeder's own broadcasts. Blocks for up to 18 seconds."""
    try:
        return (tinytuya.find_device(dev_id=device_id) or {}).get("ip") or ""
    except OSError:
        return ""


class SmartPetFeederConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a feeder."""

    def __init__(self) -> None:
        self._login: CloudLogin | None = None
        self._qr = ""
        self._feeders: dict[str, CloudFeeder] = {}
        self._name = ""
        # Everything but the address, from the QR sign-in.
        self._data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: FeederConfigEntry) -> OptionsFlow:
        """Return the settings page."""
        return SmartPetFeederOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: FeederConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the button that opens the list of meals."""
        model = MODELS[config_entry.data[CONF_MODEL]]
        return {SUBENTRY_MEAL: MealSubentryFlow} if model.plan else {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose how to set up."""
        return self.async_show_menu(step_id="user", menu_options=["qr", "manual"])

    async def async_step_qr(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the user code of the app."""
        errors = {}
        if user_input is not None:
            self._login = CloudLogin(user_input[CONF_USER_CODE].strip())
            try:
                self._qr = await self.hass.async_add_executor_job(self._login.qr_code)
            except CloudError:
                errors["base"] = "user_code"
            except OSError:
                errors["base"] = "cloud"
            else:
                return await self.async_step_scan()
        return self.async_show_form(
            step_id="qr", data_schema=vol.Schema({vol.Required(CONF_USER_CODE): str}), errors=errors
        )

    async def async_step_scan(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the QR code, then read the feeders of the account."""
        errors = {}
        if user_input is not None:
            try:
                feeders = await self.hass.async_add_executor_job(self._login.feeders)
            except CloudError:
                errors["base"] = "not_scanned"
            except OSError:
                errors["base"] = "cloud"
            else:
                if not feeders:
                    return self.async_abort(reason="no_feeders")
                self._feeders = {feeder.device_id: feeder for feeder in feeders}
                return await self.async_step_pick()
        qr = QrCodeSelector(QrCodeSelectorConfig(data=self._qr, scale=5))
        return self.async_show_form(
            step_id="scan", data_schema=vol.Schema({vol.Optional("qr"): qr}), errors=errors
        )

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the feeder."""
        if user_input is not None:
            feeder = self._feeders[user_input[CONF_DEVICE_ID]]
            await self.async_set_unique_id(feeder.device_id)
            self._abort_if_unique_id_configured()
            if (model := find_model(feeder.product_id)) is None:
                return self.async_abort(
                    reason="unsupported",
                    description_placeholders={
                        "name": feeder.product_name,
                        "product_id": feeder.product_id,
                        "data_points": feeder.data_points or "-",
                    },
                )
            self._name = feeder.name
            self._data = {
                CONF_MODEL: model.key,
                CONF_DEVICE_ID: feeder.device_id,
                CONF_LOCAL_KEY: feeder.local_key,
                CONF_UUID: feeder.uuid,
            }
            self._data[CONF_HOST] = await self.hass.async_add_executor_job(
                find_address, feeder.device_id
            )
            return await self.async_step_address()
        options = [
            SelectOptionDict(value=f.device_id, label=f"{f.name} ({f.product_name})")
            for f in self._feeders.values()
        ]
        return self.async_show_form(
            step_id="pick",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE_ID, default=options[0]["value"]): SelectSelector(
                        SelectSelectorConfig(options=options)
                    )
                }
            ),
        )

    async def async_step_address(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the address and connect."""
        errors = {}
        if user_input is not None:
            self._data[CONF_HOST] = user_input[CONF_HOST].strip()
            if not (errors := await self._async_check(self._data)):
                return self.async_create_entry(title=self._name, data=self._data)
        return self.async_show_form(
            step_id="address",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST, default=self._data[CONF_HOST] or vol.UNDEFINED): str}
            ),
            errors=errors,
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Enter everything by hand."""
        errors = {}
        if user_input is not None:
            data = {key: value.strip() for key, value in user_input.items()}
            await self.async_set_unique_id(data[CONF_DEVICE_ID])
            self._abort_if_unique_id_configured()
            if not (errors := await self._async_check(data)):
                model = MODELS[data[CONF_MODEL]]
                return self.async_create_entry(
                    title=f"{model.manufacturer} {model.model}", data=data
                )
        schema = vol.Schema(
            {
                **MODEL_FIELD,
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_DEVICE_ID): str,
                vol.Required(CONF_LOCAL_KEY): PASSWORD,
            }
        )
        return self.async_show_form(
            step_id="manual",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address or the key, for example after pairing the feeder again."""
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            updates = {key: value.strip() for key, value in user_input.items() if value.strip()}
            data = {**entry.data, **updates}
            if not (errors := await self._async_check(data)):
                # The feeder reloads itself when its address or key changes.
                self.hass.config_entries.async_update_entry(entry, data=data)
                return self.async_abort(reason="reconfigure_successful")
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str,
                    vol.Optional(CONF_LOCAL_KEY): PASSWORD,
                }
            ),
            errors=errors,
        )

    async def _async_check(self, data: dict[str, Any]) -> dict[str, str]:
        """Connect once. Adds the Bluetooth identity when the feeder is in range."""
        try:
            await self.hass.async_add_executor_job(
                check,
                data[CONF_DEVICE_ID],
                data[CONF_HOST],
                data[CONF_LOCAL_KEY],
                MODELS[data[CONF_MODEL]].protocol,
            )
        except CannotConnect:
            return {"base": "cannot_connect"}
        except (InvalidKey, ValueError) as err:
            _LOGGER.debug("The feeder did not accept the key: %s", err)
            return {"base": "invalid_auth"}
        if not data.get(CONF_UUID) and (uuid := await async_find_uuid(self.hass, data[CONF_HOST])):
            data[CONF_UUID] = uuid
        return {}


class SmartPetFeederOptionsFlow(OptionsFlow):
    """The settings page of a feeder."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose who gives the meals, and what to be reminded of."""
        if user_input is not None:
            return self.async_create_entry(data={**self.config_entry.options, **user_input})
        model = MODELS[self.config_entry.data[CONF_MODEL]]
        fields: dict[Any, Any] = {}

        def add(
            key: str,
            options: list[str],
            default: str,
            texts: str | None = None,
            mode: SelectSelectorMode = SelectSelectorMode.DROPDOWN,
        ) -> None:
            config = SelectSelectorConfig(options=options, mode=mode, translation_key=texts or key)
            fields[vol.Required(key, default=default)] = SelectSelector(config)

        if model.plan:
            choices = [MEALS_BY_FEEDER, MEALS_BY_HOME_ASSISTANT]
            if model.battery:
                choices.insert(0, MEALS_BY_AUTO)
            add(CONF_MEALS_BY, choices, choices[0], mode=SelectSelectorMode.LIST)
            if model.battery:
                add(CONF_BATTERY_LIMIT, BATTERY_LIMITS, DEFAULT_BATTERY_LIMIT)
            add(CONF_LATE_MEALS, LATE_MEALS, DEFAULT_LATE_MEALS)
        for job in UPKEEP:
            add(f"{job}_days", UPKEEP_DAYS, DEFAULT_UPKEEP_DAYS, "upkeep_days")
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields), self.config_entry.options
            ),
        )


class MealList(ObjectSelector):
    """The list of meals. It is sorted by time, so there is nothing to drag."""

    def serialize(self) -> dict[str, Any]:
        """Hide the handles."""
        data = super().serialize()
        data["selector"]["object"]["reorder"] = False
        return data


class MealSubentryFlow(ConfigSubentryFlow):
    """The list of meals. It is kept in the options; no subentry is ever created."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Show the list, and save it as a whole."""
        entry = self._get_entry()
        model = MODELS[entry.data[CONF_MODEL]]
        # A row shows the chosen values as they are, so the values are words.
        texts = await async_get_translations(
            self.hass, self.hass.config.language, "selector", [DOMAIN]
        )
        prefix = f"component.{DOMAIN}.selector.meal_words.options"
        every_day, off, *names = (texts[f"{prefix}.{key}"] for key in ("every_day", "off", *DAYS))
        errors = {}
        if user_input is None:
            shown = [
                {
                    "time": meal["time"][:5],
                    "portions": meal["portions"],
                    "off": [] if meal["enabled"] else [off],
                    "days": [every_day]
                    if len(meal["days"]) == len(DAYS)
                    else [names[DAYS.index(day)] for day in meal["days"]],
                }
                for meal in entry.options.get(CONF_MEALS, [])
            ]
        else:
            shown = sorted(user_input[CONF_MEALS], key=lambda meal: meal["time"])
            times = [dt_util.parse_time(meal["time"]) for meal in shown]
            minutes = {(time.hour, time.minute) for time in times if time}
            if None in times:
                errors["base"] = "no_time"
            elif len(minutes) < len(times):
                errors["base"] = "same_time"
            elif not all(meal["days"] for meal in shown):
                errors["base"] = "no_days"
            elif any(every_day in meal["days"] and len(meal["days"]) > 1 for meal in shown):
                errors["base"] = "every_day"
            elif len(shown) > model.max_meals:
                errors["base"] = "too_many"
            else:
                meals = [
                    Meal.from_data(
                        {
                            "time": meal["time"],
                            "portions": meal["portions"],
                            "days": [
                                day
                                for day, name in zip(DAYS, names, strict=True)
                                if name in meal["days"] or every_day in meal["days"]
                            ],
                            "enabled": not meal.get("off"),
                        }
                    ).as_data()
                    for meal in shown
                ]
                self.hass.config_entries.async_update_entry(
                    entry, options={**entry.options, CONF_MEALS: meals}
                )
                return self.async_abort(reason="saved")
        time = TextSelectorConfig(type=TextSelectorType.TIME)
        portions = NumberSelectorConfig(min=1, max=model.max_portions, mode=NumberSelectorMode.BOX)
        paused = SelectSelectorConfig(options=[off], multiple=True, mode=SelectSelectorMode.LIST)
        days = SelectSelectorConfig(
            options=[every_day, *names], multiple=True, mode=SelectSelectorMode.LIST
        )
        meal_list = ObjectSelectorConfig(
            multiple=True,
            translation_key="meals",
            fields={
                "time": {
                    "selector": TextSelector(time),
                    "required": True,
                    "default": "08:00",
                },
                "portions": {
                    "selector": NumberSelector(portions),
                    "required": True,
                    "default": 1,
                },
                # Before the days: a phone cuts the end of a long row.
                "off": {"selector": SelectSelector(paused), "default": []},
                "days": {
                    "selector": SelectSelector(days),
                    "required": True,
                    "default": [every_day],
                },
            },
        )
        schema = vol.Schema({vol.Required(CONF_MEALS): MealList(meal_list)})
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, {CONF_MEALS: shown}),
            errors=errors,
            description_placeholders={"max_meals": str(model.max_meals)},
        )
