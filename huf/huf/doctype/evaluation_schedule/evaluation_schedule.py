import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now_datetime

MAX_COST_BUDGET_USD = 50.0
FORBIDDEN_RUN_AS = ("Administrator", "Guest")


class EvaluationSchedule(Document):
	def validate(self):
		from huf.ai.evals.scheduler import is_valid_cron, next_run_after

		if not is_valid_cron(self.cron_expression):
			frappe.throw(_("Invalid cron expression: {0}").format(self.cron_expression))
		budget = flt(self.cost_budget_usd)
		if budget <= 0 or budget > MAX_COST_BUDGET_USD:
			frappe.throw(
				_("Cost budget must be greater than 0 and at most {0} USD per run.").format(MAX_COST_BUDGET_USD)
			)
		self.validate_run_as()
		if self.enabled:
			self.next_run = next_run_after(self.cron_expression, now_datetime())
		else:
			self.next_run = None

	def validate_run_as(self):
		"""``run_as`` must be a real, enabled user who can run this agent on this dataset, never Administrator."""
		user = self.run_as
		if user in FORBIDDEN_RUN_AS or not frappe.db.get_value("User", user, "enabled"):
			frappe.throw(_("Run As must be an enabled user other than Administrator or Guest."))
		agent = frappe.get_doc("Agent", self.agent)
		if not frappe.has_permission("Agent", "write", doc=agent, user=user):
			frappe.throw(_("Run As user {0} cannot edit agent {1}.").format(user, self.agent))
		if not frappe.has_permission("Evaluation Dataset", "read", self.dataset, user=user):
			frappe.throw(_("Run As user {0} cannot read dataset {1}.").format(user, self.dataset))
		if not frappe.has_permission("Agent Run", "create", user=user):
			frappe.throw(_("Run As user {0} cannot create Agent Runs.").format(user))
