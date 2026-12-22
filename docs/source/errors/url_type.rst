``url_type``
============

Culprit
-------

An HTTP URL field receives a value that is not a URL string.
For example, ``general.canonical_url_domain = 123`` uses a number.

Solution
--------

Provide a quoted HTTP or HTTPS URL, such as
``canonical_url_domain = "https://docs.example.com"``.
For a malformed URL, see :doc:`url_parsing`; for an unsupported scheme, see
:doc:`url_scheme`.
