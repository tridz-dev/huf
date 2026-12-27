"""WhatsApp templates of a gateway without ``frappe_whatsapp``: Huf's own store plus a direct Graph client.

* ``store``: the ``Huf WhatsApp Template`` records (one per gateway, name and language).
* ``client``: credentials and Graph calls (create, list/sync, library browse, library create).
* ``ops``: what the API and the config kind call (create, list, sync, status update from a webhook).

Mechanism only: nothing here decides when an app creates or syncs a template.
"""
