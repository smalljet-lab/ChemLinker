"""The registry as the SI builder sees it.

:class:`RegistrySiData` is a :class:`~compound_registry.route_data.RegistryRouteData`
(active batches only, used for ``routes.build_route`` and for identifying
reactants) that also answers the questions of
:class:`~compound_registry.si_model.SiData` from a snapshot the service reads
once per call: the selected non-retired "for_publi" batches, the stored SI
settings, the recorded spectra of the active batches and every batch ID of
each stereo variant. Nothing here writes anything.
"""

from __future__ import annotations

import copy
from typing import Any, Callable, Iterable, Mapping, Sequence

from .models import BatchRecord, YieldRecord
from .route_data import RegistryRouteData
from .si_model import PublicationBatch

__all__ = ["RegistrySiData"]


class RegistrySiData(RegistryRouteData):
    """:class:`~compound_registry.si_model.SiData` over a snapshot of the registry.

    ``publication_batches``: the selected, non-retired batches, one per
    CORE_STEREO; ``settings``: the stored SI settings by CORE_STEREO;
    ``spectra``: the recorded spectra (``{"full_id", "spectrum_key", "data",
    "updated_at"}``) of ACTIVE batches by CORE_STEREO; ``all_batches``: every
    batch (retired too), only to list their IDs. The other arguments are those
    of :class:`RegistryRouteData`.
    """

    def __init__(self, batches: Iterable[BatchRecord], yields: Mapping[str, YieldRecord],
                 get_reaction: Callable[[str], dict[str, Any] | None],
                 identify: Callable[[str], str | None], *,
                 publication_batches: Sequence[PublicationBatch],
                 settings: Mapping[str, dict[str, Any]],
                 spectra: Mapping[str, Sequence[dict[str, Any]]],
                 all_batches: Iterable[BatchRecord],
                 get_limiting: Callable[[str], tuple[int, str | None] | None] | None = None):
        super().__init__(batches, yields, get_reaction, identify, get_limiting)
        self._publication = tuple(publication_batches)
        self._settings = dict(settings)
        self._spectra = {cs: list(items) for cs, items in spectra.items()}
        self._ids: dict[str, list[str]] = {}
        for b in sorted(all_batches, key=lambda b: (b.core_stereo_id, b.batch_no)):
            self._ids.setdefault(b.core_stereo_id, []).append(b.full_id)

    # -- SiData ------------------------------------------------------------------
    def publication_batches(self) -> Sequence[PublicationBatch]:
        return self._publication

    def si_settings(self, core_stereo_id: str) -> dict | None:
        found = self._settings.get(core_stereo_id)
        return copy.deepcopy(found) if found is not None else None

    def spectra_of(self, core_stereo_id: str) -> Sequence[dict]:
        return copy.deepcopy(self._spectra.get(core_stereo_id, []))

    def batch_ids_of(self, core_stereo_id: str) -> Sequence[str]:
        return tuple(self._ids.get(core_stereo_id, ()))
