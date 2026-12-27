``dict_type``
=============

Culprit
-------

The ``products`` setting expects a mapping from product acronyms to names, but
receives a value of another type.
For example, ``products = []`` is a list, not a mapping.

Solution
--------

Define the values in a TOML table:

.. code-block:: toml

   [products]
   sles = "SUSE Linux Enterprise Server"
