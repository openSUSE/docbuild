.. _build-deliverables:

Building Deliverables
=====================

The :command:`docbuild build run` subcommand is used to build deliverables from source files. It processes the source files and generates the output in the specified format, such as HTML or PDF.

.. code-block:: bash
   :caption: Synopsis of :command:`docbuild build run`

   docbuild build run [OPTIONS] DOCTYPE [DOCTYPE ...]

The syntax is modeled in the :class:`~docbuild.models.doctype.Doctype` class.


Skipping LLMS generation
-------------------------

Use ``-l`` or ``--skip-llms`` to skip generating Markdown files and
:file:`llms.txt` for the current build.

.. code-block:: console

   $ docbuild build run --skip-llms sles/16.1/en-us

The option leaves the ``build.build_llmstxt`` setting unchanged.
Without this option, |project| uses the configured value.

See :doc:`create-llms` for details about generating Markdown files.


Build failure email
-------------------

Set the following in your environment TOML to notify product maintainers on a failed
:command:`docbuild build run`.
Each product's :code:`<maintainers><contact>` addresses receive one message for that
product. Administrators receive one digest including failures without a product.

.. code-block:: toml

   [general]
   enable_mail = true

   [mail]
   admin_emails = ["docs-admin@example.org"]
   sender = "docbuild@example.org"
   smtp_host = "smtp.example.org"
   smtp_port = 587
   tls = "starttls"
   timeout = 10

TLS is required for all notification mail.
STARTTLS (:code:`starttls`) commonly uses port 587.
For implicit TLS, set :code:`tls = "implicit"` and configure the relay port, commonly 465.
The timeout is in seconds.
For authenticated delivery, supply both :envvar:`DOCBUILD_SMTP_USERNAME` and
:envvar:`DOCBUILD_SMTP_PASSWORD` in the process environment.
Omit both variables for an unauthenticated relay.

Metadata failures
-----------------

By default, a build warns with the deliverable identifier and diagnostic when
metadata generation fails or the document metadata is missing, malformed, or
lacks a title, language, or HTML path. The build continues with eligible deliverables.
A cache hit is eligible after its document validates. A previous manifest
cannot make a failed deliverable eligible. The run report records metadata
failures even when the remaining deliverables build successfully (exit 0).

With ``--strict``, the first metadata failure reported by the worker stream
stops the build before compilation and sitemap generation (exit 1).
In normal mode, if all eligible deliverables fail metadata validation or
generation and nothing remains to compile, the command exits with status 1.
An empty metadata workload alone is successful. A selector matching no
buildable deliverables retains its existing error.
Infrastructure errors fail the build in either mode. Interruption exits with 130.

Explicitly requested unsupported releases can compile without metadata.
Name a release or select the ``unsupported`` lifecycle to include it.
A wildcard alone does not opt in to unsupported releases.

Use ``-S`` to skip repository updates. ``-M`` bypasses the metadata stage
entirely, including strict metadata checks. The standalone metadata command
continues to support ``-E`` for early exit.
