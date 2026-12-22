``value_error``
===============

Culprit
-------

A docbuild validator rejected a value that has the right basic type.
For example, ``general.default_lang = "de-ch"`` uses a language code that
docbuild does not support.

Solution
--------

Follow the rule described in the error message.
For an unsupported language, choose a supported code such as ``en-us``.
