from huf.patches.v1.sync_data_table_permissions import execute as _sync


def execute():
	"""Give custom Huf Roles with their own Frappe role (the Channel Builder Service preset) a permission row on existing Data Tables."""
	_sync()
