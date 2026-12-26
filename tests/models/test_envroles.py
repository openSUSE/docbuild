from pydantic import TypeAdapter, ValidationError
import pytest

from docbuild.constants import ENV_ROLES, ENV_ROLES_NAMES_AND_ALIASES
from docbuild.models.envroles import EnvRole


@pytest.mark.parametrize("role", ENV_ROLES)
def test_envrole_with_call(role):
    assert EnvRole(role)


@pytest.mark.parametrize("role", ENV_ROLES_NAMES_AND_ALIASES)
def test_envrole_with_predicate(role):
    assert EnvRole(role)


@pytest.mark.parametrize("role", ENV_ROLES)
def test_envrole_with_uppercase(role):
    assert EnvRole(role) == EnvRole[role.upper()]


def test_envrole_pydantic_validation() -> None:
    """Pydantic reports aliases even outside environment configuration."""
    adapter = TypeAdapter(EnvRole)
    with pytest.raises(ValidationError) as excinfo:
        adapter.validate_python("xdev")
    error = excinfo.value.errors()[0]
    assert error["type"] == "enum"
    for role in (*ENV_ROLES, *ENV_ROLES_NAMES_AND_ALIASES):
        assert repr(role) in error["msg"]
    assert adapter.validate_python("devel") is EnvRole.TESTING
    assert adapter.dump_json(EnvRole.TESTING) == b'"testing"'


def test_envrole_pydantic_strict_validation() -> None:
    """Pydantic's strict mode retains its original instance requirement."""
    adapter = TypeAdapter(EnvRole)
    with pytest.raises(ValidationError) as excinfo:
        adapter.validate_python("dev", strict=True)
    assert excinfo.value.errors()[0]["type"] == "is_instance_of"
    assert adapter.validate_python(EnvRole.TESTING, strict=True) is EnvRole.TESTING
