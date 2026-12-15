.. _config-dir:

Inspecting Configuration File Locations
=======================================

To see all directories and filenames ``docbuild`` searches for configuration
files—and which files were found, skipped, or not set—run:

.. code-block:: console

   $ docbuild config dir

By default, both **Application Configuration** and **Environment Configuration**
search paths are listed in discovery order (lowest to highest priority). Files
found across different directories are all loaded and merged.

Each candidate path is marked with one of three statuses:

- **Found**: The file exists and is loaded by ``docbuild`` (and merged with
  any other ``Found`` files across search directories).
- **Skipped**: The file exists, but a higher-priority filename in the same
  directory took precedence (for example, :file:`.config.toml` over
  :file:`config.toml`).
- **Not set**: No file exists at that path.


Filtering Output
----------------

Use the options ``--app`` or ``--env`` to inspect only one configuration type:

.. code-block:: console

   $ docbuild config dir --app
   $ docbuild config dir --env

Use ``--found`` or ``--missing`` to show only existing or missing files:

.. code-block:: console

   $ docbuild config dir --found
   $ docbuild config dir --missing

If you pass the global ``--app-config`` or ``--env-config`` option,
auto-discovery is bypassed and only the explicitly specified file is shown:

.. code-block:: console

   $ docbuild --env-config my-env.toml config dir --env
