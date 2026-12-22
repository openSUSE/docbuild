``list_type``
=============

Culprit
-------

A field expects a list, but receives a single value.
For example, ``rsync.exclude = "*.tmp"`` is a string instead of a list.

Solution
--------

Use TOML array syntax, such as ``exclude = ["*.tmp"]``.
