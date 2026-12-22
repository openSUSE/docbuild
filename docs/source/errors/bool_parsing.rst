``bool_parsing``
================

Culprit
-------

The value cannot be interpreted as a boolean.
For example, a setting such as ``archive`` in the ``[rsync]`` section cannot
use an arbitrary string such as ``"sometimes"``.

Solution
--------

Use ``true`` or ``false`` for a boolean value in TOML.
For example, set ``archive = true`` or ``archive = false``.
