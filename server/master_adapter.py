from __future__ import annotations

import _libpath
import master_store
import store_router


class _StoreRouterMasterPersistence:
    def get(self, entity: str, pk: str):
        return store_router.master_get(entity, pk)

    def put(self, entity: str, pk: str, data: dict) -> None:
        store_router.master_put(entity, pk, data)

    def scan(self, entity: str) -> list:
        return store_router.master_scan(entity)


_ADAPTER: master_store.BeaconDefaultAdapter | None = None


def get_master_adapter() -> master_store.BeaconDefaultAdapter:
    global _ADAPTER
    if _ADAPTER is None:
        _ADAPTER = master_store.BeaconDefaultAdapter(_StoreRouterMasterPersistence())
    return _ADAPTER


def reset_master_adapter() -> None:
    global _ADAPTER
    _ADAPTER = None
