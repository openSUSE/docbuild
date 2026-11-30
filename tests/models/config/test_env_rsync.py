"""Environment configuration for rsync options and exclusions."""

import tomllib

from pydantic import ValidationError
import pytest

from docbuild.constants import DEFAULT_RSYNC_EXCLUDES
from docbuild.models.config.env import EnvConfig, EnvRsync
from docbuild.utils.sync import RsyncOptions, rsync

FLAGS = [
    name
    for name, field_info in EnvRsync.model_fields.items()
    if field_info.annotation is bool and hasattr(RsyncOptions, name)
]


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ("", list(DEFAULT_RSYNC_EXCLUDES)),
        (
            '[rsync]\nexclude_extra = ["*.tmp", "drafts/"]',
            [*DEFAULT_RSYNC_EXCLUDES, "*.tmp", "drafts/"],
        ),
        ('[rsync]\nexclude = [".git/"]', [".git/"]),
        ("[rsync]\nexclude = []", []),
        ('[rsync]\nexclude = []\nexclude_extra = ["*.tmp"]', ["*.tmp"]),
    ],
)
def test_env_rsync_exclusions(settings, expected):
    """TOML may retain, extend, replace, or disable the base exclusions."""
    config = EnvConfig.from_dict(tomllib.loads(settings))
    assert config.rsync.to_options().exclude == expected


@pytest.mark.parametrize(
    "settings",
    [
        {"exclude": "*.tmp"},
        {"exclude": [42]},
        {"exclude_extra": "*.tmp"},
        {"exclude_extra": [False]},
        {"exclude": None},
        {"unknown": []},
        {"archive": "not-a-boolean"},
        {"compress": [123]},
    ],
)
def test_env_rsync_rejects_invalid_settings(settings):
    """Reject invalid types and misspelled options instead of changing policy."""
    with pytest.raises(ValidationError):
        EnvRsync.model_validate(settings)


def test_env_rsync_defaults_are_independent():
    """Changing one environment must not change another environment's policy."""
    first = EnvRsync()
    first.exclude.clear()
    first.exclude_extra.append("*.tmp")
    second = EnvRsync()
    assert second.exclude == list(DEFAULT_RSYNC_EXCLUDES)
    assert second.exclude_extra == []


def test_env_rsync_roundtrip():
    """Serialized settings preserve replacement and extension behavior."""
    config = EnvRsync(
        exclude=[],
        exclude_extra=["*.tmp"],
        archive=False,
        compress=True,
        verbose=True,
        partial=True,
    )
    restored = EnvRsync.model_validate(config.model_dump())
    assert restored.archive is False
    assert restored.compress is True
    assert restored.verbose is True
    assert restored.partial is True
    assert restored.to_options().exclude == ["*.tmp"]
    assert restored.to_options().recursive is True


@pytest.mark.parametrize("field", ["exclude", "exclude_extra"])
@pytest.mark.parametrize("patterns", [[""], [" \t"], ["*.tmp", "*.tmp"]])
def test_env_rsync_rejects_blank_and_duplicate_patterns(field, patterns):
    """Reject malformed policies rather than silently passing them to rsync."""
    with pytest.raises(ValidationError, match=r"empty|whitespace|duplicates"):
        EnvRsync.model_validate({field: patterns})


@pytest.mark.parametrize(
    "settings",
    [
        {"exclude": ["*.tmp"], "exclude_extra": ["*.tmp"]},
        {"exclude_extra": [DEFAULT_RSYNC_EXCLUDES[0]]},
    ],
)
def test_env_rsync_rejects_duplicate_combined_patterns(settings):
    """Extensions may not repeat an explicit or default base pattern."""
    with pytest.raises(ValidationError, match="must not duplicate"):
        EnvRsync.model_validate(settings)


def test_env_rsync_preserves_significant_pattern_text():
    """Spaces, case, and filter syntax must reach rsync unchanged."""
    patterns = ["draft files/", " *.bak", "*.BAK ", "/drafts/**", "?.[ab]"]
    config = EnvRsync(exclude=patterns, exclude_extra=["*.bak"])
    assert config.to_options().exclude == [*patterns, "*.bak"]


@pytest.mark.parametrize("flag", FLAGS)
@pytest.mark.parametrize("value", [True, False])
def test_env_rsync_flags(flag, value):
    """Each flag set in TOML must reach the rsync options."""
    toml = f"[rsync]\n{flag} = {str(value).lower()}"
    config = EnvConfig.from_dict(tomllib.loads(toml))
    assert getattr(config.rsync.to_options(), flag) is value


@pytest.mark.parametrize("flag", FLAGS)
def test_env_rsync_flag_defaults(flag):
    """Omitted flags keep the defaults of the rsync utility."""
    config = EnvRsync()
    assert getattr(config, flag) is getattr(RsyncOptions(), flag)


def test_env_rsync_default_arguments():
    """A default config must not change the rsync arguments."""
    assert EnvRsync().to_options().to_args() == RsyncOptions().to_args()


@pytest.mark.parametrize("archive", [True, False])
async def test_env_rsync_copies_nested_files(tmp_path, archive):
    """Disabling archive mode must not silently skip the files to transfer."""
    source = tmp_path / "source"
    (source / "sub").mkdir(parents=True)
    (source / "sub" / "page.html").write_text("page", encoding="utf-8")
    target = tmp_path / "target"

    options = EnvRsync(archive=archive).to_options()
    await rsync(source, target, content_only=True, options=options)

    assert (target / "sub" / "page.html").read_text(encoding="utf-8") == "page"
