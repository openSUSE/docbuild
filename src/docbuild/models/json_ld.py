"""Pydantic model for validating JSON-LD metadata embedded in HTML.

By default, validation accepts partial metadata. Set ``strict=True`` to
require ``inLanguage``, ``dateModified``, and at least one of ``name`` or
``headline``, while rejecting unknown properties. ``description`` is optional:

.. code-block:: pycon

    >>> from docbuild.models.json_ld import JsonLD
    >>> partial = JsonLD.validate_metadata({"name": "Article"})
    >>> partial.name
    'Article'
    >>> complete = JsonLD.validate_metadata(
    ...     {
    ...         "name": "Article",
    ...         "headline": "Article headline",
    ...         "description": "Article summary",
    ...         "inLanguage": "en",
    ...         "dateModified": "2026-12-10",
    ...     },
    ...     strict=True,
    ... )
    >>> complete.date_modified
    '2026-12-10'

Fields using ``HttpUrl`` accept the ``http`` and ``https`` schemes;
``@context`` uses a separate type. Validation does not access the referenced
resources.

.. code-block:: jsonc

   {
    "@context": "https://schema.org",
    "@type": [
        "TechArticle"
    ],
    "image": "https://www.suse.com/assets/img/suse-white-logo-green.svg",
    "name": "Introduction to SUSE AI Factory | SUSE AI Factory",
    "isPartOf": {
        "@type": "CreativeWorkSeries",
        "name": "Products &amp; Solutions"
    },
    "inLanguage": "en",
    "headline": "Introduction to SUSE AI Factory",
    "description": "Learn how SUSE AI Factory replaces manual deployments with a standardized pipeline for discovering, composing, and managing AI stacks on Kubernetes clusters.",
    "author": [
        {
        "@type": "Corporation",
        "name": "SUSE Product &amp; Solution Documentation Team",
        "url": "https://documentation.suse.com"
        }
    ],
    "dateCreated": "2026-06-01T00:00+02:00",
    "dateModified": "2026-06-01T00:00+02:00",
    "datePublished": "2026-12-10T07:44+02:00",
    "articleSection": [
        "Systems Management"
    ],
    "about": [
        {
        "@type": "Thing",
        "name": "Artificial Intelligence"
        }
    ],
    "mentions": [
        {
        "@type": "SoftwareApplication",
        "name": "SUSE AI Factory",
        "applicationCategory": "Operating System",
        "operatingSystem": "Linux",
        "processorRequirements": "AMD64/Intel\u00a064, POWER"
        }
    ],
    "sameAs": [
        "https://www.facebook.com/SUSEWorldwide/about",
        "https://www.youtube.com/channel/UCHTfqIzPKz4f_dri36lAQGA",
        "https://twitter.com/SUSE",
        "https://www.linkedin.com/company/suse"
    ],
    "publisher": {
        "@type": "Corporation",
        "name": "SUSE",
        "url": "https://documentation.suse.com",
        "logo": {
        "@type": "ImageObject",
        "url": "https://www.suse.com/assets/img/suse-white-logo-green.svg"
        }
    }
   }
"""

from datetime import datetime
from difflib import get_close_matches
from itertools import pairwise
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    ValidationInfo,
    model_validator,
)


# -- Validation functions
def validate_calendar_date(value: str) -> str:
    """Validate that the given string is a valid ISO 8601 calendar date."""
    datetime.fromisoformat(value)
    return value


NonEmptyString = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, min_length=1),
]
JsonLDType = NonEmptyString | list[NonEmptyString]
JsonLDDate = Annotated[
    NonEmptyString,
    StringConstraints(
        pattern=(
            r"^[0-9]{4}-[0-9]{2}-[0-9]{2}"
            r"(?:T(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?"
            r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?)?$"
        )
    ),
    AfterValidator(validate_calendar_date),
]


class JsonLDImage(BaseModel):
    """Image referenced by JSON-LD metadata."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    type: NonEmptyString | list[NonEmptyString] | None = Field(
        default=None,
        alias="@type",
        description="Schema.org image type"
    )
    url: HttpUrl | None = Field(default=None, description="Image URL")


class JsonLDNamedNode(BaseModel):
    """Named JSON-LD node with a type, name, and optional URL."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    type: NonEmptyString | list[NonEmptyString] | None = Field(
        default=None,
        alias="@type",
        description="Schema.org entity type"
    )
    name: NonEmptyString | None = Field(
        default=None,
        description="Entity name; a human-readable title"
    )
    url: HttpUrl | None = Field(default=None, description="Entity URL")


class JsonLDWork(JsonLDNamedNode):
    """Creative work or series related to the article."""


class JsonLDAgent(JsonLDNamedNode):
    """Person or organization responsible for an article."""

    logo: JsonLDImage | None = Field(default=None, description="Organization logo")


class JsonLDThing(JsonLDNamedNode):
    """Thing that an article is about or mentions."""


class JsonLDSoftwareApplication(JsonLDThing):
    """Software application described or mentioned in JSON-LD."""

    software_version: NonEmptyString | None = Field(
        default=None,
        alias="softwareVersion",
        description="Software version"
    )
    application_category: NonEmptyString | None = Field(
        default=None,
        alias="applicationCategory",
        description="Application category"
    )
    operating_system: NonEmptyString | None = Field(
        default=None,
        alias="operatingSystem",
        description="Supported operating system"
    )
    processor_requirements: NonEmptyString | None = Field(
        default=None,
        alias="processorRequirements",
        description="Supported processors"
    )


class JsonLD(BaseModel):
    """JSON-LD metadata used for an article."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    context: Literal["https://schema.org"] = Field(
        default = "https://schema.org",
        alias="@context",
        title="Context",
        description="Constant value defining the metadata vocabulary.",
    )
    type: JsonLDType | None = Field(
        default=None,
        alias="@type",
        title="Type",
        description="Schema.org type or types of the article.",
    )
    image: HttpUrl | JsonLDImage | list[HttpUrl | JsonLDImage] | None = Field(
        default=None,
        title="Image",
        description="Image or images representing the article."
    )
    name: NonEmptyString | None = Field(
        default=None,
        title="Name",
        description="Full name of the article."
    )
    is_part_of: JsonLDWork | None = Field(
        default=None,
        alias="isPartOf",
        title="Part Of",
        description="Publication or series containing the article.",
    )
    in_language: NonEmptyString | None = Field(
        default=None,
        alias="inLanguage",
        title="Language",
        description="Language of the article.",
    )
    headline: NonEmptyString | None = Field(
        default=None,
        title="Headline",
        description="Headline of the article."
    )
    description: NonEmptyString | None = Field(
        default=None,
        title="Description",
        description="Brief summary of the article."
    )
    author: JsonLDAgent | list[JsonLDAgent] | None = Field(
        default=None,
        title="Authors",
        description="People or organizations who authored the article."
    )
    date_created: JsonLDDate | None = Field(
        default=None,
        alias="dateCreated",
        title="Creation Date",
        description="ISO 8601 date or datetime when the article was created.",
    )
    date_modified: JsonLDDate | None = Field(
        default=None,
        alias="dateModified",
        title="Modification Date",
        description="ISO 8601 date or datetime when the article was modified.",
    )
    date_published: JsonLDDate | None = Field(
        default=None,
        alias="datePublished",
        title="Publication Date",
        description="ISO 8601 date or datetime when the article was published.",
    )
    article_section: NonEmptyString | list[NonEmptyString] | None = Field(
        default=None,
        alias="articleSection",
        title="Article Sections",
        description="Sections to which the article belongs.",
    )
    about: (
        JsonLDSoftwareApplication
        | JsonLDThing
        | list[JsonLDSoftwareApplication | JsonLDThing]
        | None
    ) = Field(
        default=None,
        title="Topics",
        description="Topics the article is about."
    )
    mentions: (
        JsonLDSoftwareApplication
        | JsonLDThing
        | list[JsonLDSoftwareApplication | JsonLDThing]
        | None
    ) = Field(
        default=None,
        title="Mentions",
        description="Entities mentioned in the article."
    )
    same_as: HttpUrl | list[HttpUrl] | None = Field(
        default=None,
        alias="sameAs",
        title="Same As",
        description="URLs identifying the same article or entity.",
    )
    publisher: JsonLDAgent | None = Field(
        default=None,
        title="Publisher",
        description="Person or organization publishing the article.",
    )

    @classmethod
    def validate_metadata(cls, data: object, *, strict: bool = False) -> Self:
        """Validate metadata with optional required-field and extension checks.

        :param data: JSON-LD metadata to validate.
        :param strict: Require core fields and reject unknown properties.
        :returns: The validated JSON-LD model.
        :raises pydantic.ValidationError: If the metadata is invalid.
        """
        if isinstance(data, cls):
            data = data.model_dump(by_alias=True, exclude_unset=True)
        return cls.model_validate(
            data,
            context={"strict": strict},
            extra="forbid" if strict else None,
        )

    @model_validator(mode="after")
    def validate_required_fields(self, info: ValidationInfo) -> Self:
        """Require the core metadata fields in strict mode."""
        if isinstance(info.context, dict) and info.context.get("strict"):
            missing = [
                name
                for name, value in (
                    ("inLanguage", self.in_language),
                    ("dateModified", self.date_modified),
                )
                if value is None
            ]
            if self.name is None and self.headline is None:
                missing.append("name or headline")
            if missing:
                raise ValueError(
                    f"Missing required JSON-LD fields: {', '.join(missing)}"
                )
        return self

    @model_validator(mode="after")
    def validate_date_order(self) -> Self:
        """Check the calendar dates of the supplied metadata in order."""
        dates = [
            (name, datetime.fromisoformat(value).date())
            for name, value in (
                ("dateCreated", self.date_created),
                ("dateModified", self.date_modified),
                ("datePublished", self.date_published),
            )
            if value is not None
        ]
        for (earlier_name, earlier_date), (later_name, later_date) in pairwise(dates):
            if earlier_date > later_date:
                raise ValueError(f"{earlier_name} must be on or before {later_name}")
        return self


def likely_misspelled_json_ld_fields(
    data: dict[str, Any], model_type: type[BaseModel] = JsonLD, prefix: str = ""
) -> list[tuple[str, str]]:
    """Return paths and likely names for misspelled fields."""
    fields = {
        name: (field_name, field)
        for field_name, field in model_type.model_fields.items()
        for name in {field_name, field.alias or field_name}
    }
    nested_fields = {
        JsonLD: {
            "image": JsonLDImage,
            "is_part_of": JsonLDWork,
            "author": JsonLDAgent,
            "about": JsonLDSoftwareApplication,
            "mentions": JsonLDSoftwareApplication,
            "publisher": JsonLDAgent,
        },
        JsonLDAgent: {"logo": JsonLDImage},
    }
    typos = []
    for key, value in data.items():
        path = f"{prefix}{key}"
        if key not in fields:
            matches = get_close_matches(key, fields, n=1, cutoff=0.8)
            if matches:
                typos.append((path, matches[0]))
            continue
        field_name, _ = fields[key]
        nested_type = nested_fields.get(model_type, {}).get(field_name)
        if nested_type and isinstance(value, dict):
            typos.extend(
                likely_misspelled_json_ld_fields(value, nested_type, f"{path}.")
            )
        elif nested_type and isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, dict):
                    typos.extend(
                        likely_misspelled_json_ld_fields(
                            item, nested_type, f"{path}[{index}]."
                        )
                    )
    return typos
