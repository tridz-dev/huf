# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Branch-output aggregation operations for the graph transform registry."""

from __future__ import annotations

from typing import Any


def _is_non_empty(value: Any) -> bool:
	return value is not None and value != "" and value != [] and value != {}


def bind_agg_ops(result_cls, check_rows, check_bytes, err_bad_input: str) -> dict[str, Any]:
	"""Bind transform result/limit helpers to pure aggregation ops."""

	def op_coalesce_non_empty(input: dict, limits: Any):
		values = input.get("values")
		if not isinstance(values, list):
			return result_cls.failure(
				err_bad_input, "coalesce_non_empty requires values: list", "coalesce_non_empty"
			)
		if err := check_rows(values, limits, "coalesce_non_empty"):
			return err
		for v in values:
			if _is_non_empty(v):
				if err := check_bytes(v, limits, "coalesce_non_empty"):
					return err
				return result_cls.success(v)
		return result_cls.success(None)

	def op_concat_lists(input: dict, limits: Any):
		lists = input.get("lists")
		if not isinstance(lists, list) or any(not isinstance(item, list) for item in lists):
			return result_cls.failure(
				err_bad_input, "concat_lists requires lists: list of lists", "concat_lists"
			)
		if err := check_rows(lists, limits, "concat_lists"):
			return err
		out: list[Any] = []
		for item in lists:
			out.extend(item)
			if err := check_rows(out, limits, "concat_lists"):
				return err
		if err := check_bytes(out, limits, "concat_lists"):
			return err
		return result_cls.success(out)

	def op_merge_object(input: dict, limits: Any):
		objects = input.get("objects")
		if not isinstance(objects, list) or any(not isinstance(obj, dict) for obj in objects):
			return result_cls.failure(
				err_bad_input, "merge_object requires objects: list of dicts", "merge_object"
			)
		if err := check_rows(objects, limits, "merge_object"):
			return err
		strategy = input.get("strategy")
		if strategy is None:
			strategy = "last_wins"
		if strategy not in ("last_wins", "first_wins"):
			return result_cls.failure(
				err_bad_input,
				"merge_object strategy must be 'last_wins' or 'first_wins'",
				"merge_object",
			)
		out: dict[str, Any] = {}
		if strategy == "last_wins":
			for obj in objects:
				out.update(obj)
		else:
			for obj in objects:
				for k, v in obj.items():
					out.setdefault(k, v)
		if err := check_bytes(out, limits, "merge_object"):
			return err
		return result_cls.success(out)

	def op_branch_map(input: dict, limits: Any):
		mappings = input.get("mappings")
		if not isinstance(mappings, dict):
			return result_cls.failure(
				err_bad_input, "branch_map requires mappings: dict of key -> list", "branch_map"
			)
		if err := check_rows(list(mappings.keys()), limits, "branch_map"):
			return err
		out: dict[str, Any] = {}
		for k, candidates in mappings.items():
			if not isinstance(k, str) or not isinstance(candidates, list):
				return result_cls.failure(
					err_bad_input, "branch_map mappings must be str -> list", "branch_map"
				)
			if err := check_rows(candidates, limits, "branch_map"):
				return err
			chosen = None
			for v in candidates:
				if v is not None:
					chosen = v
					break
			out[k] = chosen
		if err := check_bytes(out, limits, "branch_map"):
			return err
		return result_cls.success(out)

	return {
		"coalesce_non_empty": op_coalesce_non_empty,
		"concat_lists": op_concat_lists,
		"merge_object": op_merge_object,
		"branch_map": op_branch_map,
	}
