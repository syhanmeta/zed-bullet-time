"""Minimal ComfyUI HTTP client (stdlib urllib only).

Talks to a stock ComfyUI server (``python main.py --listen``):

    GET  /system_stats                 server / GPU info (used as a reachability probe)
    GET  /object_info[/<NodeClass>]    node definitions, incl. installed model names
    POST /upload/image                 multipart upload into ComfyUI/input/
    POST /prompt                       queue an API-format workflow -> prompt_id
    GET  /history/<prompt_id>          {} until finished, then outputs + status
    GET  /view?filename=&subfolder=&type=   download an output image

Every failure a user can hit is raised as :class:`ComfyError` with an
actionable message (the CLI prints it and exits with code 2).
"""
from __future__ import annotations

import http.client
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_URL = "http://127.0.0.1:8188"


class ComfyError(Exception):
    """A user-facing ComfyUI problem (unreachable, rejected workflow, missing model...)."""

    def __init__(self, message: str, payload: Any = None, status: Optional[int] = None):
        super().__init__(message)
        self.payload = payload
        self.status = status


class _HTTPStatus(Exception):
    def __init__(self, status: int, body: bytes):
        super().__init__(status)
        self.status = status
        self.body = body


def _is_loopback(host: str) -> bool:
    return host in ("localhost", "::1") or host.startswith("127.")


def format_prompt_error(payload: Any) -> str:
    """Human-readable text for a /prompt HTTP 400 body ({"error": ..., "node_errors": ...})."""
    if not isinstance(payload, dict):
        return "ComfyUI rejected the workflow: %s" % (payload,)
    err = payload.get("error")
    if isinstance(err, dict):
        msg = err.get("message") or err.get("type") or "invalid prompt"
        details = err.get("details")
    else:
        msg, details = (err or "invalid prompt"), None
    lines = ["ComfyUI rejected the workflow: %s%s" % (msg, " (%s)" % details if details else "")]
    node_errors = payload.get("node_errors") or {}
    for nid in sorted(node_errors, key=lambda k: (len(str(k)), str(k))):
        ne = node_errors[nid] or {}
        ct = ne.get("class_type", "?")
        for e in ne.get("errors", []) or []:
            text = e.get("message") or e.get("type") or "error"
            if e.get("details"):
                text += ": %s" % e["details"]
            lines.append("  node %s (%s): %s" % (nid, ct, text))
    return "\n".join(lines)


def _combo_options(spec: Any) -> Optional[List[str]]:
    """Choices of a COMBO input from /object_info.

    Legacy (V1) nodes: ``[["a.ckpt", "b.safetensors"], {...}]``; V3-schema nodes:
    ``["COMBO", {"options": [...], ...}]``.
    verified: ComfyUI comfy_api/latest/_io.py ``add_to_dict_v1`` emits ``(i.get_io_type(), as_dict)``
    with io_type "COMBO" and ``as_dict()["options"]``; nodes.py loaders still use the V1 list form.
    """
    if not isinstance(spec, (list, tuple)) or not spec:
        return None
    first = spec[0]
    if isinstance(first, (list, tuple)):
        return [str(v) for v in first]
    if first == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict):
        return [str(v) for v in spec[1].get("options", []) or []]
    return None


def _basename(name: str) -> str:
    return name.replace("\\", "/").rsplit("/", 1)[-1]


class ComfyClient:
    def __init__(self, base_url: str = DEFAULT_URL, timeout: float = 30, poll_s: float = 0.5,
                 client_id: Optional[str] = None):
        url = (base_url or DEFAULT_URL).strip().rstrip("/")
        if "://" not in url:
            url = "http://" + url
        self.base_url = url
        self.timeout = float(timeout)
        self.poll_s = float(poll_s)
        self.client_id = client_id or uuid.uuid4().hex
        self._object_info: Optional[Dict[str, Any]] = None
        host = urllib.parse.urlsplit(url).hostname or ""
        # never route a local ComfyUI through a system HTTP proxy
        handlers = [urllib.request.ProxyHandler({})] if _is_loopback(host) else []
        self._opener = urllib.request.build_opener(*handlers)

    # ------------------------------------------------------------- transport
    def _unreachable(self, reason: Any) -> ComfyError:
        return ComfyError(
            "ComfyUI is not reachable at %s - start it (python main.py --listen) or pass --server URL"
            " (%s)" % (self.base_url, reason)
        )

    def _request(self, method: str, path: str, data: Optional[bytes] = None,
                 headers: Optional[Dict[str, str]] = None) -> bytes:
        req = urllib.request.Request(self.base_url + path, data=data, method=method,
                                     headers=headers or {})
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:  # must come before URLError (subclass)
            try:
                body = e.read()
            except Exception:  # pragma: no cover - broken connection while reading the error
                body = b""
            finally:
                e.close()
            raise _HTTPStatus(e.code, body)
        except urllib.error.URLError as e:
            reason = e.reason
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise ComfyError("ComfyUI at %s did not answer within %.0f s" % (self.base_url, self.timeout))
            raise self._unreachable(reason)
        except (socket.timeout, TimeoutError):
            raise ComfyError("ComfyUI at %s did not answer within %.0f s" % (self.base_url, self.timeout))
        except (ConnectionError, OSError, http.client.HTTPException) as e:
            raise self._unreachable(e)

    def _json(self, method: str, path: str, payload: Any = None) -> Any:
        data, headers = None, {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            body = self._request(method, path, data, headers)
        except _HTTPStatus as e:
            raise ComfyError("HTTP %d from %s%s: %s" % (e.status, self.base_url, path,
                                                       e.body[:500].decode("utf-8", "replace")),
                             status=e.status)
        try:
            return json.loads(body.decode("utf-8") or "null")
        except ValueError:
            raise ComfyError("unexpected (non-JSON) answer from %s%s - is this really ComfyUI?"
                             % (self.base_url, path))

    # ------------------------------------------------------------------ API
    def system_stats(self) -> Dict[str, Any]:
        return self._json("GET", "/system_stats")

    def object_info(self, node_class: Optional[str] = None) -> Dict[str, Any]:
        if node_class:
            return self._json("GET", "/object_info/" + urllib.parse.quote(node_class, safe=""))
        if self._object_info is None:
            self._object_info = self._json("GET", "/object_info")
        return self._object_info

    def upload_image(self, data_or_path, name: str, overwrite: bool = True, subfolder: str = "") -> str:
        """Upload a PNG into ComfyUI's input folder; returns the name to put in LoadImage.

        verified: server.py image_upload reads form fields image/overwrite ("true"|"1")/type/subfolder,
        renames clashes to "name (N).ext" and answers {"name", "subfolder", "type"}; LoadImage resolves
        "sub/name.png" via folder_paths.get_annotated_filepath and its VALIDATE_INPUTS skips the
        combo-list check, so freshly uploaded names are accepted.
        """
        if isinstance(data_or_path, (bytes, bytearray)):
            data = bytes(data_or_path)
        else:
            data = Path(data_or_path).read_bytes()
        boundary = "----btcomfy" + uuid.uuid4().hex
        parts: List[bytes] = []

        def field(key: str, value: str) -> None:
            parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                          % (boundary, key, value)).encode("utf-8"))

        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"%s\"\r\n"
                      "Content-Type: image/png\r\n\r\n" % (boundary, name)).encode("utf-8"))
        parts.append(data + b"\r\n")
        field("overwrite", "true" if overwrite else "false")
        field("type", "input")
        field("subfolder", subfolder or "")
        parts.append(("--%s--\r\n" % boundary).encode("utf-8"))
        body = b"".join(parts)
        headers = {"Content-Type": "multipart/form-data; boundary=%s" % boundary}
        try:
            raw = self._request("POST", "/upload/image", body, headers)
        except _HTTPStatus as e:
            raise ComfyError("image upload failed (HTTP %d): %s"
                             % (e.status, e.body[:300].decode("utf-8", "replace")), status=e.status)
        try:
            resp = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise ComfyError("unexpected answer to /upload/image from %s" % self.base_url)
        stored = str(resp.get("name") or name)
        sub = str(resp.get("subfolder") or "")
        return "%s/%s" % (sub, stored) if sub else stored

    def queue_prompt(self, workflow: Dict[str, Any], client_id: Optional[str] = None) -> str:
        payload = {"prompt": workflow, "client_id": client_id or self.client_id}
        try:
            body = self._request("POST", "/prompt", json.dumps(payload).encode("utf-8"),
                                 {"Content-Type": "application/json"})
        except _HTTPStatus as e:
            try:
                details = json.loads(e.body.decode("utf-8"))
            except ValueError:
                details = e.body.decode("utf-8", "replace")
            # verified: server.py post_prompt -> json_response({"error": valid[1], "node_errors": valid[3]},
            # status=400); error = {type, message, details, extra_info}, node_errors[id] =
            # {errors, dependent_outputs, class_type} (execution.py validate_prompt)
            if e.status == 400:
                raise ComfyError(format_prompt_error(details), payload=details, status=400)
            raise ComfyError("HTTP %d from /prompt: %s" % (e.status, details), payload=details, status=e.status)
        try:
            resp = json.loads(body.decode("utf-8"))
        except ValueError:
            raise ComfyError("unexpected answer to /prompt from %s" % self.base_url)
        if not isinstance(resp, dict):
            raise ComfyError("unexpected answer to /prompt from %s: %r" % (self.base_url, resp))
        pid = resp.get("prompt_id")
        if not pid:
            if resp.get("node_errors"):
                raise ComfyError(format_prompt_error(resp), payload=resp)
            raise ComfyError("ComfyUI did not return a prompt_id: %r" % (resp,), payload=resp)
        # A 200 answer means the prompt IS queued; non-empty node_errors then only list outputs that
        # ComfyUI dropped (validate_prompt returns valid=True if at least one output passed). Raising
        # here would leave the queued job running unseen, so keep going and let wait()/run() judge.
        return str(pid)

    @staticmethod
    def _execution_error_text(prompt_id: str, status: Dict[str, Any]) -> str:
        lines = ["ComfyUI failed to execute prompt %s" % prompt_id]
        for msg in status.get("messages") or []:
            if not isinstance(msg, (list, tuple)) or len(msg) < 2:
                continue
            event, data = msg[0], msg[1] if isinstance(msg[1], dict) else {}
            if event == "execution_error":
                lines.append("  node %s (%s): %s: %s" % (
                    data.get("node_id", "?"), data.get("node_type", "?"),
                    data.get("exception_type", "error"), data.get("exception_message", "").strip()))
            elif event == "execution_interrupted":
                lines.append("  execution was interrupted (node %s)" % data.get("node_id", "?"))
        if len(lines) == 1:
            lines.append("  (no details; see the ComfyUI console)")
        return "\n".join(lines)

    def wait(self, prompt_id: str, poll_s: Optional[float] = None, timeout_s: float = 600) -> Dict[str, Any]:
        """Poll /history until the prompt finished; returns its history entry.

        Entry layout: {"prompt": [...], "outputs": {node_id: {"images": [{filename, subfolder, type}]}},
        "status": {"status_str": "success"|"error", "completed": bool, "messages": [[event, data], ...]}}.
        verified: execution.py PromptQueue.task_done (history entry written only when the prompt
        finished; status = ExecutionStatus(status_str, completed, messages)._asdict()), execution_error
        data keys node_id/node_type/exception_type/exception_message; nodes.py SaveImage returns
        {"ui": {"images": [{"filename", "subfolder", "type"}]}}, one file per batch item, in order.
        """
        poll = self.poll_s if poll_s is None else float(poll_s)
        t0 = time.monotonic()
        while True:
            hist = self._json("GET", "/history/" + urllib.parse.quote(prompt_id, safe=""))
            entry = hist.get(prompt_id) if isinstance(hist, dict) else None
            if entry:
                status = entry.get("status") or {}
                st = status.get("status_str")
                if st == "error":
                    raise ComfyError(self._execution_error_text(prompt_id, status), payload=entry)
                if status.get("completed") or st == "success" or (not status and entry.get("outputs")):
                    return entry
            if time.monotonic() - t0 > timeout_s:
                raise ComfyError("timed out after %.0f s waiting for ComfyUI prompt %s (still queued or "
                                 "running? check the ComfyUI console)" % (timeout_s, prompt_id))
            time.sleep(poll)

    @staticmethod
    def output_files(history_entry: Dict[str, Any], key: str = "images") -> List[Dict[str, str]]:
        out: List[Dict[str, str]] = []
        outputs = history_entry.get("outputs") or {}
        for nid in sorted(outputs, key=lambda k: (len(str(k)), str(k))):
            for item in (outputs[nid] or {}).get(key, []) or []:
                if isinstance(item, dict) and item.get("filename"):
                    out.append({"filename": str(item.get("filename", "")),
                                "subfolder": str(item.get("subfolder", "") or ""),
                                "type": str(item.get("type", "output") or "output")})
        return out

    @classmethod
    def output_images(cls, history_entry: Dict[str, Any]) -> List[Dict[str, str]]:
        return cls.output_files(history_entry, "images")

    def download(self, img: Dict[str, str]) -> bytes:
        q = urllib.parse.urlencode({"filename": img["filename"], "subfolder": img.get("subfolder", ""),
                                    "type": img.get("type", "output")})
        try:
            return self._request("GET", "/view?" + q)
        except _HTTPStatus as e:
            raise ComfyError("could not download %s from ComfyUI (HTTP %d)" % (img["filename"], e.status),
                             status=e.status)

    def run(self, workflow: Dict[str, Any], timeout_s: float = 600) -> List[bytes]:
        """Queue ``workflow``, wait for it, return every output image as PNG bytes."""
        pid = self.queue_prompt(workflow)
        entry = self.wait(pid, timeout_s=timeout_s)
        images = self.output_images(entry)
        if not images:
            raise ComfyError("ComfyUI finished prompt %s but it produced no images" % pid)
        return [self.download(img) for img in images]

    def run_outputs(self, workflow: Dict[str, Any], timeout_s: float = 600) -> Dict[str, List[Dict[str, Any]]]:
        """Queue ``workflow``, wait for it, and download both ``images`` and ``3d`` outputs."""
        pid = self.queue_prompt(workflow)
        entry = self.wait(pid, timeout_s=timeout_s)
        out: Dict[str, List[Dict[str, Any]]] = {"images": [], "3d": []}
        for key in ("images", "3d"):
            for item in self.output_files(entry, key):
                out[key].append({"filename": item["filename"], "bytes": self.download(item)})
        if not out["images"] and not out["3d"]:
            raise ComfyError("ComfyUI finished prompt %s but it produced no image or 3D outputs" % pid)
        return out

    # --------------------------------------------------------------- checks
    def check_nodes(self, workflow: Dict[str, Any]) -> None:
        available = self.object_info()
        missing = sorted({str(n.get("class_type")) for n in workflow.values()} - set(available))
        if missing:
            raise ComfyError(
                "ComfyUI at %s is missing node type(s): %s. Update ComfyUI (git pull, or ComfyUI-Manager > "
                "Update ComfyUI) or install the custom nodes that provide them."
                % (self.base_url, ", ".join(missing)))

    _MODEL_DIRS = {
        "CheckpointLoaderSimple": "ComfyUI/models/checkpoints/",
        "ImageOnlyCheckpointLoader": "ComfyUI/models/checkpoints/",
        "INPAINT_LoadInpaintModel": "ComfyUI/models/inpaint/",
        "UNETLoader": "ComfyUI/models/diffusion_models/",
        "DualCLIPLoader": "ComfyUI/models/text_encoders/",
        "VAELoader": "ComfyUI/models/vae/",
        "CLIPVisionLoader": "ComfyUI/models/clip_vision/",
        "LoadMoGeModel": "ComfyUI/models/geometry_estimation/",
        "LoadDA3Model": "ComfyUI/models/geometry_estimation/",
        "LoadBackgroundRemovalModel": "ComfyUI/models/background_removal/",
        "SAM3DBody_Loader": "ComfyUI/models/detection/",
    }

    def check_model(self, loader_class: str, input_name: str, model_name: str) -> str:
        """Ensure ``model_name`` is installed for ``loader_class``; returns the exact name to use.

        A bare file name also matches a unique entry in a sub-folder (``SD15\\x.ckpt``; verified:
        folder_paths.recursive_search lists sub-folder files with os.path.relpath, i.e. with "\\" on
        Windows).
        """
        info = self.object_info(loader_class).get(loader_class)
        if not info:
            raise ComfyError("ComfyUI at %s has no %s node - update ComfyUI" % (self.base_url, loader_class))
        try:
            spec = info["input"]["required"][input_name]
        except (KeyError, TypeError):
            raise ComfyError("unexpected /object_info layout for %s.%s" % (loader_class, input_name))
        options = _combo_options(spec) or []
        if model_name in options:
            return model_name
        same = [o for o in options if _basename(o) == _basename(model_name)]
        if len(same) == 1:
            return same[0]
        avail = ", ".join(options) if options else "(none installed)"
        model_dir = self._MODEL_DIRS.get(loader_class, "ComfyUI/models/")
        raise ComfyError(
            "model '%s' is not installed in ComfyUI (%s.%s). Available: %s.\n"
            "Download it into %s (then refresh/restart ComfyUI) or pass --ckpt NAME."
            % (model_name, loader_class, input_name, avail, model_dir))

