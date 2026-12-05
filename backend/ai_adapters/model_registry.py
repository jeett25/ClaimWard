import logging
import time
from typing import Dict

from backend.ai_adapters.base_adapter import BaseAIAdapter
from backend.ai_adapters.ingredients_adapter import IngredientsAdapter
from backend.ai_adapters.spillage_adapter import SpillageAdapter
from backend.ai_adapters.foreign_object_adapter import ForeignObjectAdapter
from backend.ai_adapters.package_adapter import PackageAdapter
from backend.core import metrics
from backend.models.enums import ComplaintCategory

logger = logging.getLogger(__name__)

class ModelRegistry:
    _instance = None

    def __init__(self):
        self._adapters: Dict[str, BaseAIAdapter] = {
            "ingredients_detect": IngredientsAdapter(),
            "spillage_detect": SpillageAdapter(),
            "foreign_object_detect": ForeignObjectAdapter(),
            "siamese": PackageAdapter()
        }

    @classmethod
    def get_instance(cls) -> "ModelRegistry":
        if cls._instance is None:
            cls._instance = ModelRegistry()
        return cls._instance

    def get_adapter_for_category(self, category: str) -> BaseAIAdapter:
        mapping = {
            ComplaintCategory.MISSING_FOOD_ITEM.value: "ingredients_detect",
            ComplaintCategory.INCORRECT_FOOD_ITEM.value: "ingredients_detect",
            ComplaintCategory.QUANTITY_SHORTAGE.value: "ingredients_detect",
            ComplaintCategory.FOOD_SPILLAGE.value: "spillage_detect",
            ComplaintCategory.FOREIGN_OBJECT.value: "foreign_object_detect",
            ComplaintCategory.DAMAGED_PACKAGING.value: "siamese"
        }
        model_key = mapping.get(category)
        if not model_key:
            raise ValueError(f"No model mapping found for complaint category: {category}")
        return self._adapters[model_key]

    def get_adapter_by_name(self, name: str) -> BaseAIAdapter:
        if name not in self._adapters:
            raise ValueError(f"Unknown model name: {name}")
        return self._adapters[name]

    def warm(self) -> Dict[str, float]:
        """Load every model now and record how long each took.

        Two reasons, and the second is why it reports rather than just loads.

        Adapters load lazily, so without this the *first real complaint* pays
        the cost -- and `ML_RETRAINING_NOTES` 5.4 records that the first DINOv2
        download can take long enough to expire a capture token, failing an
        honest customer for a reason they cannot see.

        And a load time that is only ever paid inside a request is invisible in
        the request metrics, where it looks like one inexplicably slow
        complaint. Recorded here it is a startup fact.

        A model that will not load is logged and skipped, not raised: three
        working detectors are better than a service that refuses to boot. The
        gauge goes to 0 for that model, which is what should page someone.
        """
        timings: Dict[str, float] = {}
        for key, adapter in self._adapters.items():
            started = time.perf_counter()
            try:
                adapter.load()
                elapsed = time.perf_counter() - started
                timings[key] = round(elapsed, 3)
                metrics.record_model_load(key, elapsed, ready=True)
                logger.info("warmed %s in %.2fs", key, elapsed)
            except Exception:
                metrics.record_model_load(key, time.perf_counter() - started, ready=False)
                logger.exception("could not warm %s; it will retry on first use", key)
        return timings

    def check_health(self) -> Dict[str, Dict[str, str]]:
        status = {}
        for key, adapter in self._adapters.items():
            try:
                # Lazy load check
                adapter.load()
                status[key] = {
                    "status": "READY",
                    "model_name": adapter.model_name,
                    "model_version": adapter.model_version
                }
            except Exception as e:
                status[key] = {
                    "status": "UNAVAILABLE",
                    "error": str(e)
                }
        return status
