"""Resource-grouped shared client for the open_datEAUbase REST API."""

from __future__ import annotations

from collections.abc import Callable

import httpx

from .campaigns_events import (
    CalibrationResource,
    CampaignWorkbooksResource,
    CampaignsResource,
    DatasetsResource,
    EventsResource,
    ImportRecipesResource,
)
from .core import (
    AdminResource,
    AuthResource,
    HealthResource,
    OrgResource,
    SetupResource,
)
from .infrastructure import (
    EquipmentResource,
    PersonsResource,
    ProcessUnitsResource,
    SamplingPointsResource,
    SitesResource,
)
from .lookups import ConvertResource, LookupsResource
from .observations import (
    AnnotationsResource,
    IngestResource,
    LabResource,
    LineageResource,
    TimeseriesResource,
)
from .telemetry import (
    ChannelsResource,
    ControlLoopsResource,
    DataHealthResource,
    SignalInterfacesResource,
    ValueBinningResource,
)
from .transport import Requester, TransportClient


class ClientResources:
    """Attaches all typed resource sub-clients to any ``Requester``."""

    def __init__(self, requester: Requester) -> None:
        self.health = HealthResource(requester)
        self.setup = SetupResource(requester)
        self.auth = AuthResource(requester)
        self.org = OrgResource(requester)
        self.admin = AdminResource(requester)
        self.sites = SitesResource(requester)
        self.sampling_points = SamplingPointsResource(requester)
        self.process_units = ProcessUnitsResource(requester)
        self.equipment = EquipmentResource(requester)
        self.persons = PersonsResource(requester)
        self.signal_interfaces = SignalInterfacesResource(requester)
        self.channels = ChannelsResource(requester)
        self.value_binning = ValueBinningResource(requester)
        self.control_loops = ControlLoopsResource(requester)
        self.data_health = DataHealthResource(requester)
        self.timeseries = TimeseriesResource(requester)
        self.lineage = LineageResource(requester)
        self.ingest = IngestResource(requester)
        self.lab = LabResource(requester)
        self.annotations = AnnotationsResource(requester)
        self.campaigns = CampaignsResource(requester)
        self.events = EventsResource(requester)
        self.calibration = CalibrationResource(requester)
        self.datasets = DatasetsResource(requester)
        self.import_recipes = ImportRecipesResource(requester)
        self.campaign_workbooks = CampaignWorkbooksResource(requester)
        self.lookups = LookupsResource(requester)
        self.convert = ConvertResource(requester)


class DateaubaseClient(TransportClient, ClientResources):
    """Transport-only, resource-grouped synchronous client for open_datEAUbase.

    ``base_url`` should include the ``/api/v1`` prefix (for example
    ``http://127.0.0.1:8000/api/v1``).
    """

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        token_provider: Callable[[], str | None] | None = None,
        timeout: float = 30.0,
        on_unauthorized: Callable[[], None] | None = None,
        on_mutation: Callable[[], None] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        TransportClient.__init__(
            self,
            base_url,
            token=token,
            token_provider=token_provider,
            timeout=timeout,
            on_unauthorized=on_unauthorized,
            on_mutation=on_mutation,
            transport=transport,
        )
        ClientResources.__init__(self, self)
