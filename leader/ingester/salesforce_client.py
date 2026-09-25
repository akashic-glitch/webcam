from __future__ import annotations

import os
import logging
from simple_salesforce import Salesforce
from simple_salesforce.format import format_soql
from simple_salesforce.exceptions import SalesforceError

logger = logging.getLogger("leader.ingester.ingest")


class SalesforceClient:

    def __init__(self):

        self._sf = Salesforce(
            domain=os.getenv('SALESFORCE_DOMAIN'),
            consumer_key=os.getenv('SALESFORCE_API_KEY'),
            consumer_secret=os.getenv('SALESFORCE_API_SECRET'),
        )

    def create_lead(self, data: dict) -> str:
        result = self._sf.Lead.create(
            data,
            headers={'Sforce-Duplicate-Rule-Header': 'AllowSave=true'},
        )
        return result["id"]

    def update_lead(self, salesforce_id: str, data: dict) -> bool:
        try:
            self._sf.Lead.update(salesforce_id, data)
            return True
        except Salesforce as e:
            logger.exception(f"Update failed: {e.status_code} - {e.content}")
            return False

    def check_already_known(self, mac_id: str) -> bool:
        res = self._sf.search(f"FIND {{{mac_id}}} LIMIT 1")
        return res and len(res["searchRecords"])
