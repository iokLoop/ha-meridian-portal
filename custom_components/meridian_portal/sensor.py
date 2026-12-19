"""Sensors for the latest day of portal data and the latest bill."""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MeridianCoordinator, MeridianData


@dataclass(frozen=True, kw_only=True)
class MeridianSensorDescription(SensorEntityDescription):
    value: Callable[[MeridianData], Any]
    attributes: Callable[[MeridianData], dict[str, Any]]


def _day(data: MeridianData) -> dict[str, Any]:
    return {"date": data.latest.day.isoformat()} if data.latest else {}


def _bill(data: MeridianData) -> dict[str, Any]:
    b = data.bill
    if b is None:
        return {}
    return {
        "period_start": b.period_start.isoformat() if b.period_start else None,
        "period_end": b.period_end.isoformat(),
        "due": b.due.isoformat() if b.due else None,
    }


def _cycle(data: MeridianData) -> dict[str, Any]:
    c = data.cycle
    if c is None:
        return {}
    return {"cycle_start": c.start.isoformat(), "through": c.through.isoformat(), "cycle_length": c.length}


def _cycle_value(field: str) -> Callable[[MeridianData], Any]:
    return lambda data: getattr(data.cycle, field) if data.cycle else None


CENT = Decimal("0.01")


def _money(fn: Callable[[MeridianData], Any]) -> Callable[[MeridianData], Any]:
    """Money in whole cents: never "0E-28" or 28 decimals."""
    def value(data: MeridianData) -> Any:
        amount = fn(data)
        return None if amount is None else Decimal(amount).quantize(CENT, rounding=ROUND_HALF_UP)
    return value


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _status(data: MeridianData) -> dict[str, Any]:
    return {"pending_day": _iso(data.pending_day), "last_loaded_day": _iso(data.latest.day if data.latest else None),
            "last_success": _iso(data.last_success), "next_update": _iso(data.next_update),
            "last_error": data.last_error}


def _latest(field: str) -> Callable[[MeridianData], Any]:
    return lambda data: getattr(data.latest, field) if data.latest else None


TEMPERATURE = {"device_class": SensorDeviceClass.TEMPERATURE, "state_class": SensorStateClass.MEASUREMENT,
               "native_unit_of_measurement": UnitOfTemperature.FAHRENHEIT}

SENSORS = (
    MeridianSensorDescription(key="last_day_energy", translation_key="last_day_energy",
                              device_class=SensorDeviceClass.ENERGY,
                              native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                              value=_latest("kwh"), attributes=_day),
    MeridianSensorDescription(key="meter_reading", translation_key="meter_reading",
                              device_class=SensorDeviceClass.ENERGY,
                              state_class=SensorStateClass.TOTAL_INCREASING,
                              native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                              value=_latest("meter_reading"), attributes=_day),
    MeridianSensorDescription(key="average_temperature", translation_key="average_temperature",
                              value=_latest("avg_temp"), attributes=_day, **TEMPERATURE),
    MeridianSensorDescription(key="high_temperature", translation_key="high_temperature",
                              value=_latest("max_temp"), attributes=_day, **TEMPERATURE),
    MeridianSensorDescription(key="low_temperature", translation_key="low_temperature",
                              value=_latest("min_temp"), attributes=_day, **TEMPERATURE),
    MeridianSensorDescription(key="heating_degree_days", translation_key="heating_degree_days",
                              state_class=SensorStateClass.MEASUREMENT,
                              value=_latest("heating_degree_days"), attributes=_day),
    MeridianSensorDescription(key="cooling_degree_days", translation_key="cooling_degree_days",
                              state_class=SensorStateClass.MEASUREMENT,
                              value=_latest("cooling_degree_days"), attributes=_day),
    MeridianSensorDescription(key="average_usage", translation_key="average_usage",
                              device_class=SensorDeviceClass.ENERGY,
                              native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                              value=_latest("average_usage"), attributes=_day),
    MeridianSensorDescription(key="last_day_cost", translation_key="last_day_cost",
                              device_class=SensorDeviceClass.MONETARY, native_unit_of_measurement="USD",
                              suggested_display_precision=2,
                              value=_money(lambda d: d.latest.kwh * d.rate if d.latest and d.rate else None),
                              attributes=lambda d: {**_day(d), "rate": round(float(d.rate), 4)} if d.rate else _day(d)),
    MeridianSensorDescription(key="cycle_days", translation_key="cycle_days",
                              native_unit_of_measurement=UnitOfTime.DAYS,
                              value=_cycle_value("days"), attributes=_cycle),
    MeridianSensorDescription(key="cycle_energy", translation_key="cycle_energy",
                              device_class=SensorDeviceClass.ENERGY,
                              native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                              value=_cycle_value("kwh"), attributes=_cycle),
    MeridianSensorDescription(key="cycle_cost", translation_key="cycle_cost",
                              device_class=SensorDeviceClass.MONETARY, native_unit_of_measurement="USD",
                              suggested_display_precision=2,
                              value=_money(_cycle_value("cost")), attributes=_cycle),
    MeridianSensorDescription(key="projected_bill", translation_key="projected_bill",
                              device_class=SensorDeviceClass.MONETARY, native_unit_of_measurement="USD",
                              suggested_display_precision=2,
                              value=_money(_cycle_value("projected")), attributes=_cycle),
    MeridianSensorDescription(key="last_bill_amount", translation_key="last_bill_amount",
                              device_class=SensorDeviceClass.MONETARY, native_unit_of_measurement="USD",
                              value=lambda d: d.bill.amount if d.bill else None, attributes=_bill),
    MeridianSensorDescription(key="last_bill_energy", translation_key="last_bill_energy",
                              device_class=SensorDeviceClass.ENERGY,
                              native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                              value=lambda d: d.bill.kwh if d.bill else None, attributes=_bill),
    MeridianSensorDescription(key="data_status", translation_key="data_status",
                              device_class=SensorDeviceClass.ENUM, options=["ok", "incomplete", "portal_error"],
                              value=lambda d: d.status, attributes=_status),
    MeridianSensorDescription(key="next_update", translation_key="next_update",
                              device_class=SensorDeviceClass.TIMESTAMP,
                              value=lambda d: d.next_update, attributes=lambda d: {}),
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator: MeridianCoordinator = entry.runtime_data
    async_add_entities(MeridianSensor(coordinator, description) for description in SENSORS)


class MeridianSensor(CoordinatorEntity[MeridianCoordinator], SensorEntity):
    _attr_has_entity_name = True
    entity_description: MeridianSensorDescription

    def __init__(self, coordinator: MeridianCoordinator, description: MeridianSensorDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.stat_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.stat_id)},
            name=coordinator.config_entry.title,
            manufacturer="Meridian Cooperative portal",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.entity_description.attributes(self.coordinator.data)
