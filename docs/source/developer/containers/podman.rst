Working with Podman Container Images
====================================

In the following sections, we create a rootless Podman container image ``docbuild:leap160`` and demonstrate how to build, use, and debug it.


Building a Podman Container Image
---------------------------------

To build the container image from :file:`docker/Dockerfile` with rootless Podman, run the helper script from the repository root:

.. code-block:: console

   $ ./docker/podman-build.sh
   [...]
   Successfully tagged localhost/docbuild:leap160
   [...]
   All system dependencies look good!

The image gives the default runtime user a private ``/run/docbuild`` directory.

You can also invoke :command:`podman build` directly (for example, to pass a custom image tag or Containerfile):

.. code-block:: console

   $ podman build -f docker/Dockerfile -t docbuild:leap160 .
   [...]
   Successfully tagged localhost/docbuild:leap160


Using the Podman Container Image
--------------------------------

In its simplest form, run :command:`docbuild` inside the container with :command:`podman run`:

.. code-block:: console

   $ podman run --rm -it docbuild:leap160

        █          █         ▀ █     █
     █▀▀█ █▀▀█ █▀▀ █▀▀█ █  █ █ █  █▀▀█
     █  █ █  █ █   █  █ █  █ █ █  █  █
     ▀▀▀▀ ▀▀▀▀ ▀▀▀ ▀▀▀▀ ▀▀▀▀ ▀ ▀▀ ▀▀▀▀

   Usage: docbuild [OPTIONS] [COMMAND] [ARGS]...

     Main CLI tool for document operations.

To work with local files and preserve host file ownership across any host UID/GID, map your host user onto the container's ``app`` user (``1000:1000``) with ``--userns=keep-id:uid=1000,gid=1000`` and mount the XDG directories into ``/home/app``:

.. code-block:: console

   $ mkdir -p "$HOME/.config/docbuild" "$HOME/.cache/docbuild" "$HOME/.local/state/docbuild"
   $ podman run --rm -it \
     --userns=keep-id:uid=1000,gid=1000 \
     --volume "$HOME/.config/docbuild:/home/app/.config/docbuild:ro" \
     --volume "$HOME/.cache/docbuild:/home/app/.cache/docbuild" \
     --volume "$HOME/.local/state/docbuild:/home/app/.local/state/docbuild" \
     --volume "$PWD:$PWD" -w "$PWD" \
     docbuild:leap160 <COMMAND> <ARGS>

.. note::

   On hosts with SELinux enforcing (such as Fedora, RHEL, or openSUSE MicroOS with SELinux enabled), append ``,Z`` (or ``:Z``) to bind-mount options when private relabeling is required.

Instead of typing all options manually, source :file:`docker/pdocbuild.sh` to use the :command:`pdocbuild` shell function:

.. literalinclude:: pdocbuild.sh
   :language: bash
   :caption: Shell script to run docbuild with rootless Podman


Using a Podman Module
---------------------

Podman also supports reusable configuration modules under :file:`~/.config/containers/containers.conf.modules/` so you do not have to repeat user-namespace and volume flags on every command:

.. code-block:: console
   :caption: Creating the module directory

   $ mkdir -p ~/.config/containers/containers.conf.modules

.. code-block:: console
   :caption: A docbuild.conf Podman module

   $ cat << EOF > ~/.config/containers/containers.conf.modules/docbuild.conf
   [containers]
   userns = "keep-id:uid=1000,gid=1000"
   volumes = [
     "$HOME/.config/docbuild:/home/app/.config/docbuild:ro",
     "$HOME/.cache/docbuild:/home/app/.cache/docbuild",
     "$HOME/.local/state/docbuild:/home/app/.local/state/docbuild",
   ]
   EOF

Run the container with the module loaded:

.. code-block:: console

   $ podman --module docbuild.conf run --rm -v "$PWD:$PWD" -w "$PWD" docbuild:leap160 <COMMAND> <ARGS>


Debugging the Podman Container Image
------------------------------------

To inspect or debug the Podman container image interactively, override the entrypoint with a shell:

.. code-block:: console

   $ podman run --rm -it --userns=keep-id:uid=1000,gid=1000 --entrypoint /bin/bash docbuild:leap160
