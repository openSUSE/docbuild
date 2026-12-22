``enum``
========

Culprit
-------

The value for ``general.role`` is not a valid environment role.
Docbuild accepts ``production``, ``staging``, or ``testing``, along with aliases
such as ``prod``, ``stage``, and ``devel``.

Solution
--------

Set ``general.role`` to one of the supported roles or aliases.
For example, use ``role = "production"``.
