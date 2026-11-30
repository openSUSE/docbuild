"""Caching related classes.

The :class:`Cache` class stores the hashes of the source files of a
deliverable and the hash of the environment config.
The metadata step compares the cache of the last run with a new one.
If both are equal, it skips the DAPS call for that deliverable.
"""

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Self


@dataclasses.dataclass(frozen=True)
class Cache:
    """Represent an immutable cache of source files and environment config.

    Two caches are equal if their :attr:`combined_hash` values match.
    So a changed file or a changed environment config makes them different.
    The class is frozen, so a cache cannot be changed after it is created.

    >>> old = Cache(env_config_hash="abc", file_hashes={"a.xml": "1"})
    >>> new = Cache(env_config_hash="abc", file_hashes={"a.xml": "2"})
    >>> old == new
    False
    >>> old.diff(new)
    {'a.xml'}
    """

    env_config_hash: str
    """The hash of the environment config."""

    file_hashes: dict[str, str] = dataclasses.field(default_factory=dict)
    """Map of each relative file path to the hash of its content."""

    @classmethod
    def from_json(cls, path: Path) -> Self:
        """Load the cache from a JSON file. Returns an empty cache on failure.

        The file holds the keys ``env_config_hash`` and ``dependencies``.
        A missing key gets an empty value.

        :param path: The path of the JSON file.
        :return: The loaded cache. If the file does not exist, cannot be read
            or is not valid JSON, an empty cache.

        >>> Cache.from_json(Path("does-not-exist.json"))
        Cache(env_config_hash='', file_hashes={})
        """
        if not path.exists():
            return cls(env_config_hash="", file_hashes={})
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls(
                env_config_hash=data.get("env_config_hash", ""),
                file_hashes=data.get("dependencies", {})
            )
        except (json.JSONDecodeError, OSError):
            return cls(env_config_hash="", file_hashes={})

    def to_json(self, path: Path) -> None:
        """Save the cache to a JSON file.

        Missing parent directories are created.
        The file hashes are stored under the key ``dependencies``.

        :param path: The path of the JSON file.
        :raises OSError: If the directory or the file cannot be written.

        >>> import tempfile
        >>> cache = Cache(env_config_hash="abc", file_hashes={"a.xml": "1"})
        >>> with tempfile.TemporaryDirectory() as tmpdir:
        ...     path = Path(tmpdir) / "cache" / "DC-test.cache.json"
        ...     cache.to_json(path)
        ...     Cache.from_json(path) == cache
        True
        """
        data = {
            "env_config_hash": self.env_config_hash,
            "dependencies": self.file_hashes
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    @property
    def combined_hash(self) -> str:
        """A single hash representing the state of all files and the environment.

        It is the SHA-256 hash of the environment config hash and all file
        hashes. The file hashes are sorted by their path first, so the order
        in :attr:`file_hashes` does not matter.

        :return: The hash as a hexadecimal string.

        >>> a = Cache(env_config_hash="abc", file_hashes={"a.xml": "1", "b.xml": "2"})
        >>> b = Cache(env_config_hash="abc", file_hashes={"b.xml": "2", "a.xml": "1"})
        >>> a.combined_hash == b.combined_hash
        True
        >>> len(a.combined_hash)
        64
        """
        hasher = hashlib.sha256()
        hasher.update(self.env_config_hash.encode('utf-8'))

        # Sort items to guarantee consistent hashing regardless of dictionary order
        for _, file_hash in sorted(self.file_hashes.items()):
            hasher.update(file_hash.encode('utf-8'))

        return hasher.hexdigest()

    def __hash__(self) -> int:
        """Return hash of this cache based on combined_hash.

        :return: The hash of :attr:`combined_hash`.
        """
        return hash(self.combined_hash)

    def __eq__(self, other: object) -> bool:
        """Two caches are equal if their combined hashes match.

        :param other: The object to compare with.
        :return: ``True`` if the combined hashes match, ``False`` if not.
            :data:`NotImplemented` if ``other`` is not a :class:`Cache`.
        """
        if not isinstance(other, Cache):
            return NotImplemented
        return self.combined_hash == other.combined_hash

    def files(self) -> frozenset[str]:
        """Return a frozenset of all relative file paths in the cache.

        :return: The relative paths, which are the keys of :attr:`file_hashes`.

        >>> sorted(Cache(env_config_hash="abc", file_hashes={"b.xml": "2", "a.xml": "1"}).files())
        ['a.xml', 'b.xml']
        """
        return frozenset(self.file_hashes.keys())

    def diff(self, other: Self) -> set[str]:
        """Compare this cache with another.

        Returns a comprehensive set of all files that have been added,
        removed, or modified.

        The environment config hash is not compared.

        :param other: The cache to compare with.
        :return: The relative paths of all added, removed or modified files.

        >>> old = Cache(env_config_hash="abc", file_hashes={"a.xml": "1", "b.xml": "2"})
        >>> new = Cache(env_config_hash="abc", file_hashes={"a.xml": "1", "b.xml": "3", "c.xml": "4"})
        >>> sorted(old.diff(new))
        ['b.xml', 'c.xml']
        """
        # Get added and removed files (convert to mutable set!)
        changed = set(self.files().symmetric_difference(other.files()))

        # Check for modified files by comparing hashes of common files
        for path in self.files().intersection(other.files()):
            if self.file_hashes[path] != other.file_hashes[path]:
                changed.add(path)

        return changed
