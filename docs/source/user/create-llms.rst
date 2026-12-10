.. _cmd_llms:

Creating Markdown for AI Tools
==============================

AI assistants and LLM crawlers often read web pages poorly.
Pages full of navigation menus, scripts, and layout markup waste their limited context on noise.
:command:`docbuild build llms` gives them a cleaner version of your documentation.

Why build Markdown files?
-------------------------

The command converts each built HTML page into a plain Markdown file that keeps only the content.
Original HTML heading IDs remain available as anchors when they differ from Markdown heading slugs.
Links between generated pages use Markdown heading slugs.
It also writes an :file:`llms.txt` file, which is an index that points AI tools to all of these Markdown files.
Each HTML page gets a ``<link rel="alternate" type="text/markdown">`` tag, so tools that read the HTML can find the Markdown version.

Use this command when you want AI tools to answer questions about your documentation accurately.
Readers and human visitors still see the normal HTML site.

Requirements
------------

Before you run the command, make sure you have the following:

* A working ``docbuild`` installation.
  See :doc:`install` for details.
* HTML in the target directory or the prebuilt directory.
  The command reads existing HTML and does not rebuild the documentation.
* The following settings, which you can provide either in an ENV config file or with ``-C``:

  * ``paths.target.target_base_dir``: The directory that contains your built deliverables.
  * ``paths.prebuilt_dir``: The directory that contains externally built HTML.
  * ``build.build_llmstxt``: Must be ``true`` to enable generation.
    The command exits without doing anything when this option is ``false``.
  * ``paths.llmstxt_dir``: The subdirectory for the Markdown files and the index.
    The default is :file:`docs`.
    A relative path is resolved against ``target_base_dir``.
  * ``paths.llms_result_dir_dyn``: Optional dynamic directory template for
    generated Markdown files inside ``llmstxt_dir``.
    Supports ``{{lang}}``, ``{{product}}``, ``{{docset}}``, and
    ``{{deliverable}}`` placeholders.
    For example, ``"{{lang}}/{{product}}/{{docset}}/{{deliverable}}"`` places
    ``DC-SLES-compose`` under :file:`en-us/sles/16.1/SLES-compose/index.md`
    instead of keeping the :file:`html/` directory.
    When unset, the HTML directory layout is preserved.
    Omitting distinguishing placeholders (such as ``{{lang}}``,
    ``{{product}}``, or ``{{deliverable}}``) can cause outputs from different
    deliverables to overwrite each other.

Excluding files from LLM output
-------------------------------

Some files, like the GNU Free Documentation License page and Revision History pages, add unnecessary noise for AI tools. You can exclude files from the Markdown generation using the ``[llms]`` section in your ENV config.

* ``[llms].exclude``: An array of filenames or shell glob patterns (``*``, ``?``) to ignore. The default includes :file:`doc-gfdl-license.html` and :file:`rh-*.html`. Usually don't touch this key unless you want to change the default settings.
* ``[llms].exclude-extra``: An array of additional files to ignore. If you want to add additional files, use this key.

If you want to ignore new files for your specific project, it is recommended to add them to ``[llms].exclude-extra`` rather than overwriting the default ``exclude`` list.

|project| merges ``exclude`` and ``exclude_extra`` into a single list, placing  ``exclude`` items first followed by ``exclude_extra``. Any duplicate patterns are removed while preserving their original order.

Running the command
-------------------

To generate Markdown, pass specific doctypes (like ``sles/15-SP6/en-us``) or use ``--all`` to scan both the target and prebuilt directories.
For a doctype, the command searches the target's configured directory layout and :file:`LANG/PRODUCT/DOCSET/` under ``paths.prebuilt_dir``.
It scans each matching prebuilt directory recursively, including any nested language directories.
The directory names, not the prebuilt URLs in the portal configuration, determine which files match.
For example, ``cloudnative/rancher-ai/en-us`` selects :file:`en-us/cloudnative/rancher-ai/` under the prebuilt directory.

Prebuilt Markdown is written under ``paths.llmstxt_dir`` in the target directory, preserving the path relative to ``paths.prebuilt_dir`` unless ``paths.llms_result_dir_dyn`` is set.
If target and prebuilt HTML map to the same Markdown path, the prebuilt file takes precedence.
With ``--all``, the target and prebuilt directories must not overlap.
Use ``-m`` to leave the source HTML unchanged; without it, the command updates both target and prebuilt HTML with links to Markdown.

Do the following:

.. steps::

  .. step:: Choose how to provide the settings

    Provide the settings in the way you prefer:

    * In an arbitrary file (like :file:`env.toml`), set the options listed in the section above. docbuild does not search for this name by default, so pass it with ``--env-config env.toml`` and run:

      .. code-block:: console
        :caption: Pass a custom ENV config file

        $ docbuild --env-config env.toml build llms

    * In :file:`env.{role}.toml`, where ``{role}`` is the environment role such as ``devel`` or ``production``, set the options listed in the section above. Store the file in a standard location.
      Run :command:`docbuild build llms` from the directory that contains the file. The default role is ``production``, so the default file name is :file:`env.production.toml`.

    * On the command line, pass each setting with ``-C``/ ``--set-env`` as a ``KEY=VALUE`` pair.
      You do not need an ENV config file for this.
      If you also have an env config file, the ``-C`` values override it for that run.

      .. code-block:: console
        :caption: Pass the settings on the command line

        $ docbuild -C paths.target.target_base_dir=/path/to/builds \
           -C build.build_llmstxt=true \
           build llms

  .. step:: Check the output directory

    It contains the Markdown files and :file:`llms.txt` in the ``llmstxt_dir`` subdirectory.

.. note::

   Run the command again after each new build to update the Markdown files.
   If you enable ``build.build_llmstxt`` for your normal builds, the Markdown files are generated during the build and you do not need this command.
