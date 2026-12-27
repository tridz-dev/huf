"""User role lookup route, appended to `registry.ROUTES`."""

USER_ROLES_RESPONSE = {
	"type": "object",
	"properties": {
		"user": {"type": "string", "description": "The User's name (normally the email)."},
		"enabled": {"type": "boolean", "description": "False for a disabled User: treat the person as signed out."},
		"roles": {
			"type": "array",
			"items": {"type": "string"},
			"description": "The User's roles that the site lets services read (site config `huf_identity_readable_roles`); never any other role.",
		},
	},
}


def build_user_roles_routes(Route, _ep, _ep_no_params) -> tuple:
	return (
		Route(
			"GET", "/identity/users/{user}", "getUserRoles",
			"One user's enabled flag and those of their roles the site lets services read, for apps that re-check a signed-in person with their own key",
			"huf.api.v1.user_roles.handlers:handle_user_roles",
			scope="identity:read", tags=("identity",), response_schema=USER_ROLES_RESPONSE,
		),
	)
