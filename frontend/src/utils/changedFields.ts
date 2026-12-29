// The fields of an edited record that differ from the record as loaded, for a PATCH that
// touches only what the user changed.
//
// A form that sends back everything also sends back what it was never shown: the server
// returns personal-data fields as null to someone without clearance, and saving that null
// used to erase the stored value. The server now keeps such values (app/services/registry.py
// _keep_masked_values); sending only changes means a form cannot overwrite what it did not
// touch, whatever the server does.
export function changedFields(
  original: Record<string, unknown>,
  edited: Record<string, unknown>,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(edited)) {
    if (JSON.stringify(value) !== JSON.stringify(original[key])) out[key] = value;
  }
  return out;
}

// A deep copy of a loaded record, so in-place edits to its child rows still show as changes.
export function snapshot(record: Record<string, unknown>): Record<string, unknown> {
  return JSON.parse(JSON.stringify(record)) as Record<string, unknown>;
}
