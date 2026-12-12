import json
import subprocess
import shlex
import frappe

DESTRUCTIVE_ACTIONS = {"stop_container", "restart_container", "remove_container"}
COMPOSE_DESTRUCTIVE_ACTIONS = {"compose_down"}
DEFAULT_TIMEOUT_SECONDS = 60
MAX_TIMEOUT_SECONDS = 300
MAX_OUTPUT_CHARS = 2 * 1024 * 1024
DEFAULT_LOG_TAIL = 200
# Model-controlled daemon endpoint fields: never forwarded to the docker CLI.
_ENDPOINT_FIELDS = ("connection_string", "context_name", "tls_verify", "tls_ca_cert", "tls_cert", "tls_key")
# Environment variables the docker CLI subprocess may inherit from the worker.
_CHILD_ENV_KEYS = (
    "PATH", "HOME", "USER", "LANG", "LC_ALL", "TMPDIR", "XDG_RUNTIME_DIR",
    "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY",
    "DOCKER_API_VERSION", "SSH_AUTH_SOCK",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
)


def _child_env():
    import os

    return {k: os.environ[k] for k in _CHILD_ENV_KEYS if k in os.environ}


def _text(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    value = value or ""
    if len(value) > MAX_OUTPUT_CHARS:
        value = value[: MAX_OUTPUT_CHARS - 24] + "\n... [output truncated]"
    return value


def _require_name(kwargs, name):
    value = str(_require_value(kwargs, name))
    if value.startswith("-"):
        raise ValueError(f"Rejected by isolation policy: invalid {name} name")
    return value


def _require_value(kwargs, name):
    value = kwargs.get(name)
    if value is None or value == "":
        raise ValueError(f"{name} is required")
    return value


def _split_csv(value):
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def _compose_args(action, kwargs):
    compose_file = _require_value(kwargs, "compose_file")
    project_dir = kwargs.get("project_dir")
    project_name = kwargs.get("project_name")
    args = ["compose"]
    if project_dir:
        args.extend(["--project-directory", project_dir])
    args.extend(["-f", compose_file])
    if project_name:
        args.extend(["-p", project_name])

    if action == "compose_up":
        args.append("up")
        if kwargs.get("detach", True):
            args.append("-d")
        if kwargs.get("build"):
            args.append("--build")
        if kwargs.get("wait"):
            args.append("--wait")
        if kwargs.get("remove_orphans"):
            args.append("--remove-orphans")
        args.extend(_split_csv(kwargs.get("services")))
    elif action == "compose_ps":
        args.extend(["ps", "--all"])
    elif action == "compose_logs":
        args.append("logs")
        if kwargs.get("tail") is not None:
            args.extend(["--tail", str(kwargs["tail"])])
        args.extend(_split_csv(kwargs.get("services")))
    elif action == "compose_config":
        args.append("config")
    elif action == "compose_down":
        args.append("down")
        if kwargs.get("remove_orphans"):
            args.append("--remove-orphans")
        if kwargs.get("remove_volumes"):
            args.append("--volumes")
    else:
        raise ValueError(f"Unknown action: {action}")
    return args

def _build_docker_base_cmd(kwargs):
    cmd = ["docker"]
    connection_string = kwargs.get("connection_string")
    context_name = kwargs.get("context_name")
    
    if context_name:
        cmd.extend(["--context", context_name])
    elif connection_string:
        cmd.extend(["-H", connection_string])
        if kwargs.get("tls_verify"):
            cmd.append("--tlsverify")
        for option, field in (
            ("--tlscacert", "tls_ca_cert"),
            ("--tlscert", "tls_cert"),
            ("--tlskey", "tls_key"),
        ):
            if kwargs.get(field):
                cmd.extend([option, kwargs[field]])
            
    return cmd

def _run_subprocess(cmd, timeout=DEFAULT_TIMEOUT_SECONDS):
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, check=True, timeout=timeout, env=_child_env()
        )
        return {
            "success": True,
            "output": _text(result.stdout),
            "stderr": _text(result.stderr),
            "exit_code": result.returncode,
        }
    except subprocess.CalledProcessError as e:
        return {
            "success": False,
            "error": _text(e.stderr or e.stdout or str(e)),
            "output": _text(e.stdout),
            "stderr": _text(e.stderr),
            "exit_code": e.returncode,
        }
    except subprocess.TimeoutExpired as e:
        return {
            "success": False,
            "error": f"Docker command timed out after {timeout} seconds",
            "output": _text(e.stdout),
            "stderr": _text(e.stderr),
        }
    except FileNotFoundError:
        return {
            "success": False,
            "error": "Docker CLI is not installed or not on PATH. Install docker-cli in the Huf runtime or use ssh_connection for a remote Docker host.",
            "output": "",
            "stderr": "",
        }

def _run_via_ssh_connection(ssh_connection, cmd_str, timeout=DEFAULT_TIMEOUT_SECONDS):
    from huf.ai.tools.ssh_execution import _connect_transport, _run_exec_over_transport
    
    doc = frappe.get_doc("SSH Connection", ssh_connection)
    limits = {
        "connection_timeout_seconds": 10,
        "execution_timeout_seconds": min(timeout, MAX_TIMEOUT_SECONDS),
        "stdout_max_bytes": 1048576,
        "stderr_max_bytes": 1048576,
        "combined_output_max_bytes": 2097152,
    }
    transport, fingerprint, host_key_type = _connect_transport(doc, limits)
    try:
        res = _run_exec_over_transport(transport, cmd_str, limits, fingerprint, host_key_type)
        if res.exit_code == 0:
            return {"success": True, "output": res.stdout, "stderr": res.stderr, "exit_code": 0}
        else:
            return {
                "success": False,
                "error": res.stderr or f"Exit code {res.exit_code}",
                "output": res.stdout,
                "stderr": res.stderr,
                "exit_code": res.exit_code,
            }
    finally:
        transport.close()

def _check_image_allowlist(image, strict):
    """Strict mode: when ``huf_docker_image_allowlist`` is configured the image must be on it."""
    if not strict or not image:
        return None
    try:
        allowlist = frappe.conf.get("huf_docker_image_allowlist")
    except Exception:
        allowlist = None
    if not isinstance(allowlist, (list, tuple)) or not allowlist:
        return None
    if image not in allowlist:
        return "Rejected by isolation policy: image is not in the docker image allowlist"
    return None


def _check_compose_policy(kwargs, up_args, ssh_connection, timeout):
    """Render `docker compose config --format json` and enforce the policy; (error or None, config)."""
    from huf.ai.runtime.isolation import reject_compose_config

    # Reuse the global compose flags (project dir, -f, -p) of the up command.
    base = up_args[: up_args.index("up")] + ["config", "--format", "json"]
    try:
        if ssh_connection:
            result = _run_via_ssh_connection(ssh_connection, "docker " + shlex.join(base), timeout=timeout)
        else:
            result = _run_subprocess(_build_docker_base_cmd({}) + base, timeout=timeout)
        if not result.get("success"):
            return "compose config is not renderable", None
        config = json.loads(result.get("output") or "")
    except Exception:
        return "compose config is not renderable", None
    return reject_compose_config(config), config


def _check_ssh_connection(agent_doc, ssh_connection):
    """Apply the SSH tool's gate (capability, agent allowlist, enabled, pinned host key); None if OK."""
    from huf.ai.tools.ssh_execution import _validate_agent_connection_for_user

    if agent_doc is None:
        return "Rejected by isolation policy: ssh_connection requires an agent context"
    try:
        _validate_agent_connection_for_user(agent_doc, ssh_connection, frappe.session.user)
    except (frappe.PermissionError, frappe.ValidationError) as exc:
        return f"Rejected by isolation policy: {exc}"
    return None


def _agent_profile(agent_doc):
    name = getattr(agent_doc, "execution_profile", None) if agent_doc is not None else None
    if not name:
        return None
    try:
        return frappe.get_doc("Execution Profile", name)
    except Exception:
        return None


def handle_action(**kwargs):
    """Run a docker action inside a ``docker_exec`` trace span (action/exit status only, no argv)."""
    from huf.ai.observability.spans import recorded_span

    attrs = {"action": kwargs.get("action"), "via_ssh": bool(kwargs.get("ssh_connection")),
             "profile": getattr(kwargs.get("agent_doc"), "execution_profile", None)}
    with recorded_span("docker_exec", f"docker.{kwargs.get('action') or 'unknown'}", attrs) as span:
        result = _handle_action(**kwargs)
        if isinstance(result, dict):
            span.set_attr("exit_status", result.get("exit_code", 0 if result.get("success") else None))
            if not result.get("success"):
                span.set_status("error")
        return result


def _handle_action(**kwargs):
    # ``agent_doc`` is injected by the trusted tool builder (sdk_tools), never the model.
    agent_doc = kwargs.pop("agent_doc", None)
    from huf.ai.runtime.isolation import (
        KIND_DOCKER_CLI,
        IsolationTierError,
        assert_tier,
        enforcement_enabled,
        wrapper_strict,
    )

    strict = wrapper_strict()
    try:
        assert_tier(
            _agent_profile(agent_doc),
            KIND_DOCKER_CLI,
            enforce=True if strict else None,
            context={"tool": "docker_execution", "strict": strict},
        )
    except IsolationTierError as exc:
        return {"success": False, "error": str(exc)}
    action = kwargs.get("action")
    ssh_connection = kwargs.get("ssh_connection")
    if any(kwargs.get(f) for f in _ENDPOINT_FIELDS):
        return {"success": False, "error": "Rejected by isolation policy: docker endpoint overrides "
                "(connection_string, context_name, tls_*) are not accepted; use an allowlisted ssh_connection"}
    if ssh_connection:
        denied = _check_ssh_connection(agent_doc, ssh_connection)
        if denied:
            return {"success": False, "error": denied}
    if (action in DESTRUCTIVE_ACTIONS or action in COMPOSE_DESTRUCTIVE_ACTIONS) and not kwargs.get("confirm_destructive"):
        return {
            "success": False,
            "error": f"{action} requires confirm_destructive=true",
        }

    try:
        args = []
        if action in {"compose_up", "compose_ps", "compose_logs", "compose_config", "compose_down"}:
            args = _compose_args(action, kwargs)
        elif action == "list_containers":
            args = ["ps", "-a", "--format", "{{json .}}"]
        elif action == "list_images":
            args = ["images", "--format", "{{json .}}"]
        elif action == "inspect_container":
            args = ["inspect", _require_name(kwargs, "container")]
        elif action == "logs":
            args = ["logs", _require_name(kwargs, "container")]
            tail = kwargs.get("tail")
            args.extend(["--tail", str(DEFAULT_LOG_TAIL if tail is None else tail)])
        elif action == "stop_container":
            args = ["stop", _require_name(kwargs, "container")]
        elif action == "start_container":
            args = ["start", _require_name(kwargs, "container")]
        elif action == "restart_container":
            args = ["restart", _require_name(kwargs, "container")]
        elif action == "remove_container":
            args = ["rm", "-f", _require_name(kwargs, "container")]
        elif action == "pull_image":
            args = ["pull", _require_name(kwargs, "image")]
        elif action == "run_container":
            args = ["run", "-d"]
            if kwargs.get("name"):
                args.extend(["--name", kwargs["name"]])
            if kwargs.get("ports"):
                for port in _split_csv(kwargs["ports"]):
                    args.extend(["-p", port])
            if kwargs.get("environment"):
                for env in _split_csv(kwargs["environment"]):
                    if "=" not in env or env.startswith("="):
                        raise ValueError("Rejected by isolation policy: environment entries must be NAME=value")
                    args.extend(["-e", env])
            if kwargs.get("volumes"):
                for volume in _split_csv(kwargs["volumes"]):
                    args.extend(["-v", volume])
            if kwargs.get("network"):
                args.extend(["--network", kwargs["network"]])
            if kwargs.get("workdir"):
                args.extend(["--workdir", kwargs["workdir"]])
            if kwargs.get("user"):
                args.extend(["--user", kwargs["user"]])
            if kwargs.get("memory"):
                args.extend(["--memory", kwargs["memory"]])
            if kwargs.get("cpus"):
                args.extend(["--cpus", str(kwargs["cpus"])])
            if kwargs.get("auto_remove"):
                args.append("--rm")
            args.append(_require_name(kwargs, "image"))
            if kwargs.get("command"):
                args.extend(shlex.split(kwargs["command"]))
        elif action == "exec_container":
            args = ["exec"]
            if kwargs.get("privileged"):
                args.append("--privileged")
            if kwargs.get("user"):
                args.extend(["--user", str(kwargs["user"])])
            if kwargs.get("workdir"):
                args.extend(["--workdir", kwargs["workdir"]])
            container_idx = len(args)
            args.append(_require_name(kwargs, "container"))
            args.extend(shlex.split(_require_value(kwargs, "command")))
        else:
            return {"success": False, "error": f"Unknown action: {action}"}
    except (TypeError, ValueError) as exc:
        return {"success": False, "error": str(exc)}

    try:
        timeout = min(
            max(int(kwargs.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)), 1),
            MAX_TIMEOUT_SECONDS,
        )
    except (TypeError, ValueError):
        return {"success": False, "error": "timeout_seconds must be an integer"}

    if action not in {
        "compose_up", "compose_ps", "compose_logs", "compose_config", "compose_down",
        "list_containers", "list_images", "inspect_container", "logs",
        "stop_container", "start_container", "restart_container",
        "remove_container", "pull_image", "run_container", "exec_container",
    }:
        return {"success": False, "error": f"Unknown action: {action}"}

    if action in ("run_container", "pull_image"):
        image_error = _check_image_allowlist(kwargs.get("image"), strict)
        if image_error:
            return {"success": False, "error": image_error}

    if action == "run_container":
        from huf.ai.runtime.isolation import is_hard_block, reject_docker_args

        reason = reject_docker_args(args, tool_policy=True)
        if reason:
            # docker.sock / host-root / --privileged stay blocked even with strict=0.
            if strict or enforcement_enabled() or is_hard_block(reason):
                return {"success": False, "error": f"Rejected by isolation policy: {reason}"}
            frappe.logger("huf").warning(f"[isolation-tier] WARN docker argv: {reason}")
            frappe.log_error(title="Huf docker argv hardening (strict=0, warn-only)", message=reason)

    if action == "exec_container":
        from huf.ai.runtime.isolation import reject_exec_args

        reason = reject_exec_args(args[1:container_idx])
        if reason:
            return {"success": False, "error": f"Rejected by isolation policy: {reason}"}

    compose_config = None
    if action == "compose_up":
        # Fail closed: render the effective config and apply the run policy per service.
        compose_error, compose_config = _check_compose_policy(kwargs, args, ssh_connection, timeout)
        if compose_error:
            return {"success": False, "error": f"Rejected by isolation policy: {compose_error}"}

    from huf.ai.tools.execution import docker_approval

    if docker_approval.needs_approval(action, kwargs, compose_config) and not docker_approval.is_approved():
        return docker_approval.park(action, kwargs, agent_doc)

    if ssh_connection:
        cmd_str = "docker " + shlex.join(args)
        result = _run_via_ssh_connection(ssh_connection, cmd_str, timeout=timeout)
    else:
        cmd = _build_docker_base_cmd({}) + args
        result = _run_subprocess(cmd, timeout=timeout)

    if result.get("success") and result.get("stderr"):
        result["output"] = (result.get("output") or "") + result["stderr"]

    # Attempt to parse json for list commands
    if result["success"] and action in ("list_containers", "list_images"):
        lines = result["output"].strip().split("\n")
        parsed = []
        for line in lines:
            if line.strip():
                try:
                    parsed.append(json.loads(line))
                except Exception:
                    parsed.append(line)
        result["output"] = parsed
        
    if result["success"] and action == "inspect_container":
        try:
            result["output"] = json.loads(result["output"])
        except Exception:
            pass
            
    return result
