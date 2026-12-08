"""Re-create the flow node-comment ``node_id`` field when a site logged the original patch without having it."""


def execute():
	from huf.ai.flow.comments.api import ensure_node_comment_field

	ensure_node_comment_field()
