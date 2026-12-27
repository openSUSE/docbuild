``float_type``
==============

Culprit
-------

A floating-point field receives a value of the wrong type.
For example, ``mail.timeout`` cannot be a list.

Solution
--------

Provide a positive, finite number, such as ``timeout = 10.0``.
An unparseable text value is a different error.
