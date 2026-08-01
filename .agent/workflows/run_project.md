---
description: Build and run the Frigate project using Docker
---

This workflow prepares the environment (simulating `make`), builds the Docker image, and executes it.

1. **Prepare version files.**
    Since `make` is not available, we manually generate the version files required by the build.
    // turbo

    ```powershell
    if (-not (Test-Path "frigate/version.py")) {
        Set-Content -Path "frigate/version.py" -Value 'VERSION = "0.17.0-unknown"'
    }
    if (-not (Test-Path "web/.env")) {
        Set-Content -Path "web/.env" -Value 'VITE_GIT_COMMIT_HASH=unknown'
    }
    ```

2. **Build the Docker image.**
    This command builds the `frigate` target from the Dockerfile. This uses the files created in step 1.
    // turbo

    ```powershell
    docker buildx build --target=frigate --file docker/main/Dockerfile . --tag frigate:latest --load
    ```

3. **Run the application.**
    This starts the container, exposing port 5000. It requires a `shm-size` of at least 64m (using 256m here for safety).
    // turbo

    ```powershell
    docker run --rm --shm-size=256m --publish=5000:5000 --volume="${PWD}/config:/config" --volume="${PWD}/debug:/media/frigate" frigate:latest
    ```

> [!NOTE]
> The application will safely fail to connect to the dummy camera in the default config. Access the web UI at <http://localhost:5000>.
