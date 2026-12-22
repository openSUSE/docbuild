``missing``
===========

Culprit
-------

The model requires a field, but the input does not contain it.
The error location identifies the missing field.

Solution
--------

Add the field at the reported location, using the field name and value type
expected by the configuration or metadata format.
Check for misspelled keys and consult :ref:`validate-config` for configuration
validation guidance.
