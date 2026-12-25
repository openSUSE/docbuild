"""Environment roles for the docbuild application."""

from enum import StrEnum
from typing import Self

from pydantic import GetCoreSchemaHandler, ValidationError
from pydantic_core import PydanticCustomError, core_schema


class EnvRole(StrEnum):
    """The environment role.

    This Enum supports various aliases and case variations for each role.
    """

    # Primary Members
    PRODUCTION = "production"
    """The role for production environments.
    Aliases include 'prod', 'p', and any case variations."""

    STAGING = "staging"
    """The role for staging environments.
    Aliases include 'stage', 's', and any case variations."""

    TESTING = "testing"
    """The role for testing and developing.
    Aliases include 'test', 't', 'devel', 'dev', and any case variations."""

    #: Aliases for PRODUCTION
    PROD = "production"
    P = "production"
    prod = "production"
    p = "production"

    # Aliases for STAGING
    STAGE = "staging"
    S = "staging"
    stage = "staging"
    s = "staging"

    # Aliases for TESTING
    TEST = "testing"
    T = "testing"
    test = "testing"
    t = "testing"
    DEVEL = "testing"
    devel = "testing"
    DEV = "testing"
    dev = "testing"

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: object, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        """Report accepted role names and aliases on Pydantic enum errors."""

        def validate(
            value: object, inner: core_schema.ValidatorFunctionWrapHandler
        ) -> EnvRole:
            try:
                return inner(value)
            except ValidationError as exc:
                if exc.errors()[0]["type"] != "enum":
                    raise
                names = dict.fromkeys(
                    [role.value for role in cls] + list(cls.__members__)
                )
                raise PydanticCustomError(
                    "enum",
                    "Input should be one of: {roles}",
                    {"roles": ", ".join(repr(name) for name in names)},
                ) from exc

        return core_schema.no_info_wrap_validator_function(
            validate, handler(source_type)
        )

    @classmethod
    def _missing_(cls: type[Self], value: object) -> "EnvRole | None":
        """Handle aliases and case-insensitive lookups using class members.

        If the value passed isn't a valid value (for example, 'production'),
        check if it matches one of the alias names (for example, 'p').
        """
        # Convert the input to a string to check against member keys
        name = str(value)
        member = cls.__members__.get(name)

        if member is not None:
            return member

        # If no match is found, raise ValueError with all valid names/aliases
        valid = ", ".join(cls.__members__.keys())
        raise ValueError(
            f"{name!r} is not a valid {cls.__name__}; valid names/aliases: {valid}"
        )
