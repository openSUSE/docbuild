``string_type``
===============

Culprit
-------

A field expects text but receives a value of another type.
For example, ``rsync.exclude = [42]`` contains a number where docbuild expects
a string pattern.

Solution
--------

Provide a string value.
For example, use ``exclude = ["*.tmp"]``.
