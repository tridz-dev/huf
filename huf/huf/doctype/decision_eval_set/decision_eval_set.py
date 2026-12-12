"""Decision Eval Set: a labelled dataset a policy can be scored against."""

import frappe
from frappe import _
from frappe.model.document import Document


class DecisionEvalSet(Document):
	def validate(self):
		from huf.ai.decision.evaluation.datasets import case_problems, questions_for_policy

		questions = questions_for_policy(self.policy) if self.policy else {}
		for index, case in enumerate(self.cases or [], start=1):
			problems = case_problems(case, questions)
			if problems:
				frappe.throw(_("Case {0}: {1}").format(index, "; ".join(problems)), frappe.ValidationError)
		self.case_count = len(self.cases or [])
