Working with Docker Container Images
====================================

In the following sections, we create a Docker container image ``docbuild:leap160`` and demonstrate how to build, use, and debug it.

Preparing Rootless Docker
-------------------------

Rootless Docker allows running the Docker daemon and containers as a non-root user.
It is generally considered more secure than the default rootful Docker setup.
To set up rootless Docker, follow the procedure:

#. Install the necessary packages:

   * OpenSUSE Leap 16.0 or later:

     .. code-block:: console

        $ sudo -A zypper install docker docker-rootless-extras shadow
   
   * Debian/Ubuntu:

     .. code-block:: console

        $ sudo apt-get update
        $ sudo apt-get install docker-ce docker-ce-cli containerd.io \
          docker-buildx-plugin docker-compose-plugin \
          docker-ce-rootless-extras uidmap dbus-user-session

   * Fedora:

     .. code-block:: console

        $ sudo dnf install docker docker-rootless-extras shadow


#. Disable the rootful Docker daemon if it is already running:

   .. code-block:: console

      $ sudo systemctl disable --now docker.service docker.socket

#. Verify :file:`/etc/subuid` and :file:`/etc/subgid` contain entries for your user:

   .. code-block:: console

      $ grep "^$USER:" /etc/subuid /etc/subgid

   The user must have at least 65,536 entries in both files.
   
   Only if it does not, add the necessary entries by running the following commands:

   .. code-block:: console

      $ sudo usermod --add-subuids 100000-165536 "$USER"
      $ sudo usermod --add-subgids 100000-165536 "$USER"


#. Set up rootless Docker as your normal user:

   .. code-block:: console

      $ dockerd-rootless-setuptool.sh install
      $ systemctl --user enable --now docker.service

#. Select the generated Docker context:

   .. code-block:: console

      $ docker context use rootless

#. Verify the daemon:

   .. code-block:: console

      $ docker info | grep -i "rootless"
      rootless


#. Verify the Docker context:

   .. code-block:: console

      $ docker context show
      rootless



Building a Docker Container Image
---------------------------------

To build the Docker container image from :file:`docker/Dockerfile`, run the helper script from the repository root:

.. code-block:: console

   $ ./docker/docker-build.sh
   [...]
    => => naming to docker.io/library/docbuild:leap160
   [...]
   All system dependencies look good!

Internally, the script runs :command:`docker build` and verifies the resulting image with ``docbuild doctor``. The image uses the following defaults so a single build can be shared across users and CI:

- A non-root runtime user ``app`` with default ``APP_UID=1000``, ``APP_GID=1000``, and home directory ``APP_HOME=/home/app``.
- Group ``0`` write permissions on ``/home/app`` and ``/workspace`` so rootful Docker runs with arbitrary host UIDs can write files without rebuilding the image.
- A private ``/run/docbuild`` directory owned by the default runtime user.


Using the Docker Container Image
--------------------------------

In its simplest form, run :command:`docbuild` inside the container with :command:`docker run`:

.. code-block:: console

   $ docker run --rm -it docbuild:leap160 <COMMAND> <ARGS>

However, that command does not mount your local configuration, caches, or working directory. Source :file:`docker/ddocbuild.sh` to define the :command:`ddocbuild` shell function, which pre-creates the host XDG directories, mounts them, and handles non-root user mapping automatically:

.. literalinclude:: ddocbuild.sh
   :language: bash
   :caption: Shell script to run docbuild with Docker


The function uses these :command:`docker run` options and mounts:

- ``--rm`` removes the container after it exits without deleting the image or bind-mounted host data.
- ``-it`` is added automatically only when standard input and standard output are attached to a terminal, allowing non-interactive use in scripts, cron jobs, and CI.
- ``--cpus="$DDOCBUILD_CPUS"`` is passed only when :envvar:`DDOCBUILD_CPUS` is set (opt-in, as rootless setups or kernels without CPU CFS cgroup delegation may reject CPU quotas).
- ``--init`` runs a small init process inside the container. The practical advantage is reliable signal forwarding and cleanup of orphaned child processes when you interrupt a build while DAPS or another subprocess is running.
- ``--network=host`` shares the host network stack. Use it only for trusted containers that need host networking; otherwise, Docker's default bridge network provides stronger isolation.
- **Non-root user mapping:** When running against rootless Docker (``dockerd-rootless``), ``--user 0:0`` maps directly to your host user. On standard rootful Docker, ``--user "$(id -u):$(id -g)" --group-add 0`` (with read-only ``/etc/passwd`` and ``/etc/group`` mounts) ensures created files belong to your host user and tools such as :command:`git` and :command:`rsync` can resolve your user ID.
- A private tmpfs at ``/run/docbuild`` is owned by the container user and removed when the container exits.
- Each ``--volume`` mount uses ``host-path:container-path[:options]``. Host XDG directories (or their ``$HOME`` defaults) are created beforehand as your user so Docker never creates ``root``-owned folders on the host. Configuration is mounted read-only (``:ro``), while cache and state directories are writable.
- ``--volume "$PWD:$PWD"`` and ``-w "$PWD"`` expose your current host directory at the identical path inside the container and set it as the working directory.
- :envvar:`DOCBUILD_IMAGE` (default ``docbuild:leap160``) selects the image, :envvar:`DOCKER_CMD` (default ``docker``) selects the Docker executable, and ``"$@"`` forwards all arguments to the ``docbuild`` entrypoint.


Debugging the Docker Container Image
------------------------------------

To inspect or debug the Docker container image interactively, override the entrypoint with a shell:

.. code-block:: console

   $ docker run --rm -it --entrypoint /bin/bash docbuild:leap160
