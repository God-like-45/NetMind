import logging
from typing import ClassVar

logger = logging.getLogger(__name__)


class ModelValidationConfig:
    # Project-defined thresholds
    MIN_RECALL = 0.85
    MIN_PR_AUC = 0.80
    MAX_LATENCY_MS = 50.0
    REQUIRED_SCHEMA: ClassVar[list[str]] = [
        "latency",
        "packet_loss_log",
        "cpu_utilization",
    ]


class ModelValidator:
    @staticmethod
    def validate_model(metrics: dict[str, float], schema: list, latency_ms: float) -> bool:
        """
        A model cannot be promoted unless it passes these predefined checks.
        """
        logger.info(
            "Validating model with Recall: %s, PR-AUC: %s",
            metrics.get("recall", 0),
            metrics.get("pr_auc", 0),
        )

        if metrics.get("recall", 0.0) < ModelValidationConfig.MIN_RECALL:
            logger.warning("Validation failed: Recall below minimum threshold.")
            return False

        if metrics.get("pr_auc", 0.0) < ModelValidationConfig.MIN_PR_AUC:
            logger.warning("Validation failed: PR-AUC below minimum threshold.")
            return False

        if latency_ms > ModelValidationConfig.MAX_LATENCY_MS:
            logger.warning("Validation failed: Inference latency too high.")
            return False

        for feature in ModelValidationConfig.REQUIRED_SCHEMA:
            if feature not in schema:
                logger.warning("Validation failed: Missing required schema feature %s.", feature)
                return False

        logger.info("Model validation passed. Ready for promotion.")
        return True
