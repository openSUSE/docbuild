Running docbuild
================

If you have installed the docbuild tool from the source code, run it using
:command:`uv run` to ensure that the correct Python version and environment are used.

.. code-block:: console

   $ uv run docbuild --help

In case you have installed different Python versions using :command:`uv python install` (see :ref:`qs-prepare-installation`), specify the Python version to use with the ``-P``/``--python <VERSION>`` option:

.. code-block:: console

   $ uv run --python 3.14 docbuild --help

Help topics
-----------

Run :command:`docbuild help` to list short explanations of common topics. For example,
:command:`docbuild help envconfig` (or :command:`docbuild help env`) explains
where Docbuild looks for environment configuration. Other topics are
``appconfig`` (``app``), ``portalxml`` (``xml``), ``doctypes``, and ``logs``.
Each topic links to the full documentation and works without loading the
configuration files.

Command logs
------------

Docbuild writes file logs for :command:`docbuild build index`,
:command:`docbuild build llms`, :command:`docbuild build run`,
:command:`docbuild build sitemap`, :command:`docbuild metadata run`, and
:command:`docbuild publish run`. The default log file opens when the first
record is written. Routine commands such as :command:`docbuild config list`
display diagnostics in the terminal.

Command aliases
---------------

Use ``ls`` as a shortcut for ``list`` in the ``cache``, ``config``,
``portal``, and ``repo`` command groups. For example,
:command:`docbuild cache ls --type json` lists JSON cache files. All arguments and
options work as with ``list``. Like ``config list``, ``config ls`` displays
configuration without requiring validation; add ``--validate`` to validate it.
