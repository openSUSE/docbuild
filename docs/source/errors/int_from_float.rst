``int_from_float``
==================

Culprit
-------

An integer field receives a decimal number.
For example, ``mail.smtp_port = 587.5`` is not a whole-number port.

Solution
--------

Use a whole number from 1 to 65535, such as ``smtp_port = 587``.
For text that cannot be parsed as an integer, see :doc:`int_parsing`.
