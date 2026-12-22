``int_type``
============

Culprit
-------

An integer field receives a value of the wrong type.
For example, ``mail.smtp_port`` cannot be a list.

Solution
--------

Set ``smtp_port`` to a whole number from 1 to 65535, such as ``587``.
For text that cannot be parsed as an integer, see :doc:`int_parsing`.
For a decimal value, see :doc:`int_from_float`.
