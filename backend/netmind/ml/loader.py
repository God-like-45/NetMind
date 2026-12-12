import logging
import os
from functools import lru_cache

import mlflow

logger = logging.getLogger(__name__)


class ModelLoader:
    """
    Clean interface to load models from MLflow artifact store or local fallback.
    Prevents coupling FastAPI directly to the training scripts.
    """

    def __init__(self, tracking_uri: str | None = None):
        self.tracking_uri = tracking_uri or os.getenv(
            "MLFLOW_TRACKING_URI", "http://localhost:5000"
        )
        mlflow.set_tracking_uri(self.tracking_uri)

    def get_latest_model(self, model_name: str, stage: str = "Production"):
        """
        Loads a model from the MLflow model registry.
        """
        model_uri = f"models:/{model_name}/{stage}"
        logger.info(f"Loading model from {model_uri}")
        try:
            return mlflow.sklearn.load_model(model_uri)
        except Exception as e:
            logger.error(f"Failed to load model {model_name} from MLflow: {e}")
            raise

    def get_registered_version(
        self, model_name: str, alias: str = "champion", stage: str = "Production"
    ):
        """Return the registered model version for an alias, else for a stage."""
        client = mlflow.tracking.MlflowClient(tracking_uri=self.tracking_uri)
        if alias:
            try:
                return client.get_model_version_by_alias(model_name, alias)
            except Exception as exc:  # no alias yet: try the stage next
                logger.warning("No %r alias on %r: %s", alias, model_name, exc)
        if stage:
            versions = client.get_latest_versions(model_name, stages=[stage])
            if versions:
                return versions[0]
        return None

    def load_registered_model(
        self,
        model_name: str,
        alias: str = "champion",
        stage: str = "Production",
    ):
        """
        Load the promoted model from the MLflow Model Registry.

        Returns the model and the version object. The version carries the source run id, so
        the caller can read the detector config that was logged with that run.
        """
        version = self.get_registered_version(model_name, alias, stage)
        if version is None:
            raise ValueError(
                f"{model_name!r} has no version with alias {alias!r} or stage {stage!r}"
            )
        model_uri = f"models:/{model_name}@{alias}" if alias else f"models:/{model_name}/{stage}"
        logger.info("Loading model from %s (version %s)", model_uri, version.version)
        return mlflow.sklearn.load_model(model_uri), version

    def get_latest_run_model(self, experiment_name: str, run_name: str, artifact_path: str):
        """
        Finds the latest run by name in an experiment and loads its model.
        Useful when Model Registry is not available.
        """
        try:
            experiment = mlflow.get_experiment_by_name(experiment_name)
            if not experiment:
                raise ValueError(f"Experiment {experiment_name} not found")

            runs = mlflow.search_runs(
                experiment_ids=[experiment.experiment_id],
                filter_string=f"tags.mlflow.runName = '{run_name}'",
                order_by=["start_time DESC"],
                max_results=1,
            )
            if runs.empty:
                raise ValueError(
                    f"No runs found for experiment {experiment_name} with name {run_name}"
                )
            run_id = runs.iloc[0]["run_id"]
            return self.get_model_by_run_id(run_id, artifact_path)
        except Exception as e:
            logger.error(f"Failed to get latest run model: {e}")
            raise

    def get_latest_run_id(self, experiment_name: str, run_name: str) -> str | None:
        """Return the newest run id for a run name, or None when it does not exist."""
        experiment = mlflow.get_experiment_by_name(experiment_name)
        if not experiment:
            return None
        runs = mlflow.search_runs(
            experiment_ids=[experiment.experiment_id],
            filter_string=f"tags.mlflow.runName = '{run_name}'",
            order_by=["start_time DESC"],
            max_results=1,
        )
        if runs.empty:
            return None
        return str(runs.iloc[0]["run_id"])

    def load_run_dict(self, run_id: str, artifact_path: str) -> dict:
        """Load a JSON artifact logged with `mlflow.log_dict`."""
        return mlflow.artifacts.load_dict(f"runs:/{run_id}/{artifact_path}")

    def get_model_by_run_id(self, run_id: str, artifact_path: str):
        """
        Loads a model by a specific MLflow Run ID.
        """
        model_uri = f"runs:/{run_id}/{artifact_path}"
        logger.info(f"Loading model from {model_uri}")
        try:
            return mlflow.sklearn.load_model(model_uri)
        except Exception as e:
            logger.error(f"Failed to load model from {model_uri}: {e}")
            raise


@lru_cache(maxsize=2)
def get_model_loader() -> ModelLoader:
    return ModelLoader()
