.. _cmd_zip:

Creating ZIP Archives
=====================

Some readers want to download the documentation of a product and read it offline.
:command:`docbuild build zip` packs the built HTML, single-HTML and PDF output into ZIP archives for them.

Requirements
------------

Before you run the command, make sure you have the following:

* A completed documentation build in the target directory.
  The command reads the existing output and does not rebuild the documentation.
  See :ref:`build-deliverables` for details.
* The following settings in your ENV config:

  * ``paths.main_portal_config``: The portal config that lists the deliverables.
  * ``paths.target.target_base_dir``: The directory that contains your built deliverables.
  * ``paths.target.target_dir_dyn``: The directory of a docset below ``target_base_dir``.

Running the command
-------------------

Pass one or more doctypes, or use ``--all`` for all supported docsets in all languages:

.. code-block:: console
   :caption: Create the ZIP archive for SLES 16.0 in English

   $ docbuild build zip sles/16.0/en-us

.. code-block:: console
   :caption: Create the ZIP archives for all supported docsets

   $ docbuild build zip --all

You cannot use doctypes and ``--all`` together.

The command creates several archives at the same time.
The ``max_workers`` setting of the app config sets the limit.
You can change it with the global ``--workers`` option:

.. code-block:: console
   :caption: Create up to four ZIP archives at the same time

   $ docbuild --workers 4 build zip --all

What the archive contains
-------------------------

Each product, docset and language gets its own archive.
The archive is stored in the docset directory, for example :file:`en-us/sles/16.0/sles-16.0-en-us.zip`.
It contains one root folder with the HTML, single-HTML and PDF output:

.. code-block:: text
   :caption: Structure of :file:`sles-16.0-en-us.zip`

   sles-16.0-en-us/
   ├── html/
   ├── single-html/
   └── pdf/

Only formats that are enabled for at least one deliverable of the docset are added.
An existing archive is replaced only when the new one is complete.

Handling of errors and symlinks
-------------------------------

The command checks all doctypes and builds first.
If a doctype matches no deliverables in the portal config, it reports the doctype and creates no archive.
If the output of an enabled format is missing or empty, it lists the missing directories and creates no archive.

Symlinks in the build output are followed.
The archive stores the real file under the name of the link, so it never contains a link.
A broken symlink or a symlink loop stops the command with an error.

By default, every symlink must point to a file or directory inside the target directory (``paths.target.target_base_dir``).
A symlink that points outside also stops the command with an error.
This way, the archive cannot contain other files of the host by mistake.
If your build output links to files outside on purpose, add them with ``--follow-external-links``:

.. code-block:: console
   :caption: Create the ZIP archive and follow symlinks to outside files

   $ docbuild build zip --follow-external-links sles/16.0/en-us

The archives do not depend on each other.
If one archive fails, for example because of a broken symlink, the command still creates the other archives.
At the end, it lists all errors and exits with an error.
An older archive of the failed docset is kept.
