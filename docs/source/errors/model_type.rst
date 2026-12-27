``model_type``
==============

Culprit
-------

A configuration section expects a table, but receives a scalar value.
For example, ``mail = "enabled"`` cannot be validated as docbuild's mail model.

Solution
--------

Write the section as a TOML table and provide its required fields:

.. code-block:: toml

   [mail]
   sender = "docbuild@example.org"
   smtp_host = "smtp.example.org"
