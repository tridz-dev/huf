import { LAYOUT_FIELD_TYPES } from '@/data/fieldTypes';
import type { DataTableFieldDef } from '@/types/dataTable.types';

// Standard columns, plus the names the server rejects because the record class already uses
// them (see get_fieldname_clash in validators.py, which is the authority).
export const RESERVED_FIELDNAMES: ReadonlySet<string> = new Set(`
	add_comment add_seen add_tag add_viewed append apply_fieldlevel_read_permissions as_dict
	as_json autoname cancel cast check_docstatus_transition check_if_latest check_if_locked
	check_no_back_links_exist check_permission clear_cache copy_attachments_from_amended_from
	copy_with_fieldlevel_read_permissions
	creation db_get db_insert db_set db_update db_update_all deferred_insert delete delete_key
	discard docstatus doctype dont_update_if_missing extend file_list flags get
	get_all_children get_assigned_users get_db_value get_doc_before_save
	get_document_share_key get_field_name_by_key_name get_formatted get_invalid_links
	get_label_from_fieldname get_latest get_liked_by get_onload get_parentfield_of_doctype
	get_password get_permissions get_permlevel_access get_signature get_table_field_doctype
	get_tags get_title get_url get_valid_columns get_valid_dict get_value
	get_value_before_save get_virtual_field_value getone has_permission
	has_permlevel_access_to has_value_changed hook idx in_format_data init_child_tables
	init_from_dict init_valid_columns insert is_child_table_same is_dummy_password is_locked is_new
	is_print_hide is_whitelisted load_children_from_db load_doc_before_save load_from_db lock
	log_error mask_fields meta modified modified_by name notify_update owner parent parent_doc
	parentfield parenttype permitted_fieldnames precision queue_action raise_no_permission_to
	reload remove remove_tag remove_unpicklable_values rename reset_computed_child_tables
	reset_seen reset_values_if_no_permlevel_access round_floats_in run_before_save_methods
	run_method run_notifications run_post_save_methods run_trigger save save_version set
	set_docstatus set_fetch_from_value set_name_in_children set_new_name set_onload
	set_parent_in_children set_title_field set_user_and_timestamp set_workflow_state_on_cancel
	show_unique_validation_message submit throw_length_exceeded_error unlock update
	update_child_table update_children update_if_missing update_modified update_single
	validate_amended_from validate_from_to_dates validate_higher_perm_levels
	validate_set_only_once validate_table_has_rows validate_update_after_submit validate_value
	validate_workflow
`.trim().split(/\s+/));

/**
 * Derive a fieldname from a label. ONLY for fields created in this session:
 * the fieldname of a field that already exists in the database is the column
 * name, so changing it would orphan the column and its data.
 */
export function deriveFieldname(label: string, taken: ReadonlySet<string>, fallback: string): string {
	let name = label
		.toLowerCase()
		.replace(/[^a-z0-9\s]/g, '')
		.replace(/\s+/g, '_')
		.replace(/_+/g, '_')
		.replace(/^_|_$/g, '');
	if (!name) return fallback;
	if (RESERVED_FIELDNAMES.has(name)) name = `${name}_field`;
	let candidate = name;
	for (let i = 2; taken.has(candidate); i++) candidate = `${name}_${i}`;
	return candidate;
}

/** Fieldname -> fieldtype for fields as loaded from the server. */
export type OriginalFields = Readonly<Record<string, string>>;

export function isExistingField(field: DataTableFieldDef, original: OriginalFields): boolean {
	return Object.prototype.hasOwnProperty.call(original, field.fieldname);
}

/** Deleting an existing data field removes a column with data; layout fields hold none. */
export function needsDeleteConfirm(field: DataTableFieldDef, original: OriginalFields): boolean {
	return isExistingField(field, original) && !LAYOUT_FIELD_TYPES.includes(field.fieldtype);
}

export interface FieldErrors { label?: string; options?: string }
export interface BuilderErrors {
	tableName?: string;
	noFields?: string;
	fields: Record<number, FieldErrors>;
	firstFieldIndex: number | null;
	count: number;
}

export function validateBuilder(
	tableName: string,
	fields: DataTableFieldDef[],
	original: OriginalFields = {},
): BuilderErrors {
	const out: BuilderErrors = { fields: {}, firstFieldIndex: null, count: 0 };
	if (!tableName.trim()) { out.tableName = 'Give the table a name.'; out.count++; }
	let dataFields = 0;
	fields.forEach((f, i) => {
		if (LAYOUT_FIELD_TYPES.includes(f.fieldtype)) return;
		dataFields++;
		const e: FieldErrors = {};
		if (!f.label?.trim()) e.label = 'Give this field a name.';
		else if (RESERVED_FIELDNAMES.has(f.fieldname)) {
			e.label = isExistingField(f, original)
				? `The internal name "${f.fieldname}" is reserved. Remove this field and add it again; values stored in it will no longer be shown.`
				: `The internal name "${f.fieldname}" is reserved. Use a different name.`;
		}
		if (f.fieldtype === 'Select' && !(f.options ?? '').split('\n').some((o) => o.trim())) {
			e.options = 'Add at least one option, or pick another type.';
		}
		if (e.label || e.options) {
			out.fields[i] = e;
			out.count++;
			if (out.firstFieldIndex === null) out.firstFieldIndex = i;
		}
	});
	if (dataFields === 0) { out.noFields = 'Add at least one field.'; out.count++; }
	return out;
}
