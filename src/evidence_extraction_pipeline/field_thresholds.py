"""Per-field confidence threshold configuration."""
from dataclasses import dataclass, field


@dataclass
class FieldThresholdConfig:
    """Configures per-field routing thresholds.

    Falls back to ``default`` when a field path has no specific entry.
    """
    default: float = 0.5
    per_field: dict[str, float] = field(default_factory=dict)


def get_threshold(field_path: str, config: FieldThresholdConfig) -> float:
    return config.per_field.get(field_path, config.default)
