from enum import Enum

from pydantic import BaseModel, Field, field_validator


def normalize_label(value: str) -> str:
    return " ".join(value.strip().split())


def normalize_model(value: str | None) -> str | None:
    if not value:
        return None
    return "".join(character for character in normalize_label(value).casefold() if character.isalnum()) or None


class ApplianceType(str, Enum):
    DISHWASHER = "dishwasher"
    WASHER_DRYER = "washer_dryer"
    WASHING_MACHINE = "washing_machine"
    TUMBLE_DRYER = "tumble_dryer"
    FRIDGE_FREEZER = "fridge_freezer"
    OVEN = "oven"
    HOB = "hob"
    MICROWAVE = "microwave"
    COFFEE_MACHINE = "coffee_machine"
    OTHER = "other"


class IngestRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    appliance_type: ApplianceType
    manufacturer: str = Field(min_length=1, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    title: str | None = Field(default=None, max_length=250)

    @field_validator("manufacturer", mode="before")
    @classmethod
    def normalize_manufacturer(cls, value: object) -> object:
        return normalize_label(value) if isinstance(value, str) else value

    @field_validator("model", "title", mode="before")
    @classmethod
    def normalize_optional_label(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return normalize_label(value) or None

    @field_validator("model")
    @classmethod
    def canonical_model(cls, value: str | None) -> str | None:
        return normalize_model(value)


class DocumentUpdate(IngestRequest):
    pass


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    source_url: str | None = Field(default=None, max_length=2048)
