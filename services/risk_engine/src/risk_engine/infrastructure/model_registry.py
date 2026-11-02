"""Loads model versions from MLflow (or a local artefact directory) for champion/challenger."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import structlog

from risk_engine.infrastructure.models import FraudModel

log = structlog.get_logger(__name__)
REGISTERED_NAME = "fraud-lgbm"


class ModelLoader:
    def __init__(self, mlflow_uri: str, local_dir: Path) -> None:
        self._uri = mlflow_uri
        self._local = local_dir
        self._cache: dict[str, FraudModel] = {}

    async def load(self, version: str) -> FraudModel:
        if version not in self._cache:
            self._cache[version] = await asyncio.to_thread(self._load_sync, version)
        return self._cache[version]

    def _load_sync(self, version: str) -> FraudModel:
        local = self._local / version
        if local.exists():
            return FraudModel.load(local)
        if not version.startswith(f"{REGISTERED_NAME}-v"):
            raise FileNotFoundError(f"model {version} not found")
        from mlflow.tracking import MlflowClient

        client = MlflowClient(tracking_uri=self._uri, registry_uri=self._uri)
        number = version.rsplit("-v", 1)[1]
        mv = client.get_model_version(REGISTERED_NAME, number)
        if mv.run_id is None:
            raise FileNotFoundError(f"model {version} has no run")
        dst = Path(tempfile.mkdtemp(prefix="pbip-model-"))
        path = client.download_artifacts(mv.run_id, "model", str(dst))
        log.info("model_downloaded", version=version)
        return FraudModel.load(Path(path))
