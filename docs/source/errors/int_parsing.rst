``int_parsing``
===============

Culprit
-------

The value is text that cannot be parsed as an integer.
For example, ``smtp_port`` in the ``[mail]`` section cannot contain
``"not-a-port"``.

Solution
--------

Provide an integer in TOML, without quotes, and follow any range described for
the setting.
For example, use ``smtp_port = 587``.
