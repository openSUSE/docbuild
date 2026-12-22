``bool_type``
=============

Culprit
-------

A boolean field receives a value with the wrong type.
For example, ``rsync.compress = [123]`` supplies a list instead of a boolean.

Solution
--------

Use the TOML boolean ``true`` or ``false``, such as ``compress = true``.
For an unparseable boolean string, see :doc:`bool_parsing`.
