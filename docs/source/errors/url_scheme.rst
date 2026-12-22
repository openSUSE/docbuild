``url_scheme``
==============

Culprit
-------

The value is formatted as a URL, but its scheme is not supported by the field.
Docbuild's HTTP URL fields accept ``http`` and ``https`` schemes.

Solution
--------

Use an ``http://`` or ``https://`` URL.
For example, replace ``ftp://example.com/page`` with
``https://example.com/page`` when the target supports HTTPS.
