###############################
:octicon:`checklist` Change Log
###############################

All notable changes to this project will be documented in this file.

The format is based on `Keep a Changelog <https://keepachangelog.com/en/1.0.0/>`_
and adheres to `Semantic Versioning <https://semver.org/spec/v2.0.0.html>`_.


Changes for the upcoming release can be found in the
`"changelog.d" directory <https://github.com/openSUSE/docbuild/tree/main/changelog.d>`_ of the repository.

..
   Do *NOT* add changelog entries here!

   This changelog is managed by towncrier and is compiled at release time.

   See https://opensuse.github.io/docbuild/developer/create-release.html
   for details.

.. towncrier release notes start

Version 0.34.0
==============

Improved Documentation
----------------------

- Improved the docstrings of the reference checks in :mod:`docbuild.config.xml.references` (related to :gh:`327`). (:gh:`892`)
- Improved the docstrings of the system dependency checks in :mod:`docbuild.utils.sysdeps` (related to :gh:`327`). (:gh:`893`)
- Improved the docstrings of the product catalog and enum in :mod:`docbuild.models.product` (related to :gh:`327`). (:gh:`903`)
- Improved the docstrings of the CLI status messages in :mod:`docbuild.cli.message` (related to :gh:`327`). (:gh:`904`)
- Improved the docstrings of the build run state in :mod:`docbuild.models.run` (related to :gh:`327`). (:gh:`908`)


Features
--------

- Extended doctype syntax with optional deliverable selectors (``:ID_OR_DC[,ID_OR_DC...]``) so builds and related commands can target specific deliverables, deduplicate deliverable filters when merging doctypes, preserve sibling entries in docset JSON manifests during partial rebuilds, and fail early with unmatched selector errors. (:gh:`797`)
- Added ``-l`` and ``--skip-llms`` to ``docbuild build run`` to skip
  generating Markdown files and ``llms.txt`` for a single build without
  changing the environment configuration. (:gh:`877`)
- Validated JSON-LD structure while preserving valid fields from imperfect metadata.
  Recognize DAPS and Antora HTML, reduce noisy warnings for Schema.org extensions,
  and report likely field typos with per-file debug diagnostics. (:gh:`882`)
- Validated the Portal Config (``paths.main_portal_config``) before executing portal-dependent CLI subcommands (``build run``, ``build zip``, ``metadata run``, ``repo clone``, ``check files``, ``publish run``, and ``portal list``) via ``@requires_valid_portal``. (:gh:`884`)
- Added the :command:`docbuild config dir` subcommand to display configuration file search paths and indicate whether each candidate file is ``Found``, ``Skipped``, or ``Not set`` (with ``--app``, ``--env``, ``--found``, and ``--missing`` filtering options). (:gh:`891`)
- Added the :command:`docbuild repo update` subcommand to update permanent repositories. Pass one or more repositories (as a URL, ``SERVICE://org/repo``, or ``org/repo``) or use ``--all`` to update every repository in the permanent directory. Repositories that are not cloned yet are skipped with a hint to run :command:`docbuild repo clone` first. The command continues after a failed repository, prints a summary of the updated, failed, and skipped repositories, and exits with code ``1`` if any repository failed or was skipped. (:gh:`895`)


Infrastructure
--------------

- Introduced snapshot testing with ``syrupy`` for the ``portal list``
  command to detect CLI output formatting regressions. (:gh:`345`)
- Updated pydata-sphinx-theme from 0.24.0 to 0.25.0. (:gh:`899`)
- Disabled macOS runners for regular pull requests. Only allow them on a release branch with a 5min timeout. (:gh:`910`)

Code Refactoring
----------------

- Assigned descriptive names to asyncio tasks in the LLMs HTML processing and shared worktree pipelines, and wrapped top-level CLI :func:`asyncio.run` entrypoints with named tasks using :func:`~docbuild.utils.concurrency.run_named` so log lines show meaningful ``taskName`` values instead of generic ``Task-N`` IDs. (:gh:`878`)
- Improved LLM documentation generation performance by reusing parsed HTML
  DOM trees across processing stages, avoiding redundant parsing while
  preserving generated Markdown and HTML output. (:gh:`886`)


Version 0.33.0
==============

Bug Fixes
---------

- Preserve symbolic links when generating Markdown for AI tools from HTML builds. (:gh:`795`)
- Fix malformed JSON-LD titles in generated LLM documentation by falling back to a valid HTML heading or the static deliverable title. Exclude Revision History pages matching :file:`rh-*.html` by default while preserving existing file exclusions. (:gh:`857`)
- Configured a deterministic Git identity to avoid slow hostname lookups when
  creating temporary worktrees (affected test file :file:`tests/test_notification.py`). This reduces the time spent on the test suite from 1min -> ~25s. (:gh:`863`)
- Fixed :func:`~docbuild.utils.concurrency.run_parallel`, which hung when the input queue was full at the end of the input, for example with five or more items and ``limit=1``.
  Positional ``worker_args`` are now passed after the item, as documented.
  The result queue is now bounded like the input queue, and failed items and the end signal are no longer dropped when it is full.
  An error from the input iterator is now raised instead of ending the iteration as if it was complete. (:gh:`870`)
- Catch XML syntax errors when loading Portal configuration files and display a formatted Rich error message instead of a traceback. (:gh:`881`)


Improved Documentation
----------------------

- Improved docstrings (related to :gh:`327`):

  - in :mod:`docbuild.tasks.metadata.prebuilt`. (:gh:`860`)
  - in the XInclude helper functions, :mod:`docbuild.config.xml.xinclude`. (:gh:`864`)
  - in the live progress display in :mod:`docbuild.utils.display`. (:gh:`872`)
  - in the doctype model in :mod:`docbuild.models.doctype`. (:gh:`880`)

- Added new section "Preparing Rootless Docker" in the Developer Guide. (:gh:`875`)



Features
--------

- Added optional build failure emails for product maintainers and a run-wide
  digest for administrators. Enable notifications with ``general.enable_mail``
  and configure the SMTP relay in the environment's ``[mail]`` section. (:gh:`749`)
- Add monotonic build run ID numbering and structured outcome tracking models for deliverable results. (:gh:`767`)
- Generated Markdown now links to generated Markdown pages instead of their HTML counterparts, preserving fragment targets. Links to excluded or omitted HTML pages are converted to readable plain text. (:gh:`808`)
- Added ``paths.llms_result_dir_dyn`` to customize the Markdown output subdirectory using ``{{lang}}``, ``{{product}}``, ``{{docset}}``, and ``{{deliverable}}`` placeholders with early config validation. (:gh:`819`)
- The :command:`docbuild build zip` command now creates several ZIP archives at the same time, up to ``max_workers`` from the app config.
  If an archive fails, the other archives are still created, and all errors are reported at the end. (:gh:`871`)


Infrastructure
--------------

- Added :file:`src` to ``testpaths`` in :file:`.pytest.ini`, so pytest also runs the doctests in the source code.
  Fixed seven doctests in :mod:`docbuild.models.doctype`, :mod:`docbuild.models.language`, :mod:`docbuild.utils.concurrency`, :mod:`docbuild.utils.decorators` and :mod:`docbuild.utils.paths` that did not match the current code.
  Added the pytest plugin :file:`tests/doctest_fixtures.py` with a ``doctest_namespace`` fixture, so doctests can use :mod:`asyncio` without an import line. (:gh:`868`)
- For :file:`tools/sync-cn2prebuilt.sh`: Sync HTML files recursively and preserve latest and dev links. Add repeatable ``--path`` as an alternative to ``--from-file``. (:gh:`877`)
- Created :file:`Dockerfile` and documentation (:gh:`875`).


Version 0.32.0
==============

Bug Fixes
---------

- Routine commands now skip file logging. Build, metadata, and publish runs
  open the default log file when the first record is written. (:gh:`784`)
- ``docbuild build run`` now checks all doctypes against the portal
  configuration first. If a doctype matches no deliverables, it prints an
  error message and exits with a non-zero code before updating repositories
  or generating any files. Previously, it silently reported success without
  building anything. (:gh:`830`)
- Built transfers now omit hidden directories from target directories while
  preserving hidden files. (:gh:`845`)
- Fixed the HTML and PDF paths of deliverables whose DC file name starts with
  ``DC-C`` or ``DC-D``. The ``DC-`` prefix was removed with :meth:`str.lstrip`,
  which also removed all following ``C``, ``D`` and ``-`` characters, so
  ``DC-Container-guide`` became ``ontainer-guide``. The prefix is now removed
  with :meth:`str.removeprefix` (:gh:`841`). (:gh:`854`)


Improved Documentation
----------------------

- Improved docstrings throughout the codebase (related to :gh:`327`):

  - Improved the ``docbuild portal list`` module docstrings. (:gh:`810`)
  - Improved the :command:`docbuild cache` module docstrings. (:gh:`811`)
  - Improved the :command:`docbuild build index` and
    :command:`docbuild build sitemap` command docstrings. (:gh:`817`)
  - Improved the :command:`docbuild config list` and
    :command:`docbuild config theme` command docstrings. (:gh:`820`)
  - Improved the lifecycle and product model docstrings and fixed wrong
    examples in :class:`~docbuild.models.lifecycle.LifecycleFlag`. (:gh:`821`)
  - Improved the :class:`~docbuild.models.language.LanguageCode` docstrings.
    (:gh:`825`)
  - Improved the :class:`~docbuild.models.repo.Repo` and
    :meth:`~docbuild.utils.git.ManagedGitRepo.create_worktree` docstrings.
    (:gh:`829`)
  - Improved the placeholder handling docstrings in
    :mod:`docbuild.config.app`. (:gh:`832`)
  - Improved the validator and serializer docstrings in
    :mod:`docbuild.models.manifest`. (:gh:`834`)
  - Improved the :class:`~docbuild.models.cache.Cache` docstrings in
    :mod:`docbuild.models.cache`. (:gh:`836`)
  - Improved the :class:`~docbuild.cli.alias.AliasGroup` docstrings in
    :mod:`docbuild.cli.alias`. (:gh:`839`)
  - Improved the
    :class:`~docbuild.models.deliverable.paths.DeliverablePaths` docstrings
    in :mod:`docbuild.models.deliverable.paths`. (:gh:`840`)
  - Improved the :class:`~docbuild.models.homepage.Homepage` and related
    class docstrings in :mod:`docbuild.models.homepage`. (:gh:`847`)

- Introduce steps directive to make procedures visually more distinctive. (:gh:`812`)
- Applied steps/step directive for all procedures in all guides. (:gh:`813`)


Features
--------

- Added :command:`docbuild help` with quick guides to environment and application
  configuration, portal XML, doctype syntax, and logging. (:gh:`385`)
- Added the ``archive``, ``compress``, ``verbose``, and ``partial`` settings to the
  ``[rsync]`` section of the ENV config (related to :gh:`461`). (:gh:`461`)
- Showed live progress for portal XML parsing, repository updates, and metadata worktree creation during builds. (:gh:`720`)
- Fixed the YAML frontmatter in LLM Markdown files to correctly extract and display the ``product`` and ``version`` values during retroactive builds (``docbuild build llms``). The redundant ``language`` key has been completely removed from the output. (:gh:`799`)
- Converted Antora and DocBook admonition boxes to GitHub-flavored Markdown alert syntax (e.g., ``> [!NOTE]``, ``> [!TIP]``, ``> [!WARNING]``) in LLM Markdown output. (:gh:`801`)
- Logged missing or invalid JSON-LD metadata fields at ``WARNING`` level and display a Rich ``Warning`` message on stderr during LLM Markdown generation. (:gh:`802`)
- Supported configuring products via a ``[products]`` mapping (``acronym = "Full Name"``) in :file:`env.toml` with layered configuration merging and a read-only product catalog, validate portal XML product IDs with typo suggestions, and use the catalog across CLI completion, portal listing, and LLM documentation generation. (:gh:`803`)
- Preserved table of contents links in generated Markdown for main HTML pages (such as ``index.html``, subdeliverable entry pages, and book/set landing pages) while keeping navigation sidebars and non-main page TOCs stripped. (:gh:`805`)
- Resolved human-readable category names in LLM Markdown frontmatter and normalize heading anchors, list spacing, and alert markers. (:gh:`828`)
- Added the :command:`docbuild build zip` subcommand. It creates one ZIP archive of the HTML, single-HTML and PDF output for each product, docset and language (:gh:`783`). (:gh:`844`)


Infrastructure
--------------

- Added an Epic issue template with a prefilled ``Epic:`` title, a required goal, and optional success criteria. Related work can be tracked in sub-issues. (:gh:`809`)
- The changelog check now excludes ``changelog.d/README.rst`` from newsfragment filename validation, so updates to the README no longer fail the check. (:gh:`814`)
- Fixed SLES 16.1 Portal Config file for Quickstart Guide. (:gh:`851`)
- Restricted macOS CI to Python 3.15 to reduce workload after recent GitHub-hosted runner timeouts. This may mitigate the issue, which appears to be on GitHub's side. (:gh:`852`)
- Updated project dependencies and CI actions.

  - Updated Sphinx Design from 0.7.0 to 0.8.0. (:gh:`792`)
  - Updated JustHTML from 3.16.0 to 3.17.1. (:gh:`793`)
  - Updated pytest-asyncio from 1.4.0 to 1.5.0. (:gh:`790`)
  - Updated Pyrefly from 1.4.0 to 1.5.0. (:gh:`826`)
  - Updated IPython from 9.18.1 to 9.19.1. (:gh:`827`)
  - Updated ``astral-sh/setup-uv`` from 10.3.2 to 10.4.0. (:gh:`843`)
  - Updated SemVer from 3.1.0 to 3.1.3. (:gh:`849`)


Security
--------

- Updated :mod:`lxml` to version >=6.2.0. For details see `<https://github.com/lxml/lxml/releases/tag/lxml-6.2.0>`_. (:gh:`835`)


Version 0.31.0
==============

Bug Fixes
---------

- Skipped building deliverables for unsupported docsets while still generating their JSON manifests with an empty documents list. (:gh:`751`)
- Fixed DAPS builds with multiple translation languages by preserving hreflang parameter quoting.
  Fixed Markdown frontmatter generation by serializing assigned category IDs instead of XML elements.
  Build failures now report stdout, stderr, and exit codes, and JSON-LD diagnostics identify the affected HTML file. (:gh:`776`)
- Fixed unwanted navigation content in Markdown converted from DAPS HTML without generator metadata (command :command:`docbuild build llms`).
  Skip links, site logos, breadcrumbs, and duplicate navigation titles are now removed while document headings and images are preserved. (:gh:`777`)
- Fixed duplicate ``<link rel="alternate">`` tags injected into HTML headers during retroactive LLM generation. Replaced relative paths with absolute web URLs to properly route automated AI crawlers. (:gh:`786`)
- Fixed an issue where retroactive LLM generation placed Markdown files directly into the root ``/docs/`` directory instead of preserving the ``language/product/docset/html`` output hierarchy. (:gh:`787`)


Improved Documentation
----------------------

- Explained the default output directory and show how to choose the standard location. (:gh:`774`)
- Added a Quick Start card to the documentation landing-page grid and improved navigation by spacing icons from their labels and separating top-level links with vertical dividers. (:gh:`783`)
- Added a new Quick Start Guide. (:gh:`789`)


Features
--------

- Improved Markdown output generated for LLMs by converting HTML tables and images into native Markdown, formatting DocBook and Antora admonitions as blockquotes, fixing heading number spacing, and removing leftover HTML artifacts and empty list markers. (:gh:`675`)
- Added the global ``-A`` / ``--set-app`` command-line option to override application configuration values. The option supports the same ``KEY=VALUE`` syntax and dotted-key handling as ``--set-env``. (:gh:`681`)
- Added live status showing the current HTML directory while generating a sitemap
  with :command:`docbuild build sitemap` or :command:`docbuild build run`.
  Animation is disabled for non-interactive terminals and verbose logging. (:gh:`713`)
- The ``llms`` command is now available as :command:`docbuild build llms`, grouped
  alongside the other build-related commands. (:gh:`761`)
- Improved the ``tools/migrate-config.sh`` migration script, which now also accepts a Docserv config directory, enables XInclude output by default, and provides the schema in the output directory, and updated its documentation accordingly. (:gh:`763`)
- Allowed passing specific doctypes to ``docbuild build llms`` (and add an ``--all`` flag) to limit HTML-to-Markdown conversion to specific products or docsets. (:gh:`764`)
- Added the ``-m`` / ``--only-md`` option to the :command:`docbuild build llms` command, allowing users to generate Markdown and `:file:llms.txt` files without modifying the original HTML source files. (:gh:`765`)
- Added the ``[llms]`` configuration section to exclude specific HTML files from Markdown conversion. The ``exclude`` list defaults to ignoring the GPL license page (:file:`doc-gfdl-license.html`), and users can append custom rules via ``exclude-extra``. (:gh:`778`)
- Revised the YAML frontmatter for LLM-generated Markdown files by removing the ``generator`` and ``deliverable_id`` keys to reduce token noise. Replaced the condensed ``build_date`` with specific ``dateCreated``, ``dateModified``, and ``datePublished`` fields directly extracted from the HTML's JSON-LD metadata. (:gh:`779`)


Infrastructure
--------------

- Several dependency updates:

  * `Bump myst-parser from 5.1.0 to 5.2.0 (#791) <https://github.com/openSUSE/docbuild/pull/791>`_
  * `Bump soupsieve from 2.9 to 4.0 (#771) <https://github.com/openSUSE/docbuild/pull/771>`_
  * `Bump github/codeql-action from 4.38.0 to 4.39.1 (#725) <https://github.com/openSUSE/docbuild/pull/725>`_
  * `Bump pytest-datadir from 1.8.0 to 1.9.0 (#759) <https://github.com/openSUSE/docbuild/pull/759>`_
  * `Bump pydata-sphinx-theme from 0.23.0 to 0.24.0 (#758) <https://github.com/openSUSE/docbuild/pull/758>`_


Code Refactoring
----------------

- Fixed CodeQL issues in code (:gh:`757`)
- Refactored the build tasks for better maintainability. :file:`llms.py` has been converted into a package (``llms/``) with logically separated modules (``dom``, ``markdown``, ``cleaners``, and ``core``). Additionally, :file:`runner.py` was simplified by extracting the LLM text generation logic into its own dedicated :file:`llms/generator.py` file. (:gh:`766`)


Version 0.30.0
==============

Bug Fixes
---------

- Fixed xref deliverable links to include localized descriptions and honor the xref description treatment. (:gh:`728`)
- Category ranks in generated JSON manifests are now assigned sequentially in steps of 10, so filtered categories no longer leave gaps. (:gh:`734`)
- Rename ``sles4nvidia`` to ``sles-nvidia``. (:gh:`735`)
- Localized deliverables now inherit output format settings from their English reference so generated metadata manifests include translated PDF URLs. (:gh:`742`)
- Combine locale-level and DC-level subdirectories and normalize the resulting
  path. (:gh:`743`)


Improved Documentation
----------------------

- Clarified the pull request guide with a fork-based workflow and a cross-reference to development environment setup. (:gh:`726`)


Features
--------

- Added a "Live" progress view for building deliverables, which displays a progress bar alongside real-time logging output without breaking the terminal layout. It can be enabled using the new ``--live`` or ``-L`` options in the :command:`build run` command. (:gh:`154`)
- :command:`docbuild check files` now groups deliverables under the repository and
  branch they were collected from, and falls back to the ``supported``
  lifecycle when none was requested instead of showing ``unknown``. (:gh:`695`)
- Introduce new product ``sles4nvidia`` (:gh:`727`)
- Allowed ``category`` attribute in xref deliverable. (:gh:`737`)


Infrastructure
--------------

- Add :file:`CONTRIBUTING.md` and PR template to set contributor expectations. (:gh:`718`)
- Avoid :exc:`~pytest.PytestDeprecationWarning` (:gh:`745`)


Version 0.29.0
==============

Bug Fixes
---------

- Directory validation now attempts to create missing directories directly,
  instead of rejecting paths based on a parent-directory permission precheck.
  Creation failures now report the underlying filesystem error. (:gh:`692`)
- Renamed the ``hidden`` lifecycle to ``unpublished`` to match the portal schema, and keep unpublished releases out of ``homepage.json``. (:gh:`701`)
- Fixed ENV configuration discovery. An autouse pytest fixture isolates CLI tests from local user and system configurations by redirecting configuration path lookups to an isolated temporary directory per test. (:gh:`709`)


Improved Documentation
----------------------

- Documented array values for ``--set-env`` as comma-separated items enclosed in square brackets. (:gh:`697`)
- Added missing prompt for console code blocks. Additionally, add option ``copybutton_here_doc_delimiter = "EOF"`` to
  support HERE scripts. (:gh:`698`)
- Improved docstrings for concurrency utilities, documenting parameters, return values, exceptions, and usage examples. (:gh:`710`)


Features
--------

- Implemented on-the-fly HTML canonicals and hreflang links by dynamically injecting available translations as XSLT parameters into the DAPS build command. (:gh:`13`)
- Added a sitemap generator using the :command:`build sitemap` that automatically creates a :file:`sitemap.xml` post-build and can be triggered via a new ``--sitemap`` flag. (:gh:`44`)
- Optimized Git worktree creation during builds by grouping deliverables that share the same repository and branch, significantly reducing I/O overhead and Git lock contention. (:gh:`425`)
- Added :command:`docbuild publish run` command to publish built documentation to a remote destination via ``rsync --files-from``. (:gh:`582`)
- Added ``ls`` as an alias for ``list`` in the ``cache``, ``config``, ``portal``, and ``repo`` command groups. (:gh:`598`)
- Introduced a shared :class:`~docbuild.cli.message.Message` abstraction for consistent CLI status labels and optional symbols, and adopted it in the :command:`config validate`, :command:`doctor`, and :command:`cache` commands. Symbols can be disabled with the new top-level ``symbols`` application configuration option. (:gh:`671`)
- Added ``-n`` / ``--dry-run`` option to :command:`docbuild publish run` to simulate publishing without making changes. (:gh:`702`)


Code Refactoring
----------------

- Added tests for manifest metadata validation and error handling. (:gh:`705`)


Security
--------

- setuptools: Windows path escape via :file:`namespace_packages.txt` during legacy wheel installation Description.

  * CVSS:4.0/AV:L/AC:H/AT:P/PR:L/UI:A/VC:N/VI:L/VA:L/SC:N/SI:N/SA:N
  * GHSA-xmj3-9gf7-h52w
  * No CVE yet (:gh:`694`)


Version 0.28.0
==============

Improved Documentation
----------------------

- Improves documentation for the :class:`~docbuild.utils.pidlock.PidFileLock` class and related types in :file:`src/docbuild/utils/pidlock.py`. (:gh:`616`)
- Standardized shell code blocks in the documentation: ``shell-session`` is
  now ``console`` everywhere. Added copy-button support for ``pycon`` blocks
  and made the copy button skip prompts and output, so only the actual
  command is copied. (:gh:`670`)


Features
--------

- Rsync transfers now exclude version-control directories and backup or temporary
  files by default. The ENV ``[rsync]`` section can extend the defaults with
  ``exclude_extra``, replace them with ``exclude``, or disable them with empty lists. (:gh:`617`)


Infrastructure
--------------

- Fixed issue in :file:`.github/workflows/gh-pages.yml` when deploying to GitHub Pages. (:gh:`685`)


Code Refactoring
----------------

- Rename ``DEFAULT_LANGS`` to ``DEFAULT_LANG``. There is only ever one
  default language, so the constant is now a plain string instead of a
  single-element tuple, and the hardcoded ``"en-us"`` checks use it. (:gh:`663`)


Version 0.27.0
==============

Breaking Changes
----------------

- Refactored :command:`docbuild build` into a command group and move build execution to the :command:`docbuild build run` subcommand. (:gh:`601`)
- Refactored the :command:`docbuild metadata` command into a Click group and moved its core execution logic to the new :command:`docbuild metadata run` subcommand. (:gh:`599`)


Bug Fixes
---------

- Fix Pydantic validation error during metadata extraction for prebuilt deliverables by properly handling empty ``dateModified`` fields. (:gh:`517`)
- Fixed missing form feed (``\f``) separators in CLI docstrings so internal developer parameter documentation is not leaked into ``--help`` outputs. (:gh:`636`)
- Fixed :command:`docbuild doctor` failing to extract versions for tools
  such as :command:`jing` and :command:`trang`. Version checking now uses tool-specific
  arguments and execution timeouts to reliably detect installed dependencies. (:gh:`659`)
- Fixed :command:`docbuild portal list` showing every English (``en-us``)
  deliverable twice in the tree and ``--flat`` output. (:gh:`661`)
- Fixed runtime placeholder expansion in DAPS command templates so default :command:`docbuild metadata run` and build commands no longer pass literal braces to DAPS. (:gh:`668`)
- Fixed GitHub Pages documentation deployment where historical version directories and old entries in :file:`versions.json` were not pruned.


Improved Documentation
----------------------

- Explained partial configuration files in the User Guide. (:gh:`645`)


Features
--------

- Added the :command:`docbuild portal dir` subcommand to display the directory where the portal configuration is stored. (:gh:`596`)
- Added the :command:`docbuild metadata dir` subcommand to easily display the metadata cache directories (supports ``--json`` and ``--meta`` flags). (:gh:`600`)
- Add :command:`docbuild build dir` subcommand to output the raw build target directory for use in scripts. (:gh:`602`)
- Refactored the :command:`docbuild check files` subcommand to correctly resolve cross-repository references, gracefully skip missing translations and empty locales instead of failing, and provide a structured, visual tree output of the verification results. (:gh:`603`)
- Added a ``files_from`` option to ``RsyncOptions``. When it is set, ``rsync()`` passes ``--files-from <file>`` to rsync, so only the paths listed in the file are transferred. In archive mode it also passes ``-r``, because rsync turns off the recursion implied by ``-a`` when a file list is used. The paths are relative to the source, and the file is not read or validated by ``rsync()``. (:gh:`606`)
- Added :command:`docbuild config init` to create starter configuration files from
  built-in defaults, with ``--app`` and ``--env`` selection, environment roles via ``--role``, and protection
  against overwriting existing files. (:gh:`620`)
- Added support for the XDG Base Directory Specification's :envvar:`XDG_CONFIG_DIRS` as a system-wide configuration location. Docbuild now also searches ``/etc/xdg/docbuild`` (or every directory listed in :envvar:`XDG_CONFIG_DIRS`) before the fixed ``/etc/docbuild`` directory, which still takes precedence over it. (:gh:`627`)
- Added shell completion for doctypes: products, docsets from the portal
  config, and languages are completed segment by segment in all commands that
  accept ``DOCTYPES``. The new :ref:`shell-completion` task in the User Guide
  explains how to enable completion in Bash, Zsh, and Fish. (:gh:`648`)
- Add ``docbuild build index`` command to render HTML index pages from aggregated JSON metadata using Jinja2 templates. (:gh:`673`)


Infrastructure
--------------

- Configure Pyright diagnostic settings in :file:`pyrightconfig.json` for static type checking. (:gh:`536`)
- Improved test coverage for the ``config validate`` and ``cache`` CLI commands. (:gh:`634`)
- Added ``pytest-datadir`` to the test dependencies and extracted the inline XML
  from the ``xmlnode`` fixture in ``tests/config/xml/test_check.py`` into
  ``tests/config/xml/data/xmlnode.xml`` (loaded via ``pytest-datadir``). (:gh:`658`)


Code Refactoring
----------------

- Improve static type annotations and stability across models, tasks, and CLI modules. (:gh:`536`)
- Sort subcommands for main command and remove a double call for portal subcommand.


Version 0.26.0
==============

Breaking Changes
----------------

- ``paths.target.target_base_dir`` must now be a local directory. Configurations that set a remote value such as ``user@host:/srv/docs`` are rejected, so move that destination into the ``[remote]`` section. (:gh:`605`)


Bug Fixes
---------

- Fixed a validation crash where ``EnvConfig.from_dict()`` would fail on default configurations because DAPS runtime placeholders (like ``{{builddir}}``) were mistakenly evaluated as environment configuration variables. (:gh:`619`)
- Fixed :command:`docbuild check files` crashing with an :exc:`AttributeError` when a deliverable has no Git repository configured. Such deliverables are now skipped. The command also no longer silently checks *all* DC files when called without arguments: either provide one or more doctypes or use the new ``--all`` option. The two are mutually exclusive. (:gh:`635`)
- :command:`docbuild repo clone` now requires repository arguments or ``--all`` to prevent
  accidental cloning of all configured repositories.
  Combining repository arguments with ``--all`` produces a usage error. (:gh:`638`)
- Fix GitHub workflow file :file:`check-changelog.yml` as tag v3 isn't available anymore. Switch to version v3.0.5. (:gh:`647`)
- Fixed :command:`docbuild doctor` only displaying the last checked system dependency in the summary table. All checked dependencies are now rendered. (:gh:`651`)

Improved Documentation
----------------------

- Document search locations and file names for application and environment configuration in the User Guide. (:gh:`434`)
- Rewrote the :command:`docbuild llms` User Guide page to explain why Markdown files are useful, what requirements apply, and how to run the command with an env file or ``-C`` options. (:gh:`626`)
- The configuration documentation is now split into a concept section and a task section. It explains where docbuild searches for application and environment configuration files, how multiple files are merged, and how the ``--app-config`` and ``--env-config`` options change the search. It also documents the XDG environment variables that change the per-user directories on Linux and macOS, and the ``--flat`` and ``--validate`` options of :command:`docbuild config list`. (:gh:`631`)
- Mentioned in the docs, that custom env configs can be used with the option ``--env-config``. Also adjusted the :file:`env.agent.toml` file. (:gh:`639`)
- Moved the doctype syntax documentation into the configuration concepts section of the User Guide for a more centralized overview. (:gh:`649`)
- Divide the User Guide into separate "Concepts" and "Tasks" sections to provide a clearer distinction between background knowledge and actionable workflows. (:gh:`650`)
- Aligned Portal configuration documentation and XML snippets with the RelaxNG schema (:file:`portal-config.rnc`). Corrected ``xml:id`` usage, updated child element models, documented supported link formats and lifecycle states, and expanded xref deliverable documentation.


Features
--------

- Added ``-U``/``--unresolved`` option to :command:`docbuild config list` to display the configuration with unresolved placeholders for debugging purposes. (:gh:`545`)
- Added virtual translation inheritance for empty locales in the metadata runner. Empty non-English locales now automatically generate synthetic cross-references pointing to the canonical ``en-us`` blueprint deliverables, ensuring all translation targets are included in aggregated JSON manifests. (:gh:`595`)
- Added an optional ``[remote]`` section (``server``, ``path``) to the environment configuration for the remote publish destination. (:gh:`605`)
- Implemented Git file existence checks for translated deliverables in the metadata pipeline. The pipeline now verifies if a localized DC file exists in the repository before processing. If found, it correctly extracts true localized metadata (such as translated titles). If the file is missing, it safely falls back to the English blueprint cross-reference. (:gh:`611`)


Infrastructure
--------------

- Enabled Python 3.15 in the CI. (:gh:`608`)
- The changelog check workflow now posts a comment on pull requests that have no newsfragment in ``changelog.d/``. The comment links to the newsfragment guide. The comment is removed once a fragment is added. (:gh:`632`)
- Added missing "3.15" for :file:`bug-report.yml` issue template. (:gh:`637`)
- Updated agent skills for coding guidelines and pytest: clarified that Python function names should avoid leading underscores, and updated mocking recommendations to prefer the ``@patch.object`` decorator.
- Skip ``release/*`` branches in :file:`check-changelog` workflow.

Code Refactoring
----------------

- Redesigned the metadata processing pipeline to support cross-references (``<xref>``) to other deliverables, docsets, and products. The new three-phase architecture globally partitions build tasks from reference tasks, correctly discovers out-of-scope dependencies, avoids redundant execution, and injects reference metadata dynamically during manifest assembly without causing Git checkout or DAPS execution failures. (:gh:`585`)
- Fixed a Click DeprecationWarning (:gh:`613`)
- Removed the leading underscore from 26 module-level helper functions, making them part of the public API. The affected functions cover cache handling, CLI setup, portal listing, XML reference checks, logging, build and metadata tasks, and the ``merge`` and ``sysdeps`` utilities. This is a pure rename with no behavioral change. (:gh:`615`)


Version 0.25.0
==============

Bug Fixes
---------

- Report ``'defaults'`` instead of ``'unknown'`` when configuration validation fails and no configuration file is used. (:gh:`435`)
- Fix an infinite recursion issue in the migration stylesheet. (:gh:`547`)
- Changed all element identifiers from ``id`` to ``xml:id`` throughout the Portal schema and configuration system. This aligns with XML standards and allows proper namespace handling. Affected elements: ``<product>``, ``<docset>``, ``<deliverable>``, ``<language>``, ``<item>``, and ``<category>``. (:gh:`548`)
- Fixed migration stylesheet to generate valid deliverable IDs for v6→v7 config conversion. Resolved empty ``xml:id`` attributes (XSLT 1.0 syntax error) and ID separator inconsistency that caused ~1940 IDREF validation errors. The stylesheet now generates consistent IDs using dots as separators, matching the portal schema requirements. (:gh:`551`)


Improved Documentation
----------------------

- Standardized and consolidated developer skill documentation for consistency and clarity. (:gh:`561`)
- Restructure the "Configuring Docbuild" section (:gh:`570`)


Features
--------

- Added a centralized Rich theme with semantic styles and configuration support for custom theme overrides in application config. (:gh:`280`)
- Added automatic generation of :file:`llms.txt` and clean Markdown files during the HTML build process to support AI bots. This feature can be configured via the new ``build.build_llmstxt`` and ``paths.llmstxt_dir`` options in :file:`env.toml`. The generator strips navigation and layout elements using a custom parser, converts the core content using ``justhtml``, and safely injects ``<link rel="alternate" type="text/markdown">`` tags into the source HTML headers. (:gh:`365`)
- Added support for remote source and destination paths in rsync utility and build runner. (:gh:`492`)
- Added support for deliverable cross-references (``<deliverable type="xref"><xref .../>``) with recursive target resolution and semantic validation in :command:`docbuild portal validate`. (:gh:`526`)
- Introduced ``PortalConfig`` to separate XML extraction and XPath traversal logic from Pydantic data models. (:gh:`546`)
- Added the :command:`docbuild llms` CLI subcommand to retroactively generate Markdown files and the :file:`llms.txt` index for existing build directories without requiring a full rebuild. (:gh:`552`)
- Inject standard YAML frontmatter metadata into generated Markdown files for LLM/RAG pipelines. (:gh:`556`)
- The :command:`portal list` command now dynamically projects deliverables from the canonical ``en-us`` blueprint into translated locales, marking them with an ``[en-us blueprint]`` indicator. This restores visibility of translated deliverables following the removal of explicit locale XML configurations. (:gh:`558`)
- Added the ``code-style`` skill with guidelines for writing clean, idiomatic Python tailored for the this project. (:gh:`560`)
- Added "docbuild" ASCII art banner when running :command:`docbuild --help`. (:gh:`565`)
- Added support for escaping dots with backslashes in ``-C``/``--set-env`` configuration keys (e.g., ``xslt.html.show\.edit\.link=1``). (:gh:`576`)
- The :command:`tools/migrate-config.sh` script now has a ``--with-link`` flag to create a symbolic link to the :file:`portal-config.rnc` file. (:gh:`581`)


Infrastructure
--------------

- Reorganized the Portal config developer tooling. Renamed and moved the migration wrapper script to :command:`tools/migrate-config.sh` (now expanding a leading ``~`` in ``--dir`` and requiring the Docserv stitchfile argument), and removed the redundant :command:`validate.sh` in favor of ``docbuild portal validate``. Added agent skills for the Portal config schema, config migration, and config validation. (:gh:`542`)
- Fixed the GitHub Actions workflow for checking newsfragment files.
  The workflow now validates that the newsfragment filename matches the current PR number or follows the ``+description`` format for unrelated changes.
  It also dynamically reads valid fragment types from :file:`towncrier.toml` using the standard library :mod:`tomllib` parser, eliminating hard-coded values. (:gh:`563`)
- Refactor CI pipeline to prepare for 3.15. Dropped ``setup-python`` completely in favor of :command:`uv python install`. (:gh:`564`)
- Update check-changelog workflow to validate newsfragment filenames using regex patterns based on towncrier config instead of strict PR numbers. (:gh:`570`)


Code Refactoring
----------------

- Moved the ``title`` attribute in ``<language>`` elements to a ``<title>`` tag for consistency. Affected files are the Portal schema, migration stylesheet, models, and configuration files. (:gh:`519`)
- Rename the directory :file:`tests/models/deliverables` (plural) to :file:`tests/models/deliverable` (singular). (:gh:`553`)
- Adjust content model of ``<locale>`` element for translations. Allow deliverables of all types. (:gh:`559`)


Removed Features
----------------

- Remove ``<internal>`` from the Portal Config schema. References to other products, docsets, or deliverables are added inside the ``<locale>`` element. (:gh:`526`)


Version 0.24.0
==============

Breaking Changes
----------------

- Integrate ``path`` attribute for ``<product>`` tag and expose it to :class:`~docbuild.model.deliverable.view.DeliverableXMLView`. Also rename properties (``productid`` -> ``product_id``, ``docsetid`` -> ``docset_path``, ``docsetrealid`` -> ``docset_id``). (:gh:`525`)


Bug Fixes
---------

- Fix a grouping problem in the migration stylesheet. For Cloudnative, no translations were added. (:gh:`503`)
- The :class:`~docbuild.models.language.LanguageCode` model now accepts language codes with uppercase letters, like 'zh-CN'. (:gh:`504`)
- Change the default set of languages. Previously, only English was enabled. Now, the it contains the full list of supported languages. (:gh:`507`)
- Add prebuilt descriptions into result JSON file (:gh:`523`)


Features
--------

- Automatically generates :file:`homepage.json` from the Portal XML configuration during the :command:`docbuild metadata` command, storing it directly into the JSON cache directory for frontend template consumption. (:gh:`141`)
- Implement dependency-aware caching for DAPS metadata extraction. ``docbuild metadata`` now caches file dependencies and environment configurations, significantly speeding up subsequent runs by skipping unnecessary DAPS executions for unchanged deliverables. (:gh:`447`)
- Added the ``docbuild cache`` command group with ``dir``, ``list``, and ``prune`` subcommands to easily inspect and manage the metadata caching system. (:gh:`485`)
- Added support for extracting metadata from prebuilt Antora deliverables via fast JSON-LD parsing. (:gh:`491`)
- The ``<git>`` element in portal configuration is now optional, which accommodates projects like SUMA/MLM and Cloud Native that do not require source Git repositories for their documentation builds. (:gh:`496`)


Infrastructure
--------------

- Suppress :exc:`DeprecationWarning` of :func:`asyncio.iscoroutinefunction` in :mod:`aiostream`. (:gh:`498`)
- Implemented a unique agentic workflow (:gh:`501`)
- Added shell script that syncs CN HTML files from Docserv into a local prebuilt directory (useful for calling metadata and checking if all HTML files are available). (:gh:`516`)
- Improved `Dependabot` configuration to use ``uv`` and ignore patch releases for version updates. This does not affect security updates. (:gh:`537`)
- Removed :exc:`DeprecationWarning` caused by :func:`asyncio.iscoroutinefunction` in :mod:`aiostream`.
  Upstream fixed it (related to :gh:`498`). (:gh:`543`)


Code Refactoring
----------------

- Refactored the environment configuration to have a single source of truth for default values. The :data:`~docbuild.cli.defaults.DEFAULT_ENV_CONFIG` dictionary is now generated directly from the Pydantic models. (:gh:`506`)
- Allows to pass another :class:`~docbuild.models.repo.Repo` object besides ``str`` in the initializer.
  Initializing from an existing Repo reuses its normalized values without reparsing. If that Repo has no branch, ``default_branch`` can be used to select the branch for its tree URL; an existing branch always takes precedence. (:gh:`521`)
- Renamed ``ServerRole`` to ``EnvRole`` to better reflect its purpose. (:gh:`522`)


Version 0.23.0
==============

Breaking Changes
----------------

- Refactored the environment configuration to remove obsolete server terminology. The ``[server]`` section has been removed (along with unused ``host`` and ``port`` keys), and its remaining keys were moved to a new ``[general]`` section. Additionally, ``[xslt-params]`` was restructured into ``[xslt.common]``, ``[xslt.html]``, and ``[xslt.pdf]`` to allow target-specific parameter configurations. (:gh:`370`)


Bug Fixes
---------

- Several fixes to the :command:`docbuild metadata` manifest generation :gh:`467`:

  * Fix incorrect serialization of `isGated` in the manifest. The key is now correctly serialized as `isGated` instead of `isGate`.
  * The `acronym` in the manifest is now correctly read from the `productid` attribute of the product. (:gh:`468`)
  * The order of deliverables in the generated JSON now correctly follows the order in the Portal XML file. (:gh:`470`)
  * The `default` flag for translated documents is now correctly set to `false`. (:gh:`472`)
  * The :command:`docbuild metadata` manifest now only includes referenced categories by default. A new ``full_categories`` argument in the ``process`` function allows including all categories. (:gh:`477`)
  * Fixed missing text in field ``description`` of the generated JSON. Additionally, removed XML XInclude namespaces and excessive whitespaces in JSON. (:gh:`478`)

- Fixed the placeholder-resolution tests for the environment configuration, which previously mocked the wrong module and did not exercise the mocked code path. The mock now targets the ``docbuild.models.config.env`` module so the tests fail when placeholder resolution breaks. Additionally, removed obsolete and duplicate test files and dead fixtures, and parametrized repeated check validation tests to reduce maintenance overhead. (:gh:`430`)
- The ``--set-env`` option now correctly parses keys with dots when they are quoted (e.g., ``'key.with.dots'``) or bracketed (e.g., ``[key.with.dots]``). It also correctly interprets boolean and numeric values. (:gh:`444`)
- Adjusted invalid :class:`~docbuild.models.product.Product` error messages during doctype parsing to list allowed product acronyms (for example ``sle-ha`` and ``sles``) instead of full product names. (:gh:`449`)
- Fixed :func:`~docbuild.tasks.metadata.manifest.store_productdocset_json` not writing any product/docset JSON file when the doctype contained a docset wildcard (for example ``appliance/*/*``). Doctypes are now resolved with :meth:`~docbuild.models.doctype.Doctype.iter_doctypes` before the cached metadata files are collected. (:gh:`455`)
- Correctly handle ``<subdir>`` in translated ``<deliverable type="ref">`` elements, which fixes a regression causing ``list index out of range`` errors for certain translated documents. (:gh:`469`)


Improved Documentation
----------------------

- Amended the documentation about doctype syntax and the class
  :class:`~docbuild.models.doctype.Doctype` to stay consistent. Also
  added some more examples and the fallback default value to English. (:gh:`453`)
- Fixed ``--outputdir`` parameter in the example stylesheet command to point to the correct directory for the new Portal configuration files. Add also a new section to validate the config file with :command:`jing`. (:gh:`471`)


Features
--------

- Implemented the core ``docbuild build`` CLI command with an asynchronous pipeline to concurrently execute ``daps html`` and ``daps pdf`` builds. Added the ``--skip-repo-update`` CLI flag to bypass repository fetching during local testing. (:gh:`12`)
- Added ``--validate`` flag to ``config list`` and disabled validation by default for easier debugging. (:gh:`384`)
- Add a global command-line option ``-C`` / ``--set-env`` to override specific environment configuration values using key=value syntax with dot notation (e.g., ``-C server.host=127.0.0.1``). (:gh:`410`)
- Added more test cases for the Portal Config schema. (:gh:`419`)
- Add :meth:`~docbuild.models.doctype.Doctype.iter_doctypes` to iterate over all docset and language combinations. This is the Cartesian product of ``docset`` and ``langs``. (:gh:`428`)
- Added an async :command:`rsync` utility function and ``RsyncOptions`` dataclass for flexible directory synchronization, and registered :command:`rsync` as a validated system dependency. (:gh:`452`)
- Integrated ``rsync`` into the ``docbuild build`` subcommand to automatically synchronize successful build artifacts to their final target directories. (:gh:`462`)
- Improved logging by replacing generic asyncio task names (e.g., ``Task-1``) with meaningful, hierarchical names (e.g., ``build:metadata:sles/15-SP6@supported/en-us``). This provides better traceability in debug logs. (:gh:`475`)


Infrastructure
--------------

- Added dedicated :file:`pyrefly.toml` and :file:`pyrightconfig.json` configuration files in preparation for type checking with Pyrefly and Pyright.
  Both checkers now cover the ``src/`` directory only and target Python 3.12;
  tests are intentionally excluded. (:gh:`436`)
- Switched from weekly to monthly Dependabot version updates (:gh:`445`)
- Several dependency updates:

  * `Update ruff requirement from >=0.16.4 to >=0.16.5 <https://github.com/openSUSE/docbuild/pull/488>`_
  * `Update pydata-sphinx-theme requirement <https://github.com/openSUSE/docbuild/pull/486>`_
  * `Update sphinx-autodoc-typehints requirement <https://github.com/openSUSE/docbuild/pull/487>`_
  * `Update sphinx-autoapi requirement <https://github.com/openSUSE/docbuild/pull/466>`_
  * `Update ruff requirement from >=0.16.3 to >=0.16.4 <https://github.com/openSUSE/docbuild/pull/465>`_
  * `Update ruff requirement from >=0.16.2 to >=0.16.3 <https://github.com/openSUSE/docbuild/pull/459>`_
  * `Update setuptools requirement from >=83 to >=84.0.0 <https://github.com/openSUSE/docbuild/pull/441>`_
  * `Update sphinx-autodoc-typehints requirement <https://github.com/openSUSE/docbuild/pull/439>`_
  * `Update ruff requirement from >=0.16.1 to >=0.16.2 <https://github.com/openSUSE/docbuild/pull/438>`_
  * `Update ipython requirement from >=9.15.0 to >=9.16.1 <https://github.com/openSUSE/docbuild/pull/421>`_
  * `Update ruff requirement from >=0.16.0 to >=0.16.1 <https://github.com/openSUSE/docbuild/pull/420>`_


Code Refactoring
----------------

- Refactored the internal async task orchestration in the metadata extraction pipeline to use ``aiostream``. This replaces manual task tracking and semaphore logic with a clean, Unix-pipe-style concurrency model, laying the groundwork for robust build pipelines and dependency caching. (:gh:`325`)
- Refactor :class:`~docbuild.models.product.Product` to use `acronym` as the primary identifier instead of `value`. Switch from a dynamic class to a static enum class due to problems with dynamic class generation and type-checking. This change improves type safety and simplifies the codebase. (:gh:`427`)
- Consolidate XPath logic in :class:`~docbuild.models.doctype.Doctype` by introducing :meth:`~docbuild.models.doctype.Doctype.lifecycle_xpath_segment` and :meth:`~docbuild.models.doctype.Doctype.locale_xpath_segment` helper methods, refactoring :meth:`~docbuild.models.doctype.Doctype.xpath` to use them, and adding an optional ``absolute`` argument.

  Refactor :meth:`~docbuild.config.xml.list.list_all_deliverables` to delegate XPath construction to :meth:`~docbuild.models.doctype.Doctype.xpath` instead of building expressions manually. (:gh:`431`)
- Refactored the `EnsureWritableDirectory` type to a more modern and Pythonic `Annotated` Pydantic type. This improves type hinting and developer experience by making validated paths behave as native `pathlib.Path` objects, removing the need for widespread casting. (:gh:`461`)
- Fixed PDF filename generation to use correct country-specific suffixes for languages like Brazilian Portuguese (`pt-br`) and Chinese (`zh_cn`). (:gh:`467`)
- Removed auto-generated Sphinx autoapi files from version control. (:gh:`494`)



Version 0.22.0
==============

Bug Fixes
---------

- Correct :command:`docbuild portal list` to fix "unnamed-deliverable" output for translated deliverables. The deliverable ID is now correctly retrieved from the English locale node when the current node is a reference deliverable. (:gh:`400`)
- Implement formerly empty ``archives`` key in :class:`~docbuild.models.manifest.Manifest`. (:gh:`414`)
- Fix handling of option ``--skip-repo-update``.
  Previously, this flag was ignored and repos were always updated. (:gh:`415`)
- Fix description logic in output JSON and how global and local descriptions are merged. (:gh:`416`)


Features
--------

- Added a ``docbuild doctor`` command to check for system-level dependencies (like ``daps``, ``jing``, ``xmllint``) and a fail-fast decorator to prevent execution of commands when required tools are missing. (:gh:`234`)
- Implement :command:`docbuild metadata`. (:gh:`268`)
- Refactored the ``check files`` command to separate CLI argument parsing from core business logic, introducing a new ``docbuild.tasks`` module as a Proof of Concept for CLI layer decoupling. (:gh:`307`)
- Add a ``--flat`` option to ``docbuild portal list`` to display the output as a flat, non-hierarchical list. (:gh:`382`)
- Added ``suse-telco`` and ``suse-ai-factory`` for converting old Docserv config into new Portal config.
  Amended start rule with ``<desc>`` element in RNC Portal schema. (:gh:`416`)


Infrastructure
--------------

- Bumped GitHub Action ``astral-sh/setup-uv`` from 8.2.0 to 8.3.2. (:gh:`376`)
- Added ``skip-chanagelog`` label for Dependabot pull requests. (:gh:`395`)
- Minor fix in the GitHub issue template and mentions user stories (:gh:`412`)
- Change dependency group ``devel`` to ``dev`` to simplify calling :command:`uv`. (:gh:`413`)
- Several dependency updates:

  * `Update pydata-sphinx-theme requirement <https://github.com/openSUSE/docbuild/pull/373>`_
  * `Update ipython requirement from >=9.14.0 to >=9.15.0 <https://github.com/openSUSE/docbuild/pull/374>`_
  * `Update ruff requirement from >=0.15.20 to >=0.15.21 <https://github.com/openSUSE/docbuild/pull/375>`_
  * `Update pytest requirement from >=9.0.3 to >=9.1.1 <https://github.com/openSUSE/docbuild/pull/377>`_
  * `Update sphinxcontrib-mermaid requirement <https://github.com/openSUSE/docbuild/pull/379>`_
  * `Bump astral-sh/ruff-action from 4.0.0 to 4.1.0 <https://github.com/openSUSE/docbuild/pull/380>`_
  * `Bump github/codeql-action from 4.36.2 to 4.37.0 <https://github.com/openSUSE/docbuild/pull/381>`_
  * `Update tomlkit requirement from >=0.15.0 to >=0.15.1 <https://github.com/openSUSE/docbuild/pull/387>`_
  * `Bump actions/setup-python from 6 to 6.3.0 <https://github.com/openSUSE/docbuild/pull/388>`_
  * `Update sphinxcontrib-mermaid requirement <https://github.com/openSUSE/docbuild/pull/389>`_
  * `Update ruff requirement from >=0.15.21 to >=0.15.22 <https://github.com/openSUSE/docbuild/pull/390>`_
  * `Update platformdirs requirement from >=4.10.0 to >=4.11.0 <https://github.com/openSUSE/docbuild/pull/391>`_
  * `Update setuptools-scm requirement <https://github.com/openSUSE/docbuild/pull/392>`_
  * `Bump github/codeql-action from 4.37.0 to 4.37.1 <https://github.com/openSUSE/docbuild/pull/393>`_
  * `Bump softprops/action-gh-release from 3.0.1 to 3.0.2 <https://github.com/openSUSE/docbuild/pull/394>`_
  * `Update sphinx-autodoc-typehints requirement <https://github.com/openSUSE/docbuild/pull/396>`_
  * `Update semver requirement from >=3.0.0 to >=3.0.4 <https://github.com/openSUSE/docbuild/pull/397>`_
  * `Update ruff requirement from >=0.15.22 to >=0.16.0 <https://github.com/openSUSE/docbuild/pull/404>`_
  * `Bump astral-sh/setup-uv from 8.3.2 to 9.0.0 <https://github.com/openSUSE/docbuild/pull/405>`_
  * `Bump actions/setup-python from 6.3.0 to 7.0.0 <https://github.com/openSUSE/docbuild/pull/406>`_
  * `Bump github/codeql-action from 4.37.1 to 4.37.3 <https://github.com/openSUSE/docbuild/pull/407>`_


Security
--------

- Updated setuptools to >=83 to resolve security vulnerability in :file:`pyproject.toml` and :file:`uv.lock`. (:gh:`403`)


Version 0.21.0
==============

Bug Fixes
---------

- Added dynamic validation to the :command:`portal list` command to provide helpful error messages with available allowed values when an invalid docset is provided. (:gh:`303`)
- Fixed an issue where overriding list values (such as ``languages``) in the environment configuration appended to the default list instead of cleanly replacing it. (:gh:`368`)


Improved Documentation
----------------------

- Added a short project description to the landing page. (:gh:`320`)
- Differentiated shell commands from their output across all shell code-blocks. (:gh:`349`)
- Described uv installation for (open)SUSE distros and link to uv docs for other operating systems. (:gh:`354`)



Features
--------

- Updated default environment and cache paths to conform to the XDG Base Directory Specification using the ``platformdirs`` library. (:gh:`248`)
- Added foundational AI agent skill files under ``.agents/skills/`` (with a symlink at ``.github/skills/``) and updated the primary agent instructions to standardize AI interactions with repository workflows. (:gh:`266`)
- Enhanced the ``portal list`` command with new optional flags (``--trans``, ``--formats``, ``--categories``, and ``--repo``) to display extended deliverable metadata directly in the output tree. (:gh:`302`)
- Enabled Git-style deep merging for App and Env configurations, allowing users to define partial config files that inherit gracefully from global defaults. (:gh:`321`)


Infrastructure
--------------

- Added a step in the GitHub Pages CI workflow to dynamically build the changelog using Towncrier, ensuring the ``latest`` documentation page reflects the most recent unreleased entries. (:gh:`323`)
- When Dependabot creates a PR, the ``check-changelog`` workflow checks for a newsfragment file.
  As Dependabot never creates one, we need to skip this check with adding the ``skip-changelog``. (:gh:`344`)
- Fixed failures of the Towncrier step in the GitHub Pages CI. (:gh:`367`)
- Several dependency updates:

  * `Bump actions/checkout from 6 to 7 <https://github.com/openSUSE/docbuild/pull/351>`_
  * `Bump astral-sh/setup-uv from 7 to 8.1.0 <https://github.com/openSUSE/docbuild/pull/341>`_
  * `Bump peaceiris/actions-gh-pages from 4 to 4.1.0 <https://github.com/openSUSE/docbuild/pull/333>`_
  * `Update sphinx-autodoc-typehints requirement from >=3.10.3 to >=3.10.5 <https://github.com/openSUSE/docbuild/pull/338>`_
  * `Update ipython requirement from >=9.13.0 to >=9.14.0 <https://github.com/openSUSE/docbuild/pull/337>`_
  * `Update ruff requirement from >=0.15.14 to >=0.15.15 <https://github.com/openSUSE/docbuild/pull/336>`_
  * `Update pyright requirement from >=1.1.409 to >=1.1.410 <https://github.com/openSUSE/docbuild/pull/335>`_
  * `Update platformdirs requirement from >=4.0.0 to >=4.10.0 <https://github.com/openSUSE/docbuild/pull/334>`_
  * `Bump github/codeql-action from 4.35.5 to 4.36.2 <https://github.com/openSUSE/docbuild/pull/347>`_
  * `Update setuptools requirement from >=82.0.1 to >=83.0.0 <https://github.com/openSUSE/docbuild/pull/362>`_
  * `Update click requirement from >=8.4.1 to >=8.4.2 <https://github.com/openSUSE/docbuild/pull/358>`_
  * `Bump astral-sh/setup-uv from 8.1.0 to 8.2.0 <https://github.com/openSUSE/docbuild/pull/357>`_
  * `Update setuptools-scm requirement from >=10.0.5 to >=10.2.0 <https://github.com/openSUSE/docbuild/pull/363>`_
  * `Update ruff requirement from >=0.15.15 to >=0.15.20 <https://github.com/openSUSE/docbuild/pull/361>`_
  * `Bump astral-sh/ruff-action from 3 to 4.0.0 <https://github.com/openSUSE/docbuild/pull/356>`_
  * `Bump soupsieve from 2.8.3 to 2.8.4 <https://github.com/openSUSE/docbuild/pull/366>`_
  * `Update pyright requirement from >=1.1.410 to >=1.1.411 <https://github.com/openSUSE/docbuild/pull/360>`_


Code Refactoring
----------------

- The project's directory structure was refactored to align with XDG standards using ``platformdirs``, centralizing path definitions and introducing new, more flexible configuration options for cache, runtime, and lock directories. (:gh:`369`)


Version 0.20.0
==============

Bug Fixes
---------

- Fixed a validation bug in ``LanguageCode`` by automatically stripping leading and trailing whitespaces from input strings. (:gh:`259`)


Improved Documentation
----------------------

- Added new section about "Mainting GitHub Actions" (:gh:`300`)
- The documentation index page now shows the current release (via ``setuptools-scm``) and build date on the title page. (:gh:`306`)


Features
--------

- Added a new ``portal list`` subcommand to provide a compact tree overview of products, docsets, and deliverables from the Portal schema. (:gh:`252`)
- Refactored ``LanguageCode`` to automatically strip leading and trailing whitespaces and auto-complete partial language codes (for example, resolving `en` to `en-us`). (:gh:`309`)
- Added a GitHub Actions CI workflow to automatically enforce the presence of changelog fragments in Pull Requests. (:gh:`322`)


Infrastructure
--------------

- Used ``--no-sync`` for custom alias. (:gh:`301`)
- Added "security" as newsfragment option (:gh:`310`)
- Several dependency updates:

  * `Bump github/codeql-action from 4.35.4 to 4.35.5 <https://github.com/openSUSE/docbuild/pull/316>`_
  * `Update sphinx-autodoc-typehints requirement from >=3.10.2 to >=3.10.3 <https://github.com/openSUSE/docbuild/pull/315>`_
  * `Update click requirement from >=8.4.0 to >=8.4.1 <https://github.com/openSUSE/docbuild/pull/314>`_
  * `Update ruff requirement from >=0.15.13 to >=0.15.14 <https://github.com/openSUSE/docbuild/pull/313>`_
  * `Update pydata-sphinx-theme requirement from >=0.17.1 to >=0.18.0 <https://github.com/openSUSE/docbuild/pull/312>`_
  * `Update pytest-asyncio requirement from >=1.3.0 to >=1.4.0 <https://github.com/openSUSE/docbuild/pull/311>`_


Security
--------

- Removed the default dependency cooldown from ``uv.toml`` so CI and Dependabot now rely on the committed ``uv.lock`` file, while cooldown-based updates remain available via ``UV_EXCLUDE_NEWER``. (:gh:`305`)
- Upgraded ``idna`` from 3.13 to 3.16 to fix a security vulnerability. (:gh:`308`)


Version 0.19.0
==============

Improved Documentation
----------------------

- Added a new topic into the Developer Guide about how to migrate the
  old Docserv config (version 6) into new Portal config (version 7). (:gh:`250`)
- Improved howto topic and make separate files. Add procedures for common tasks. (:gh:`283`)


Features
--------

- Updated models to align with Portal schema (:gh:`222`)
- Added an in-tree PEP 517 build backend to automatically compile the Portal Schema from  RELAX NG Compact (``.rnc``) into XML (``.rng``) format during the build process, ensuring both formats are available in the distributed package. (:gh:`232`)
- Added :command:`portal validate` subcommand. (:gh:`254`)
- Added convenience wrapper scripts for Portal validation and migration from old Docserv config. (:gh:`256`)


Infrastructure
--------------

- Added a data-driven test suite for the Portal XML Schema using Jing.
  Includes valid and invalid test cases to ensure schema integrity and XInclude support. (:gh:`258`)
- Switched order in GH issue template (bug report) (:gh:`260`)
- Portal Config: Correct ``<git>`` tag inside ``<dc>`` (:gh:`267`)
- Portal Config: Correct content model of ``<dc>``.
  The previous content model enforced a ``<git>`` element.
  A "lonely" ``<subdir>`` wasn't possible. This is fixed now. (:gh:`269`)
- GHA: Provide :command:`jing` custom wrapper for MacOS to resolve XInclude elements (:gh:`278`)
- Implemented multi-version doc switcher (:gh:`282`)
- Introduced a dependency cooldown  to mitigate supply-chain attacks (:gh:`286`)



Version 0.18.0
==============

Bug Fixes
---------

- Fixed the ``config`` subcommand to prevent crashes when displaying help (``-h/--help``) with an invalid configuration file. The ``app`` and ``env`` subcommands have been unified into ``config list`` and ``config validate`` for a more streamlined user experience. (:gh:`112`)
- Improved error handling for configuration loading. Malformed TOML files now trigger a formatted diagnostic message with line and column details instead of a Python traceback. (:gh:`175`)
- Added strict syntax validation for configuration placeholders. The application will now explicitly report an error and halt when encountering malformed placeholders (e.g., missing or incorrectly ordered curly braces like ``{server.name``) instead of silently leaving them unresolved. (:gh:`233`)


Improved Documentation
----------------------

- Described the new portal schema from the perspective of a user trying to add
  or change the config.
  Additionally, rework on the glossary page to improve the layout and readability of terms and definitions. (:gh:`238`)
- Improved usability and readability of docs by adding
  homepage navigation cards using Sphinx Design extension. (:gh:`247`)


Infrastructure
--------------

- Several dependency updates:

  * `Update pytest-cov requirement from >=6.1.1 to >=7.1.0 <https://github.com/openSUSE/docbuild/pull/244>`_
  * `Update sphinx-autodoc-typehints requirement from >=3.2.0 to >=3.10.2 <https://github.com/openSUSE/docbuild/pull/243>`_
  * `Update sphobjinv requirement from >=2.3.1.3 to >=2.4 <https://github.com/openSUSE/docbuild/pull/242>`_
  * `Update sphinx requirement from >=8.2.3 to >=9.1.0 <https://github.com/openSUSE/docbuild/pull/241>`_
  * `Update pydata-sphinx-theme requirement from >=0.16.1 to >=0.17.1 <https://github.com/openSUSE/docbuild/pull/240>`_
  * `Update sphinx-autoapi requirement from >=3.6.0 to >=3.8.0 <https://github.com/openSUSE/docbuild/pull/229>`_
  * `Update towncrier requirement from >=24.8.0 to >=25.8.0 <https://github.com/openSUSE/docbuild/pull/228>`_
  * `Update pydantic requirement from >=2.11.4 to >=2.13.3 <https://github.com/openSUSE/docbuild/pull/227>`_
  * `Update tomlkit requirement from >=0.13.2 to >=0.14.0 <https://github.com/openSUSE/docbuild/pull/226>`_
  * `Update rich requirement from >=14.0.0 to >=15.0.0 <https://github.com/openSUSE/docbuild/pull/225>`_
  * `Bump softprops/action-gh-release from 2 to 2.6.2 <https://github.com/openSUSE/docbuild/pull/219>`_
  * `Update pyright requirement from >=1.1.401 to >=1.1.408 <https://github.com/openSUSE/docbuild/pull/218>`_
  * `Update setuptools requirement from >=77 to >=82.0.1 <https://github.com/openSUSE/docbuild/pull/217>`_
  * `Update ruff requirement from >=0.11.12 to >=0.15.10 <https://github.com/openSUSE/docbuild/pull/216>`_
  * `Update pytest-asyncio requirement from >=1.0.0 to >=1.3.0 <https://github.com/openSUSE/docbuild/pull/215>`_
  * `Update docformatter requirement from >=1.7.5 to >=1.7.7 <https://github.com/openSUSE/docbuild/pull/214>`_


Code Refactoring
----------------

- Refactored product schema (:pr:`197`)

  These changes reflect broad architectural shifts and naming conventions
  throughout the entire configuration system.

  * **Rebranding**: The naming convention has shifted from Docserv to Portal.
    This is reflected in namespace changes and element renaming
    (e.g., ``<product>`` is now part of a portal root).

  * **Documentation-First Design**: The schema now heavily utilizes ``db:refname``
    and ``db:refpurpose`` annotations for almost every element and attribute.
    This allows for automated generation of human-readable documentation directly
    from the RNC file.

  * **Enhanced Modularity**: The schema now explicitly supports splitting large
    configuration files into smaller, more manageable parts. By utilizing
    inclusion mechanisms, you can maintain different sections of the portal
    (like ``<categories>`` or specific products) in separate files, leading to
    a cleaner and more maintainable structure.

  * **Implicit Language Logic**: Master/source language identification
    has shifted from a boolean attribute (``@default``) to a value-based system.
    The schema now assumes ``en-us`` is the source locale for products and deliverables.

  * **Migration Tooling**: To facilitate the transition, an XSLT migration
    stylesheet is available. This tool automates the conversion of version
    6.0 configuration files to the 7.0 format, handling the renaming of
    elements, restructuring of attributes, and the removal of deprecated metadata. (:gh:`187`)


Version 0.17.0
==============

Improved Documentation
----------------------

- Described some missing features:

  * Document the command :command:`docbuild check files` in the new seciton
    "Checking your Environment"
  * Add Pydantic definition into glossary
  * Adjusted "Configuring the Tool" section and included placeholders
    (static & dynamic), key naming conventions, and more. (:gh:`173`)
- Streamlined CLI subcommands by removing redundant environment configuration
  checks and implementing strict typing with EnvConfig models.
  Updated :class:`~docbuild.utils.git.ManagedGitRepo` to support both string
  and :class:`~docbuild.models.repo.Repo` model initialization. (:gh:`181`)


Features
--------

- Added serialization of missing :class:`~docserv.models.deliverable.Description`. (:gh:`155`)
- Added a rich-formatted Pydantic validation error reporter for the CLI, providing field descriptions, expected values, and documentation links. (:gh:`158`)
- Implemented manifest parity with legacy JSON portal configuration, including support for nested product metadata collection, full locale (BCP 47) support, and a new manifest audit utility for structural verification. (:gh:`183`)
- Introduced the ``max_workers`` configuration key in the application config. This allows users to define concurrency limits using integers or hardware-aware keywords such as ``all``, ``half``, or ``all2``. (:gh:`189`)
- Added a global CLI option ``-j``/``--workers`` to manage concurrency. This option overrides the configuration file and supports both explicit integer values and dynamic keywords (``all``, ``half``, ``all2``). (:gh:`190`)
- Added a producer/consumer model implementation. (:gh:`191`)
- Enhanced metadata pipeline resilience by implementing default values for missing legacy fields and added a comprehensive suite of catalog-wide audit tools. (:gh:`192`)


Infrastructure
--------------

- Integrated GitHub CodeQL for automated security scanning and data-flow analysis of Python source code. (:gh:`164`)
- Improve test coverage for :file:`git.py`, :file:`env.py`, and
  :file:`lifecycle.py`. Raises coverage report by 1%. (:gh:`168`)
- Added a project security policy (SECURITY.md) to define a coordinated disclosure process for reporting vulnerabilities. (:gh:`179`)
- Print more information from the setup-uv step. (:gh:`186`)
- In the bug reporting template, remove "Windows" and add "Generic". (:gh:`196`)
- Added :file:`AGENTS.md` for guiding coding agents. (:gh:`203`)
- Switched the Ubuntu CI toolchain to use the modernized ``doc-container`` hosted on GitHub Container Registry (GHCR), providing Python 3.12 support and improved build reliability. (:gh:`205`)


Code Refactoring
----------------

- The implementation of :func:`~docbuild.config.app.deep_merge` has been
  fixed to properly handle deep copies of lists, tuples, and sets.
  Refactored to be more robust and handle a wider variety of data types
  (including lists, tuples, and sets) correctly during the merging process. (:gh:`202`)


Version 0.16.0
==============

Breaking Changes
----------------

- Standardized environment configuration keys in ``env.toml``.
  All temporary paths now use the ``tmp_`` prefix (for example, ``tmp_repo_dir`` instead of ``temp_repo_dir``).
  All directory-related keys now consistently use the ``_dir`` suffix, and previous ``_path`` aliases have been removed. (:gh:`102`)


Improved Documentation
----------------------

- Added a comprehensive technical reference for environment configuration keys and a User Guide section for the ``docbuild config env`` subcommand. (:gh:`110`)
- Updated the documentation copyright year and manifest timestamps, and added Sushant Gaurav in authors list. (:gh:`159`)


Features
--------

- Added :command:`check files` subcommand to verify that all DC files defined in XML configurations exist in their respective remote repositories. The implementation includes an optimization to group checks by repository, significantly reducing Git network overhead. (:gh:`78`)
- Implemented a "smart" ``ServerRole`` enum that accepts case-insensitive or abbreviated aliases like ``p``, ``prod``, or ``PRODUCTION``. The new value ``devel`` is an alias for ``testing``.
  Refactor CLI error handling to display Pydantic validation failures in a clean, structured format. (:gh:`113`)


Infrastructure
--------------

- Enabled Python 3.14 for GitHub Action (:gh:`131`)
- Enabled GitHub Action for Dependabot config validation. (:gh:`144`)
- Fix permission issue in forks for coverage comment. (:gh:`148`)


Code Refactoring
----------------

- Refactored environment configuration to separate static path placeholders from runtime dynamic placeholders. This prevents invalid directory creation during configuration validation. (:gh:`108`)
- Refactored JSON structure for robust metadata handling in :func:`~docserv.cli.cmd_metadata.metaprocess.store_productdocset_json`. Introduce Pydantic :class:`~docbuild.models.manifest.Manifest` model to encapsulate document metadata, enhancing validation and serialization. (:gh:`140`)
- Refactored how Git repository URLs are parsed and handled.
  Previously, multiple regular expressions were used to identify different
  URL formats (like HTTPS, SSH, plain, and abbreviated notations).
  These have now been consolidated into a single, more robust regular expression.

  Additionally, the :class:`~docbuild.models.repo.Repo` class was
  enhanced with new attributes (:attr:`~docbuild.models.repo.Repo.branch`,
  :attr:`~docbuild.models.repo.Repo.origin`,
  :attr:`~docbuild.models.repo.Repo.treeurl`) to better manage repository details. (:gh:`167`)


Version 0.15.0
==============

Bug Fixes
---------

- Provide a project-defined Git config to prevent issues with user Git config. (:gh:`118`)


Improved Documentation
----------------------

- Fix documentation issues due to renaming of classes with underscores. (:gh:`137`)


Features
--------

- Introduces the new :command:`docbuild metadata` to automate the process of generating and caching documentation metadata. (:gh:`106`)


Infrastructure
--------------

- Add ``pytest_report_header`` from pytest to print additional information
  in the header. (:gh:`123`)
- Add a new GitHub Action for code formatting issues using Ruff. (:gh:`127`)
- Add coverage for GitHub Action CI workflow. Whenever a pull request is made, the CI will add a coverage report comment. If there are new commits, the comment will be updated. (:gh:`128`)
- Colorize the coverage report in the GitHub Actions comment based on a threshold. (:gh:`130`)
- Reformat the source code with Ruff. Removed unused imports and variables, fix docstrings, and use double quotes in strings. (:gh:`135`)


Code Refactoring
----------------

- Refactor the ``run_command`` and ``run_git_command`` to return :class:`~subprocess.CompletedProcess`
  instead of tuples. This makes the two commands more consistent. (:gh:`121`)
- Improve several tests to improve coverage, readability, reduce dependency to private functions or attributes, and refactor for better modularity. (:gh:`124`)
- In function :func:`validate_rng`, use ``CompletedProcess``  as return object.
  Replace tuple with CompletedProcess. This is used in other functions too and this change makes it consistent with other. (:gh:`125`)
- Reduce complexity of :func:`~docbuild.cli.cmd_validate.process.process_file`. Split into smaller functions. (:gh:`135`)


Version 0.14.0
==============

Bug Fixes
---------

- Fixes incorrect jing command arguments in validate_rng function. (:gh:`80`)
- Fixed a bug where `INFO` and `DEBUG` level logs were not written to the log file. The logging system is now non-blocking and fully configurable via `pyproject.toml`. (:gh:`83`)
- Fix regression in lock files (:gh:`93`)
- GHA: Test for different Python versions (3.12 and 3.13) (:gh:`94`)
- The application now features comprehensive validation for the Environment Configuration (`env.toml`) using Pydantic. This ensures all configuration files strictly adhere to the required schema, enforcing correct data types for fields (for example, paths, URLs, network addresses) and immediately catching errors like missing keys or incorrect values. This change stabilizes the configuration loading process and eliminates runtime errors caused by misconfigured environments. (:gh:`101`)
- Fix case sensitivity in :class:`~docbuild.models.repo.Repo` handling.

  Previously, the model treated URLs with different casing (e.g., ``github.com``
  vs ``GitHub.com``) as unequal. This commit normalizes URLs to ensure that
  casing differences do not result in duplicate or distinct records for the
  same repository. (:gh:`107`)


Improved Documentation
----------------------

- Explain project overview of files and directories (:gh:`74`)
- Add new examples to improves the documentation for the docbuild build command. (:gh:`81`)


Features
--------

- Display current Python version when calling :command:`docbuild --version` (:gh:`70`)
- Support additional RNG validation with lxml. This provides an alternative when jing is not available or preferred. (:gh:`79`)
- Implemented concurrency control to prevent multiple `docbuild` instances from running simultaneously using the same environment configuration file. (:gh:`89`)
- Implemented strict Pydantic validation for the Application Configuration (AppConfig), including a precise, nested schema for all logging parameters (formatters, handlers, loggers). This prevents runtime errors due to configuration typos and ensures data integrity at startup. (:gh:`91`)
- Centralize Git and shell operations for better code reuse across modules (:gh:`99`)


Infrastructure
--------------

- Added macOS to the test CI workflow. (:gh:`76`)
- Added a check to the release workflow to ensure the branch version matches the code's __version__ string. (:gh:`86`)
- Aligned the 'uv' setup in the CI workflow for macOS and Ubuntu to ensure consistent and reliable dependency management across platforms. This resolves a 'docker: command not found' error on the macOS runner. (:gh:`87`)


Code Refactoring
----------------

- Refactor :class:`~docbuild.models.lifecycle.LifecycleFlag`.
  Dynamically created class didn't work well with VSCode and
  attribute access. (:gh:`53`)
- Rename cli command test directories to make it consistent with the
  :file:`src/docbuild/cli` directory. (:gh:`73`)
- Refactored the :class:`~docbuild.models.language.LanguageCode` model to be more idiomatic to Pydantic by removing a custom ``__init__`` initializer and using a :meth:`~docbuild.models.language.LanguageCode.model_validator` method for string parsing. (:gh:`85`)


Version 0.13.0
==============

Improved Documentation
----------------------

- Add instructions how to install VSCode editor (:gh:`56`)
- Clarify some steps when creating a release. (:gh:`59`)
- Improve documentation clarity and usability:

  * Update external links for ``uv``, ``towncrier``, ``reStructuredText``,
    Sphinx, ``jing``, and RNC schema to official resources.
  * Remove ``$`` prefixes from shell command examples for easier copy-pasting.
  * Add a brief explanation for the ``--frozen`` flag usage with :command:`uv sync`.
  * Enhance descriptions and links in the "External tools" section. (:gh:`62`)
- Add new glossary terms (:gh:`68`)
- Add new topic about creating pull requests (:gh:`71`)


Infrastructure
--------------

- Use openSUSE image for GH Action (:gh:`65`)
- Fix docker build/push with lowercase GH repo (:gh:`66`)


Code Refactoring
----------------

- Rename ``docbuild.cli.config`` -> ``docbuild.cli.cmd_config`` to
  make it consistent with other CLI commands. (:gh:`57`)


Version 0.12.0
==============

Bug Fixes
---------

- Fix result of ``process_doctype``. (:gh:`51`)
- Correct ``log.error`` call with arguments (:gh:`52`)


Improved Documentation
----------------------

- Improve user documentation.
  Move "XML configuration" section to user guide. Also change title, set an anchor, and make it clear why we need that. Revise "Configuring the Tool" section. (:gh:`47`)


Features
--------

- Implement metadata from a ``daps metadata`` command. (:gh:`16`)
- Add new context manager :class:`~docbuild.utils.contextmgr.PersistentOnErrorTemporaryDirectory`.
  It is derived from :class:`tempfile.TemporaryDirectory` and has a similar behavior, but it does not delete the temporary directory on exit if an exception occurs. (:gh:`49`)
- Allow optional slash in Doctype syntax.
  Now it's allowed to write instead of ``"*/*/*"`` the syntax ``"/*/*/*"`` and all variations of it. It's the same, but helps to avoid accidental errors. (:gh:`50`)
- Implement async-aware context manager (:gh:`52`)


Version 0.11.0
==============

Bug Fixes
---------

- Fix #26 and add missing checks for references in stitchfile (:gh:`41`)
- Make keys in TOML env file consistent (:gh:`43`)


Improved Documentation
----------------------

- Improve developer documentation

  * Add more glossary terms
  * Use ``:term:`` macro to link to glossary terms
  * Add new sections:
    * "Bumping the Version"
    * "Updating the Project"
    * "Knowning the Tools Config Files"
    * "Developing the Project"
  * Rename "Updating Changelog" -> "Adding News Fragments"
  * Rephrase section about IPython and :file:`devel/README.rst` (:gh:`34`)
- Fix doc warnings from Sphinx

  * Have Sphinx warnings written to :file:`docs/sphinx-warnings.log`.
  * Disable ``inherited-members`` option (it creates warnings from a different docstring format).
  * Slightly restructured Reference guide a bit. "Docbuild CLI" is on the top level now, making :file:`modules.rst` obsolete.
  *  Fix some ReST problems in :file:`checks.py` docstrings (mainly missing linebreaks) (:gh:`38`)
- Add project dependencies, add link to ``susedoc/docserv-config`` repo, and amend the glossary (:gh:`40`)
- Rename ``issue`` macro to ``gh``


Infrastructure
--------------

- Improve release workflow (:gh:`45`)


Version 0.10.0
==============

Bug Fixes
---------

- Replace placeholders in :command:`cli` main command. This ensures that the placeholders in the environment or application configuration are replaced before the subcommands are executed. This is necessary because the subcommands might rely on these placeholders being resolved. (:gh:`20`)
- Correctly convert ``'*'`` for products in :func:`docbuild.model.doctype.Doctype.xpath`

  An XPath ``//*`` created a syntactically correct XPath, but with an
  additional and unnecessary ``[@productid='*']`` predicate. (:gh:`31`)


Improved Documentation
----------------------

- Docs: Improve development and user docs (:gh:`18`)


Features
--------

- Implement cloning of Git repositories

  All repos are "bare" clones, meaning they do not have a working directory.
  This was needed to avoid issues with branches.

  The internal logic is available through some CLI commands:

  * :command:`docbuild repo clone` - Clone a repository into the permanent storage.
    With the help of the :class:`~docbuild.cli.models.repo.Repo` class,
    it can handle different notations of repositories, such as HTTP URLs, SSH URLS, or abbreviated URLs (like ``gh://org/repo``).
  * :command:`docbuild repo dir` - Shows the directory path for permanent storage.
    This is useful for debugging and manual operations.
  * :command:`docbuild repo list` - List all repositories in the permanent storage. (:gh:`3`)
- Support ``.xpath`` method in :class:`~docbuild.model.doctype.Doctype` (:gh:`23`)


Code Refactoring
----------------

- Introduce new :file:`callback.py` file to separate :func:`validate_doctypes` function from the build command. (:gh:`19`)
- Refactor subcommands into packages (:gh:`30`)


Version 0.9.0
=============

Bug Fixes
---------

- Fix problem in logging test

  The test suite reported a ValueError with I/O operations on closed files.
  The fix ensures that we clean all handlers before and after the respective test.


Improved Documentation
----------------------

- Extend design chapter


Features
--------

- Implement :command:`validate` subcommand

  This subcommand is used to validate XML configuration files against a RelaxNG schema. It checks both the structure and semantic correctness of the XML files to ensure they conform to the expected format. (:gh:`5`)
- Implement a timer contextmanager factory in :func:`docbuild.utils.contextmgr.make_timer`.


Infrastructure
--------------

- Create issue templates for bug report, feature request, and
  documentation update. (:gh:`6`)
- Add new type 'refactor' for towncrier
- Format source code with ruff
- GHA: Install xmllint/xsltproc tools
- GHA: Trigger release workflow when tags are pushed
- Implement a bash bump version script. If you pass "major", "minor", or "patch",
  it raises the respective parts. It respects the semver specification.
- Make CLI filenames consistent

  Use prefix ``cmd_`` for real Click commands to distinguish them
  from helper files (like :file:`context.py` which isn't a command).
- Refactor Deliverable to use ``.findtext()``
- Use ``--frozen`` option in aliases to avoid updating :file:`uv.lock`.
  Add new alias :command:`towncrier` (see :file:`devel/activate-aliases.sh`).


Code Refactoring
----------------

- Refactor ``replace_placeholders()`` function

  * Introduce ``PlaceholderResolver`` class to reduce complexity
  * Introduce a ``PlaceholderResolutionError``, derived from KeyError


Version 0.8.0
=============

Breaking Changes
----------------

- Change default of lifecycle in :meth:`~docbuild.models.doctype.Doctype.from_str`

  When you called :meth:`~docbuild.models.doctype.Doctype.from_str` with a string that did not contain a lifecycle, it would default to ``supported``.
  This may prevent XPaths were you want *all* lifecycles.
  This is now changed to ``unknown``.


Features
--------

- Add new list_all_deliverables for XML files

  Generator to yield all deliverables in XML format.
- Implement logging

  Add new functions:

  * :func:`~docbuild.logging.create_base_log_dir`: Create the base log directory if it doesn't exist.
  * :func:`~docbuild.logging.setup_logging`: Set up logging for the application.
  * :func:`~docbuild.logging.get_effective_level`: Return a valid log level, clamped safely.

  The `setup_logging` sets different loggers for the app itself, for Jinja,
  XPath, and Git.


Version 0.7.0
=============

Improved Documentation
----------------------

- Add first docbuild documentation

  * Add sphinx, sphinx-click, sphinx-autoapi, sphinx-copybutton,
    sphinx-autodoc-typehints, and pydata-sphinx-theme to "docs"
    group (pyproject.toml)
  * Add missing ipython in "repl" group
  * Distinguish between a User Guide, Developer Guide, and API Reference
  * Use sphinx-click to "self-document" the docbuild script
  * Use sphinx-autoapi to autogenerate API documentation
  * Fix docstrings in modules, classes etc. to adhere to
    documentation standard


Features
--------

- Implement Deliverable & Metadata classes

  * Deliverable contains an ``etree._Element`` class and represents
    an interface to extract important values from the XML config
  * Metadata is a dataclass that reads the output of "daps metadata" from a file
  * Add test files for each class
  * Add utility function :func:`~docbuild.utils.convert.convert2bool`


Infrastructure
--------------

- Add missing license file (GPL-3.0-or-later)
- Add py.typed in project and pyproject.toml
- Add towncrier to create summarised news files
- Rename ``docbuild.cli.config.{app,env}``

  The names are similar to other files. To make it easier to distinguish,
  these are renamed:

  * ``docbuild.cli.config.{app => application}``
  * ``docbuild.cli.config.{env => environment}``
  * Do the same with the test files
- Update :file:`.gitignore` for :file:`.ipython`


Removed Features
----------------

- Remove tool.setuptools.packages.find
