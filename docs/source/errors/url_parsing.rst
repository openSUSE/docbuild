``url_parsing``
===============

Culprit
-------

The value is not a valid URL.
For example, a relative path or a URL without a host is not valid for fields
that expect an HTTP URL.

Solution
--------

Provide a complete URL, including its scheme and host.
For fields that expect an HTTP URL, use a URL such as
``https://example.com/page``.
