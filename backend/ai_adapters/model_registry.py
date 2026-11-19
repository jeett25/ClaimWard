from typing import Dict
from backend.ai_adapters.base_adapter import BaseAIAdapter
from backend.ai_adapters.ingredients_adapter import IngredientsAdapter
from backend.ai_adapters.spillage_adapter import SpillageAdapter
from backend.ai_adapters.foreign_object_adapter import ForeignObjectAdapter
from backend.ai_adapters.package_adapter import PackageAdapter
from backend.models.enums import ComplaintCategory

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
