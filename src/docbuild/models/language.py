"""Language model for representing language codes."""

from functools import cached_property, total_ordering
from typing import Any, ClassVar

from pydantic import BaseModel, Field, computed_field, field_validator, model_validator
from pydantic.config import ConfigDict

from ..constants import ALLOWED_LANGUAGES


@total_ordering
class LanguageCode(BaseModel):
    """The language in the format language-country (all lowercase).

    It accepts also an underscore as a separator instead of a dash.
    Use "*" to denote "ALL" languages
    """

    language: str = Field(
        title="The natural language",
        description=(
            "A natural language in the format ll-cc, "
            "whereas 'll' is the language (ISO 639-1) and 'cc' the country (ISO 3166-1). "
            "The model accepts different spellings, but normalizes it to lowercase. "
            "The special syntax '*' denotes every language."
        ),
        examples=["en-us", "de-de", "zh-CN"],
        frozen=True,
    )
    """The natural language in the format ``ll-cc``, where ``ll`` is the
    language and ``cc`` the country."""

    model_config = ConfigDict(frozen=True)
    """Configuration for the model, should be a dictionary
    conforming to Pydantic's :class:`~pydantic.config.ConfigDict`."""

    ALLOWED_LANGS: ClassVar[frozenset[str]] = frozenset(
        {"*"} | ALLOWED_LANGUAGES,
    )
    """Class variable containing all allowed languages."""

    @model_validator(mode="before")
    @classmethod
    def _convert_str_to_dict(cls, data: str | dict[str, Any]) -> dict[str, Any]:
        """Allow initializing LanguageCode from a plain string.

        :param data: A language code string, or the input data as a dict.
        :return: The input data as a dict with a ``language`` key.

        >>> LanguageCode.model_validate("en_US")
        LanguageCode(language='en-us')
        """
        if isinstance(data, str):
            return {"language": data}
        return data

    def __str__(self) -> str:
        """Implement ``str(self)``."""
        return f"{self.language}"

    def __repr__(self) -> str:
        """Implement ``repr(self)``."""
        return f"{self.__class__.__name__}(language={str(self)!r})"

    def __eq__(self, other: "object|str|LanguageCode") -> bool:
        """Implement ``self == other``.

        The comparison does NOT break the principle of equality:

        * Reflexive: a == b
        * Symmetric: a == b <=> b == a
        * Transitive: if a == b and b == c, then a == c

        If you need to check for wildcard logic, use
        :meth:`~docbuild.models.language.LanguageCode.matches()` instead.

        :param other: A :class:`LanguageCode` or a language code string.
        :return: ``True`` if both have the same language code.
            ``NotImplemented`` if ``other`` has another type.

        >>> LanguageCode(language="en-us") == "en-us"
        True
        >>> LanguageCode(language="*") == "en-us"
        False
        """
        if isinstance(other, LanguageCode):
            return self.language == other.language
        elif isinstance(other, str):
            return self.language == other
        return NotImplemented

    def __lt__(self, other: "object|str|LanguageCode") -> bool:
        """Implement ``self < other``.

        Special properties:

        * "*" is always the "smallest" language
        * If self contains "*" and the other not, return True
        * If self and the other contains "*", return False

        :param other: A :class:`LanguageCode` or a language code string.
        :return: ``True`` if ``self`` sorts before ``other``.
            ``NotImplemented`` if ``other`` has another type.

        >>> LanguageCode(language="*") < LanguageCode(language="en-us")
        True
        >>> LanguageCode(language="en-us") < "fr-fr"
        True
        """
        if isinstance(other, LanguageCode):
            other_value = other.language
        elif isinstance(other, str):
            other_value = other
        else:
            return NotImplemented

        # "*" is always smallest
        if self.language == "*":
            return other_value != "*"
        if other_value == "*":
            return False

        # Perform string comparison after handling the wildcard case
        return self.language < other_value

    def __hash__(self) -> int:
        """Implement ``hash(self)``.

        For using 'in sets' or as dict keys
        """
        return hash(self.language)

    def matches(self, other: "LanguageCode | str") -> bool:
        """Return True if this LanguageCode matches the other, considering wildcards.

        The string '*' matches any language:

        >>> LanguageCode(language="*").matches("de-de")
        True
        >>> LanguageCode(language="de-de").matches("*")
        True

        :param other: A :class:`LanguageCode` or a language code string.
        :return: ``True`` if both are the same language, or one of them
            is ``*``.
        """
        # Also defensively strip spaces when performing wildcard matches against strings
        other_value = str(other).strip() if isinstance(other, str) else str(other)
        return (
            self.language == "*" or other_value == "*" or self.language == other_value
        )

    @field_validator("language", mode="before")
    @classmethod
    def _normalize_language_separator(cls, value: str) -> str:
        """Strip whitespaces, normalize separator, and auto-complete partial languages.

        :param value: The language code as given.
        :return: The normalized language code. Values that are not strings
            are returned unchanged.

        >>> LanguageCode(language=" EN_us ")
        LanguageCode(language='en-us')
        >>> LanguageCode(language="en")
        LanguageCode(language='en-us')
        """
        if isinstance(value, str):
            val = value.strip().lower().replace("_", "-")

            # Auto-complete partial languages (e.g. "en" -> "en-us")
            if val != "*" and "-" not in val:
                for allowed_lang in cls.ALLOWED_LANGS:
                    if allowed_lang != "*" and allowed_lang.startswith(f"{val}-"):
                        return allowed_lang

            return val
        return value

    @field_validator("language")
    @classmethod
    def validate_language(cls, value: str) -> str:
        """Check if the passed language adheres to the allowed language.

        :param value: The normalized language code.
        :return: The language code, unchanged.
        :raises ValueError: If the language code is not in
            :attr:`ALLOWED_LANGS`.
        """
        if value not in cls.ALLOWED_LANGS:
            raise ValueError(
                (
                    f"Invalid language code '{value}'. "
                    f"Expected one of {', '.join(sorted(cls.ALLOWED_LANGS))}"
                ),
            )
        return value

    @cached_property
    def _parts(self) -> tuple[str, str] | tuple[str]:
        """Split the `language` code into language and country.

        This method parses the :attr:`language` string into its parts
        and caches the result per instance to avoid redundant parsing operations.

        :returns: A tuple containing:
          - ``(language, country)`` if both parts are present.
          - ``('*',)`` if the language code is ``"*"``
        """
        if self.language == "*":
            return ("*",)

        # Use split('-') as the separator is already normalized
        parts = self.language.split("-")
        return (parts[0], parts[1]) if len(parts) > 1 else (parts[0],)

    _COUNTRY_SIGNIFICANT: ClassVar[frozenset[str]] = frozenset({"pt", "zh"})

    @computed_field(
        repr=False,
        title="The language part of the language code",
        examples=["en", "de", "ja"],
    )
    @property
    def lang(self) -> str:
        """Extract the language part of the language code (property)."""
        return self._parts[0]

    @computed_field(
        repr=False,
        title="The country part of the language code",
        examples=["us", "de", "jp"],
    )
    @property
    def country(self) -> str:
        """Extract the country part of the language code (property)."""
        return self._parts[1] if len(self._parts) > 1 else "*"

    @computed_field(
        repr=False,
        title="The language tag for PDF filenames",
        examples=["en", "de", "pt_br"],
    )
    @property
    def pdf_tag(self) -> str:
        """Return the language tag used in PDF filenames.

        For most languages, this is just the language code (e.g., ``en``).
        For some languages where the country is significant (e.g., ``pt-br``),
        it returns a ``language_country`` tag (e.g., ``pt_br``).
        """
        if self.lang in self._COUNTRY_SIGNIFICANT:
            return f"{self.lang}_{self.country}"
        return self.lang
