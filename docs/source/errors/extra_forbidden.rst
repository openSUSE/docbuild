``extra_forbidden``
===================

Culprit
-------

The input contains a key that the model does not allow.
Pydantic reports this only when the particular model forbids unexpected
fields; some docbuild models allow them.
This often means the key is misspelled, belongs in a different section, or was
removed from the supported configuration.

Solution
--------

Remove the unexpected key or replace it with the supported key name in the
correct section.
Use the reported location to find it, then check the relevant configuration
documentation.
