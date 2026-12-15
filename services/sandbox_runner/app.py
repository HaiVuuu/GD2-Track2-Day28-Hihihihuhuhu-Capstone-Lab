"""sandbox-runner: Hardened ephemeral Docker Python execution service (no network, read-only rootfs)."""

from __future__ import annotations

import asyncio
import os
import platform
import time
from typing import Any, Protocol

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field

from services.common.auth import constant_time_bearer_check
from services.common.metrics import SANDBOX_RUNS_TOTAL, render_metrics

DEFAULT_SANDBOX_IMAGE = "python:3.11-slim"
DEFAULT_TIMEOUT_SECONDS = 10.0
MAX_STDOUT_CHARS = 4000
MAX_STDERR_CHARS = 2000


class RunRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=8000)


class SandboxExecutor(Protocol):
    def probe(self) -> dict[str, str]: ...
    def run_code(self, code: str) -> dict[str, Any]: ...


class DockerSandboxExecutor:
    """Runs untrusted Python code inside an isolated ephemeral container via Docker SDK."""

    def __init__(
        self,
        image: str | None = None,
        timeout_seconds: float | None = None,
        preferred_runtime: str | None = None,
    ) -> None:
        self.image = image or os.environ.get("SANDBOX_IMAGE", DEFAULT_SANDBOX_IMAGE)
        self.timeout_seconds = float(
            timeout_seconds if timeout_seconds is not None else os.environ.get("SANDBOX_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)
        )
        self.preferred_runtime = preferred_runtime or os.environ.get("SANDBOX_RUNTIME", "auto")
        self._client = None

    def _get_client(self) -> Any:
        if self._client is None:
            import docker  # type: ignore

            self._client = docker.from_env()
        return self._client

    def _detect_runtime(self) -> str:
        if self.preferred_runtime and self.preferred_runtime != "auto":
            return self.preferred_runtime
        try:
            info = self._get_client().info()
            runtimes = info.get("Runtimes") or {}
            if "runsc" in runtimes:
                return "runsc"
        except Exception:
            pass
        return "runc"

    def probe(self) -> dict[str, str]:
        runtime = self._detect_runtime()
        kernel = platform.release()
        try:
            info = self._get_client().info()
            kernel = str(info.get("KernelVersion") or kernel)
        except Exception:
            pass
        return {"kernel": kernel, "runtime": runtime}

    def run_code(self, code: str) -> dict[str, Any]:
        client = self._get_client()
        runtime = self._detect_runtime()
        started = time.monotonic()
        container = None
        timed_out = False
        exit_code = 1
        oom_killed = False
        actual_runtime = runtime
        stdout_text = ""
        stderr_text = ""

        try:
            container = client.containers.create(
                image=self.image,
                command=["python", "-u", "-I", "-c", code],
                network_mode="none",
                read_only=True,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                user="65534:65534",
                pids_limit=64,
                mem_limit="128m",
                memswap_limit="128m",
                nano_cpus=500_000_000,
                tmpfs={"/tmp": "rw,noexec,nosuid,size=16m"},
                runtime=runtime,
                detach=True,
            )
            container.start()
            try:
                wait_res = container.wait(timeout=self.timeout_seconds)
                exit_code = int(wait_res.get("StatusCode", 1))
            except Exception:
                timed_out = True
                exit_code = 137
                try:
                    container.kill()
                except Exception:
                    pass

            container.reload()
            state = (container.attrs or {}).get("State") or {}
            host_cfg = (container.attrs or {}).get("HostConfig") or {}
            oom_killed = bool(state.get("OOMKilled", False))
            actual_runtime = str(host_cfg.get("Runtime") or runtime)

            stdout_bytes = container.logs(stdout=True, stderr=False) or b""
            stderr_bytes = container.logs(stdout=False, stderr=True) or b""
            stdout_text = stdout_bytes.decode("utf-8", errors="replace")[:MAX_STDOUT_CHARS]
            stderr_text = stderr_bytes.decode("utf-8", errors="replace")[:MAX_STDERR_CHARS]
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except Exception:
                    pass

        elapsed = round(time.monotonic() - started, 3)
        return {
            "exit_code": exit_code,
            "timed_out": timed_out,
            "stdout": stdout_text,
            "stderr": stderr_text,
            "oom_killed": oom_killed,
            "runtime": actual_runtime,
            "seconds": elapsed,
        }


def create_app(executor: SandboxExecutor | None = None) -> FastAPI:
    app = FastAPI(title="sandbox-runner")
    runner = executor or DockerSandboxExecutor()

    def _check_auth(authorization: str | None) -> None:
        expected = os.environ.get("SANDBOX_TOKEN", "")
        if not constant_time_bearer_check(authorization, expected):
            raise HTTPException(status_code=401, detail="Unauthorized")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "sandbox-runner"}

    @app.get("/metrics")
    async def metrics() -> Response:
        payload, content_type = render_metrics()
        return Response(content=payload, media_type=content_type)

    @app.get("/probe")
    async def probe(authorization: str | None = Header(default=None)) -> dict[str, str]:
        _check_auth(authorization)
        return await asyncio.to_thread(runner.probe)

    @app.post("/run")
    async def run(req: RunRequest, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _check_auth(authorization)
        try:
            result = await asyncio.to_thread(runner.run_code, req.code)
        except Exception as exc:
            SANDBOX_RUNS_TOTAL.labels(outcome="error").inc()
            raise HTTPException(status_code=500, detail=f"Sandbox execution failed: {exc}") from exc

        if result.get("timed_out"):
            SANDBOX_RUNS_TOTAL.labels(outcome="timeout").inc()
        elif result.get("exit_code") == 0:
            SANDBOX_RUNS_TOTAL.labels(outcome="ok").inc()
        else:
            SANDBOX_RUNS_TOTAL.labels(outcome="error").inc()
        return result

    return app


app = create_app()
